"""Invisible PNG/TIFF origin record bound to decoded pixels and export time.

This is an application origin marker, not a third-party authenticity certificate.
"""
from datetime import datetime
from io import BytesIO, RawIOBase
import hashlib
import hmac
import json
from functools import lru_cache

from PIL import Image, PngImagePlugin

TAG = 'ZzzHeTMA-Origin'
_KEY = b'ZzzHeTMA-image-origin-v1-20261109'


@lru_cache(maxsize=1)
def local_machine_code():
    from .notifications import machine_code
    return machine_code()


def _pixels(image):
    # Same size prefix and RGBA byte order as older exports. Hash in strips
    # instead of keeping multiple full-resolution copies in memory.
    digest = hashlib.sha256(str(image.size).encode())
    rows = max(1, 1024 * 1024 // max(1, image.width * 4))
    for y in range(0, image.height, rows):
        strip = image.crop((0, y, image.width, min(y + rows, image.height)))
        if strip.mode != 'RGBA':
            strip = strip.convert('RGBA')
        digest.update(strip.tobytes())
    return digest.hexdigest()


def _signature(record):
    body = json.dumps(record, sort_keys=True, separators=(',', ':')).encode()
    return hmac.new(_KEY, body, hashlib.sha256).hexdigest()


class _RasterTarget(RawIOBase):
    """Borrow Agg's complete RGBA frame until the watermark makes its own copy."""

    image = None

    def write(self, data):
        view = memoryview(data)
        if (self.image is not None or view.ndim != 3 or view.shape[2] != 4
                or view.itemsize != 1 or not view.c_contiguous):
            raise _UnsupportedFrame()
        height, width, _ = view.shape
        self.image = Image.frombuffer('RGBA', (width, height), view.cast('B'), 'raw', 'RGBA', 0, 1)
        return view.nbytes


class _UnsupportedFrame(Exception):
    pass


def render_stamped(figure, *, dpi, format='PNG', metadata=None):
    """Keep savefig's geometry and export hooks, encode the finished image once."""
    options = dict(dpi=dpi, facecolor='white', bbox_inches=figure.bbox_inches.padded(.25))
    with _RasterTarget() as target:
        try:
            figure.savefig(target, format='rgba', **options)
            if target.image is None:
                raise _UnsupportedFrame()
        except _UnsupportedFrame:
            # A backend writing flat bytes or chunks cannot supply frame dimensions.
            with BytesIO() as stream:
                figure.savefig(stream, format=format.lower(), metadata=metadata, **options)
                return stamp_image(stream.getvalue(), format)
        with target.image as image:
            return _stamp(image, format, dict(metadata or {}, dpi=(dpi, dpi)))


def stamp_image(data, format='PNG'):
    with Image.open(BytesIO(data)) as source:
        source.load()
        return _stamp(source, format, source.info)


def _stamp(image, format, info):
    from . import __version__
    now = datetime.now().astimezone()
    from .frequency_watermark import embed
    machine = local_machine_code()
    from .machine_environment import snapshot
    environment = snapshot()
    image = embed(image, machine_code=machine)
    record = dict(schema=1, app='ZzzHe TMA Analysis', version=__version__,
                  exported_at=now.isoformat(timespec='seconds'), pixels=_pixels(image), machine_code=machine,
                  environment=environment)
    record['signature'] = _signature(record)
    payload = json.dumps(record, ensure_ascii=True, separators=(',', ':'))
    exif = image.getexif()
    exif[306] = now.strftime('%Y:%m:%d %H:%M:%S')
    exif[36867] = exif[306]  # DateTimeOriginal: export date for generated images.
    exif[36868] = exif[306]
    exif[271] = 'ZzzHe'
    exif[305] = 'ZzzHe TMA Analysis'
    exif[270] = TAG + ':' + payload
    output = BytesIO()
    options = dict(exif=exif.tobytes())
    if info.get('dpi'): options['dpi'] = info['dpi']
    if format.upper() == 'PNG':
        text = PngImagePlugin.PngInfo()
        for key in ('Author', 'Software'):
            if isinstance(info.get(key), str): text.add_text(key, info[key])
        text.add_text(TAG, payload)
        options['pnginfo'] = text
    image.save(output, format=format, **options)
    return output.getvalue()


def verify_image(path):
    """Return explicit missing/modified/verified outcomes; malformed input raises."""
    with Image.open(path) as image:
        image.load()
        payload = image.info.get(TAG)
        description = image.getexif().get(270, '')
        if isinstance(description, str) and description.startswith(TAG + ':'):
            exif_payload = description[len(TAG)+1:]
            if payload is not None and payload != exif_payload:
                try:
                    if json.loads(payload) != json.loads(exif_payload):
                        return dict(status='modified')
                except (TypeError, ValueError):
                    return dict(status='modified')
            payload = exif_payload
        if payload is None:
            from .frequency_watermark import detect
            frequency = detect(image, extract_machine=True)
            return dict(status='frequency_only' if frequency['detected'] else 'missing',
                        frequency=frequency, machine_code=frequency.get('machine_code'))
        try:
            record = json.loads(payload)
            signature = record.pop('signature')
            valid = (record.get('schema') == 1 and record.get('app') == 'ZzzHe TMA Analysis'
                     and hmac.compare_digest(signature, _signature(record))
                     and record.get('pixels') == _pixels(image))
        except (ValueError, TypeError, KeyError, AttributeError):
            return dict(status='modified')
        return dict(status='verified' if valid else 'modified',
                    exported_at=record.get('exported_at', ''), version=record.get('version', ''),
                    machine_code=record.get('machine_code') if valid else None,
                    environment=record.get('environment', {}) if valid else {})


def verify_job(cancelled, path):
    if cancelled.is_set(): return None
    import os
    from tempfile import SpooledTemporaryFile
    # Hash and identify the same snapshot, even if the original path is replaced.
    result = {'path': os.path.abspath(os.fspath(path))}
    try:
        digest = hashlib.sha256()
        with SpooledTemporaryFile(max_size=16*1024*1024) as snapshot:
            with open(path, 'rb') as source:
                before = os.fstat(source.fileno())
                while True:
                    if cancelled.is_set(): return None
                    chunk = source.read(1024*1024)
                    if not chunk: break
                    digest.update(chunk)
                    snapshot.write(chunk)
                after = os.fstat(source.fileno())
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise ValueError('图片在读取过程中发生变化，请重新鉴定。')
            result['file_sha256'] = digest.hexdigest()
            snapshot.seek(0)
            try: result.update(verify_image(snapshot))
            except Exception as exc:
                result.update(status='unreadable', error=str(exc))
    except Exception as exc:
        result.update(status='unreadable', error=str(exc))
    return result
