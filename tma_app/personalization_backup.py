"""Only the two selected images travel with a settings backup, never archive history."""
from base64 import b64decode, b64encode
from dataclasses import asdict

from .member_style import legacy_style, parse_style, style_path
from .personalization import (checked_path, image_reference, keep_image, legacy_image, png_bytes)


IMAGE_LIMITS = {'avatar': 2 * 1024**2, 'background': 36 * 1024**2}


def _decode(kind, raw):
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImageReader
    if not raw.startswith(b'\x89PNG\r\n\x1a\n') or len(raw) > IMAGE_LIMITS[kind]:
        raise ValueError('个性化图片无效或过大。')
    stream = QBuffer()
    stream.setData(raw)
    stream.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(stream, b'png')
    size = reader.size()
    w, h = sorted((size.width(), size.height()))
    max_w, max_h = (512, 512) if kind == 'avatar' else (2160, 3840)
    if w < 1 or w > max_w or h > max_h:
        raise ValueError('个性化图片尺寸无效。')
    image = reader.read()
    if image.isNull():
        raise ValueError('个性化图片损坏。')
    return image


def _entry(kind, item):
    if not isinstance(item, dict):
        raise ValueError('个性化图片配置无效。')
    checked_path(kind, item.get('file'))
    result = {'file': item['file']}
    if kind == 'background':
        if item.get('layout') not in ('cover', 'contain') or type(item.get('welcome')) is not bool:
            raise ValueError('启动页显示设置无效。')
        result.update(layout=item['layout'], welcome=item['welcome'])
    return result


def _legacy_picture(kind):
    with legacy_image(kind).open('rb') as stream:
        image = _decode(kind, stream.read(IMAGE_LIMITS[kind] + 1))
    raw = png_bytes(image)
    item = {'file': image_reference(kind, raw)}
    if kind == 'background':
        item.update(layout='contain' if image.text('Layout') == 'contain' else 'cover',
                    welcome=image.text('Welcome') != 'off')
    return item, raw


def migrate_legacy(cancelled, prefs):
    """Upgrade old local files on the home worker, leaving the originals intact."""
    from .path_settings import _update_data
    pending = {}
    for kind in IMAGE_LIMITS:
        if kind in prefs or cancelled.is_set():
            continue
        try:
            item, raw = _legacy_picture(kind)
            if not cancelled.is_set():
                keep_image(kind, raw)
                pending[kind] = item
        except (OSError, ValueError):
            # Preserve access through the old reader on a read-only profile.
            continue
    if 'style' not in prefs and style_path().is_file():
        pending['style'] = asdict(legacy_style())
    if not pending or cancelled.is_set():
        return prefs

    def merge(data):
        section = data.setdefault('personalization', {})
        if not isinstance(section, dict):
            raise ValueError('个性化配置无效。')
        for key, value in pending.items():
            section.setdefault(key, value)
        prefs.update(section)
    try:
        _update_data(merge)
    except (OSError, ValueError):
        pass
    return prefs


def pack(prefs):
    if not isinstance(prefs, dict):
        raise ValueError('个性化配置无效。')
    style = parse_style(prefs['style']) if 'style' in prefs else legacy_style()
    section = {'style': asdict(style), 'background': None, 'avatar': None}
    images = {}
    for kind, limit in IMAGE_LIMITS.items():
        if kind in prefs:
            if prefs[kind] is None:
                continue
            item = _entry(kind, prefs[kind])
            path = checked_path(kind, item['file'])
            with path.open('rb') as stream:
                raw = stream.read(limit + 1)
            if len(raw) > limit or image_reference(kind, raw) != item['file']:
                raise ValueError('存档图片有变化，请重新选择图片后再备份。')
        else:
            try:
                item, raw = _legacy_picture(kind)
            except FileNotFoundError:
                continue
        section[kind] = item
        images[kind] = b64encode(raw).decode('ascii')
    return section, images


def unpack(section, images):
    """Validate the entire payload before any local file is changed."""
    if (not isinstance(section, dict) or set(section) != {'avatar', 'background', 'style'}
            or not isinstance(images, dict) or set(images) - set(IMAGE_LIMITS)):
        raise ValueError('个性化备份格式无效。')
    style = asdict(parse_style(section['style']))
    if style != section['style']:
        raise ValueError('个性装扮设置无效。')
    clean = {'style': style, 'avatar': None, 'background': None}
    pictures = {}
    for kind, limit in IMAGE_LIMITS.items():
        if section[kind] is None and kind not in images:
            continue
        item = _entry(kind, section[kind])
        encoded = images.get(kind)
        if not isinstance(encoded, str) or len(encoded) > (limit + 2) // 3 * 4:
            raise ValueError('备份图片缺失或过大。')
        try:
            raw = b64decode(encoded, validate=True)
        except ValueError as exc:
            raise ValueError('备份图片编码无效。') from exc
        if image_reference(kind, raw) != item['file']:
            raise ValueError('备份中的图片与配置不匹配。')
        # Re-encode only pixels. Do not persist arbitrary text chunks or trailing data.
        pictures[kind] = png_bytes(_decode(kind, raw))
        item['file'] = image_reference(kind, pictures[kind])
        clean[kind] = item
    return clean, pictures
