"""Private per-user branding for the built-in certificate only."""
from functools import lru_cache
import base64
import hashlib
import io
import json
import os
from pathlib import Path
from .atomic_files import write_json
from .path_settings import config_path

FIELDS = {'name': '公司名称', 'english_name': '公司英文名', 'address': '地址',
          'english_address': '英文地址', 'phone': '电话', 'fax': '传真'}


def locations():
    return _locations(config_path().with_name('company.json'))


@lru_cache(maxsize=8)
def _locations(primary):
    from .ui_size import fallback_path
    secondary = fallback_path(primary)
    if secondary is None:
        key = hashlib.sha256(os.path.normcase(os.path.abspath(primary)).encode()).hexdigest()[:16]
        secondary = Path(__file__).resolve().parents[1] / 'ZzzHeTMA' / key / primary.name
    return primary, secondary


def load_company():
    for path in locations():
        try:
            data = json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            return {k: data[k].strip() for k in (*FIELDS, 'logo') if isinstance(data.get(k), str) and data[k].strip()}
    return {}


def save_company(data):
    clean = {k: data[k].strip() for k in (*FIELDS, 'logo') if data.get(k, '').strip()}
    return save_local("company.json", clean)


def save_local(name, clean):
    primary, secondary = (p.with_name(name) for p in locations())
    try:
        write_json(primary, clean)
        return primary
    except OSError:
        if primary.is_file():
            raise
        write_json(secondary, clean)
        return secondary


def logo_bytes(profile):
    if not profile.get('logo'):
        return None
    from PIL import Image
    try:
        raw = base64.b64decode(profile['logo'], validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            if image.format != 'PNG':
                return None
            image.verify()
        return raw
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        return None


def read_logo(filename):
    from PIL import Image, ImageOps
    with Image.open(filename) as source:
        image = ImageOps.exif_transpose(source)
        image.thumbnail((1024, 1024))
        stream = io.BytesIO()
        image.convert('RGBA').save(stream, format='PNG')
        return base64.b64encode(stream.getvalue()).decode('ascii')
