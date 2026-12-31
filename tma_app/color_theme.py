"""Pastel shell colours with asynchronous, independent preference storage."""
import json
import re
from pathlib import Path

CHOICES = (('blue', '淡蓝', .57), ('pink', '淡粉', .91),
           ('yellow', '淡黄', .13), ('gray', '浅灰', 0.), ('red', '淡红', .01))
_active = 'pink'


def recolor(color, key):
    from PySide6.QtGui import QColor
    original = QColor(color)
    _, saturation, lightness, alpha = original.getHslF()
    if key == 'pink': return color
    hue = next(h for k, _, h in CHOICES if k == key)
    if lightness < .12 or saturation < .02: return color
    saturation = 0. if key == 'gray' else min(saturation, .55)
    return QColor.fromHslF(hue, saturation, lightness, alpha).name()


def stylesheet(source, key):
    if key == 'pink' or '#' not in source:
        return source
    return re.sub(r'#[0-9a-fA-F]{6}\b', lambda match: recolor(match.group(), key), source)


def _path():
    from .path_settings import config_path
    return config_path().with_name('theme.json')


def _load(cancelled, path):
    from .ui_size import fallback_paths
    files = []
    for item in [path, *fallback_paths(path)]:
        try: files.append((item.stat().st_mtime_ns, item))
        except OSError: pass
    for _, item in sorted(files, key=lambda row: row[0], reverse=True):
        try:
            key = json.loads(item.read_text(encoding='utf-8')).get('color')
            if isinstance(key, str) and key in {row[0] for row in CHOICES}: return key
        except (OSError, ValueError, AttributeError): pass
    return 'pink'


class StartupTheme:
    """Read once while the shell loads, without waiting for profile I/O."""
    def __init__(self, parent):
        from .service_jobs import ServiceJob
        self.result = None
        self.job = ServiceJob(_load, (_path(),), parent)
        self.job.done.connect(self._remember)
        self.job.start()

    def _remember(self, event):
        self.result = event

    def apply_initial(self, app, original):
        # The event loop normally hasn't started yet. A slow read can still
        # finish through the menu's normal, revision-checked callback later.
        self.job.drain()
        key = (self.result or {}).get('value', 'pink')
        app.setStyleSheet(stylesheet(original, key))
        if key != 'pink':
            app.setPalette(_palette(key))


def _save(cancelled, path, key):
    from .atomic_files import write_json
    from .ui_size import fallback_path
    if cancelled.is_set(): return
    data = {'version': 1, 'color': key}
    try:
        # A concurrent read on Windows can briefly deny the final rename.
        # Retry only on the settings worker and keep the existing fallback.
        for delay in (0.015, 0.045, None):
            try:
                write_json(path, data)
                break
            except PermissionError as exc:
                if delay is None or getattr(exc, 'winerror', None) not in (5, 32, 33):
                    raise
                if cancelled.wait(delay):
                    return
    except OSError:
        fallback = fallback_path(path)
        if fallback is None or fallback == path: raise
        write_json(fallback, data)
    return key


def _palette(key):
    from PySide6.QtGui import QColor, QPalette
    from .theme import cute_palette
    palette = cute_palette()
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive, QPalette.ColorGroup.Disabled):
        for role in QPalette.ColorRole:
            if role in (QPalette.ColorRole.NoRole, QPalette.ColorRole.NColorRoles): continue
            palette.setColor(group, role, QColor(recolor(palette.color(group, role).name(), key)))
    return palette


def apply(owner, key):
    global _active
    from PySide6.QtGui import QColor, QBrush
    from PySide6.QtWidgets import QApplication
    from .theme import CUTE_STYLE, PastelMdiArea
    _active = key
    app = QApplication.instance()
    # Qt re-polishes every widget even when passed its existing stylesheet.
    # The startup settings callback usually returns the already displayed one.
    style = stylesheet(CUTE_STYLE, key)
    if app.styleSheet() != style:
        app.setStyleSheet(style)
    palette = _palette(key)
    if app.palette() != palette:
        app.setPalette(palette)
    for widget in app.topLevelWidgets():
        if getattr(widget, '_closing', False):
            continue
        original = widget.property('tma-theme-original')
        if original is None:
            original = widget.styleSheet()
            widget.setProperty('tma-theme-original', original)
        style = stylesheet(original, key)
        if widget.styleSheet() != style:
            widget.setStyleSheet(style)
        if widget.palette() != palette:
            widget.setPalette(palette)
    if not getattr(owner, '_command_style_ready', False):
        # Settle toolbar margins once, including when the startup stylesheet
        # already matched and Qt skipped the full window's initial re-polish.
        for button in getattr(owner, '_command_buttons', ()):
            button_style = button.style()
            button_style.unpolish(button)
            button_style.polish(button)
            button.updateGeometry()
        owner._command_style_ready = True
    for area in owner.findChildren(PastelMdiArea):
        area.setBackground(QBrush(QColor(recolor('#faf3fc', key))))
        area.viewport().update()


def add_menu(owner, settings, startup=None):
    from PySide6.QtGui import QActionGroup
    from PySide6.QtCore import QTimer
    from .service_jobs import ServiceJob
    menu = settings.addMenu('界面颜色')
    group = QActionGroup(menu)
    actions = {}
    state = {'revision': 0, 'pending': None, 'job': None}
    path = _path()

    def sync(key):
        for value, action in actions.items(): action.setChecked(value == key)

    def begin_save():
        if state['job'] is not None or state['pending'] is None: return
        key = state['pending']; state['pending'] = None
        job = ServiceJob(_save, (path, key), owner)
        state['job'] = job
        def done(event):
            state['job'] = None
            job.deleteLater()
            if state['pending'] is not None:
                begin_save()
                return
            if event.get('error'):
                owner.statusBar().showMessage('颜色保存失败：' + event['error'])
            else:
                owner.statusBar().showMessage('界面颜色已保存，下次启动自动使用。')
        job.done.connect(done); job.start()

    def choose(key):
        state['revision'] += 1
        apply(owner, key); sync(key)
        state['pending'] = key
        QTimer.singleShot(0, menu, begin_save)

    for key, label, _ in CHOICES:
        action = menu.addAction(label); action.setCheckable(True); action.setData(key)
        group.addAction(action); actions[key] = action
        action.triggered.connect(lambda checked=False, value=key: choose(value))
    sync(_active)
    load = startup.job if startup is not None else ServiceJob(_load, (path,), owner)
    load.setParent(owner)
    def loaded(event):
        if not getattr(owner, '_closing', False) and state['revision'] == 0 and not event.get('error'):
            key = event['value']; apply(owner, key); sync(key)
        load.deleteLater()
    if startup is not None and startup.result is not None:
        sync(startup.result.get('value', 'pink'))
        QTimer.singleShot(0, menu, lambda: loaded(startup.result))
    else:
        load.done.connect(loaded)
        if startup is None:
            QTimer.singleShot(0, load, load.start)
    owner.color_theme_menu = menu
    return menu
