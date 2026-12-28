"""Application-local data picking: newest first, with per-run directory memory."""
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog
from .async_data_picker import DataFileDialog
from .path_settings import configured_import_folder


def confirm_appended_suffix(parent, filename, suffix):
    """The save dialog only checked the literal name the user entered."""
    from PySide6.QtWidgets import QMessageBox
    target = Path(filename + suffix)
    if target.exists() and QMessageBox.question(
            parent, '确认替换文件', f'{target.name} 已存在，是否替换？',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
        return ''
    return str(target)


def _folder_from_snapshot(snapshot):
    return configured_import_folder(snapshot[1].get('paths')) if snapshot is not None else None


def start_folder(owner):
    from .path_settings import cached_settings
    return getattr(owner, '_last_data_directory', '') or _folder_from_snapshot(cached_settings()) or str(Path.home())


def get_data_files(parent,caption,filters,*,owner=None,multiple=True):
    from .path_settings import cached_settings,refresh_in_background
    owner = owner if owner is not None else parent
    remembered = getattr(owner, '_last_data_directory', '')
    configured = _folder_from_snapshot(cached_settings())
    dialog = DataFileDialog(parent, caption, remembered or configured or str(Path.home()), filters, multiple=multiple)
    dialog.set_user_directory(configured)
    if configured is None:
        refresh_in_background()
        generation = dialog._navigation
        settings_timer = QTimer(dialog)
        settings_timer.setInterval(40)
        def apply_default():
            folder = _folder_from_snapshot(cached_settings())
            if folder is None:
                return
            settings_timer.stop()
            dialog.set_user_directory(folder)
            # Updating the shortcut must not undo navigation or a remembered folder.
            if folder and not remembered and dialog._navigation == generation:
                dialog.setDirectory(folder)
        settings_timer.timeout.connect(apply_default)
        settings_timer.start()
    try:
        if dialog.exec()!=QDialog.DialogCode.Accepted:return [],''
        files=dialog.selectedFiles()
        if files:
            # Memory only: never replace configured A with the selected B.
            owner._last_data_directory=str(Path(files[0]).absolute().parent)
        return files,dialog.selectedNameFilter()
    finally:
        dialog.stop();dialog.deleteLater()
