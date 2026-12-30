"""Local image archive and small, portable references in the settings profile."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re

from . import path_settings


def archive_folder():
    return path_settings.config_path().parent / 'archives'


def image_folder():
    return archive_folder() / 'images'


def preferences():
    try:
        data = path_settings.runtime_settings_data().get('personalization', {})
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def update(key, value):
    def apply(data):
        section = data.get('personalization', {})
        if not isinstance(section, dict):
            raise ValueError('个性化配置无效，请先恢复设置备份。')
        data['personalization'] = {**section, key: value}
    path_settings._update_data(apply)


def legacy_image(kind):
    name = 'home-background.png' if kind == 'background' else 'avatar.png'
    return path_settings.config_path().with_name(name)


def checked_path(kind, reference):
    # Settings and downloaded backups may only select files of the correct
    # kind in this profile. Never follow an arbitrary local or network path.
    if not isinstance(reference, str) or not re.fullmatch(
            rf'archives/images/{kind}-[0-9a-f]{{64}}\.png', reference):
        raise ValueError('个性化图片路径无效。')
    return image_folder() / Path(reference).name


def current_path(kind, prefs=None):
    if prefs is None:
        prefs = preferences()
    if kind not in prefs:
        return legacy_image(kind)
    entry = prefs[kind]
    if isinstance(entry, dict):
        try:
            return checked_path(kind, entry.get('file'))
        except ValueError:
            pass
    # A reset must not resurrect an older installation's PNG.
    return image_folder() / f'{kind}.png'


def png_bytes(image):
    """Keep pixels only. Parameter changes must not create another copy."""
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage, QPainter
    clean = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
    if clean.isNull():
        raise ValueError('无法处理所选图片。')
    clean.fill(0)
    painter = QPainter(clean)
    try:
        painter.drawImage(clean.rect(), image)
    finally:
        painter.end()
    buffer = QBuffer()
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not clean.save(buffer, 'PNG'):
        raise OSError('无法保存个性化图片。')
    return bytes(buffer.data())


def image_reference(kind, raw):
    return f'archives/images/{kind}-{hashlib.sha256(raw).hexdigest()}.png'


def keep_image(kind, raw):
    from PySide6.QtCore import QIODevice, QSaveFile
    ref = image_reference(kind, raw)
    path = checked_path(kind, ref)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        with path.open('rb') as src:
            if hashlib.file_digest(src, 'sha256').hexdigest() == path.stem.removeprefix(kind + '-'):
                return ref
    output = QSaveFile(str(path))
    if not output.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(output.errorString())
    if output.write(raw) != len(raw) or not output.commit():
        raise OSError(output.errorString() or '图片留存失败。')
    return ref


def save_picture(kind, image, *, cancelled=None, **options):
    entry = None
    if image is not None:
        raw = png_bytes(image)
        if cancelled is not None and cancelled.is_set():
            return
        entry = dict(file=keep_image(kind, raw), **options)
    if cancelled is None or not cancelled.is_set():
        update(kind, entry)
