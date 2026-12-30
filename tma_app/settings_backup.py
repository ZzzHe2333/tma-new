"""Versioned JSON settings backups using local files or existing WebDAV mounts."""
import json
from .atomic_files import write_json
from .path_settings import config_path, _settings_data, _write_settings, validate_dialog_settings
from .config_transaction import settings_transaction

FILES=('appearance.json','icon-appearance.json','theme.json')
SETTINGS_LIMIT = 4 * 1024 * 1024
# 4 MiB of settings plus base64 for a 4K background and a cropped avatar.
LIMIT = 56 * 1024 * 1024
# The local MCP profile includes a bearer token and an auto-start flag.
# Do not export it or replace it with a profile from another computer.
LOCAL_ONLY = ('paths', 'cloud', 'notifications', 'sharing', 'mcp')


def snapshot(*, include_personalization=True):
    primary=config_path()
    with settings_transaction(primary):
        from .ui_size import saved_size, saved_icon_size
        from .color_theme import _load as saved_theme
        settings = {k:v for k,v in _settings_data().items() if k not in LOCAL_ONLY}
        files = {
            'appearance.json': {'version': 1, 'size': saved_size(primary=primary, data=settings)},
            'icon-appearance.json': {'version': 1, 'size': saved_icon_size(primary=primary)},
            'theme.json': {'version': 1, 'color': saved_theme(None, primary.with_name('theme.json'))},
        }
    prefs = settings.pop('personalization', {})
    result = dict(format='ZzzHeTMA-settings', version=1, settings=settings, appearance=files)
    if include_personalization:
        from .personalization_backup import pack
        settings['personalization'], result['images'] = pack(prefs)
        result['version'] = 2
    return result


def restore(raw, *, include_personalization=True):
    if len(raw)>LIMIT:raise ValueError('设置备份超过 56 MB 限制')
    data=json.loads(raw.decode('utf-8-sig'))
    if not isinstance(data,dict) or data.get('format')!='ZzzHeTMA-settings' or data.get('version') not in (1,2):raise ValueError('请选择本软件导出的设置备份 JSON')
    images = data.pop('images', {})
    if len(raw) > SETTINGS_LIMIT and (data['version'] == 1 or len(json.dumps(data, ensure_ascii=False).encode('utf-8')) > SETTINGS_LIMIT):
        raise ValueError('不含图片的设置内容超过 4 MB 限制')
    settings=data.get('settings');files=data.get('appearance',{})
    if not isinstance(settings,dict) or not isinstance(files,dict) or set(files)-set(FILES):raise ValueError('设置备份格式无效')
    validate_dialog_settings(settings)
    from .sharing import _parse_settings as validate_sharing
    from .cloud_storage import _parse_settings as validate_cloud
    from .notifications import _parse_settings as validate_notifications
    validate_sharing(settings.get('sharing', {}))
    validate_cloud(settings.get('cloud', {}))
    validate_notifications(settings.get('notifications', {}))
    from .ui_size import PRESETS
    from .color_theme import CHOICES
    size_keys = {key for key, _, _ in PRESETS}
    color_keys = {key for key, _, _ in CHOICES}
    ui_size = settings.get('ui', {}).get('size', 'standard')
    if not isinstance(ui_size, str) or ui_size not in size_keys:
        raise ValueError('界面设置中的字号无效')
    for name, value in files.items():
        if not isinstance(value, dict):
            raise ValueError('界面设置格式无效')
        field = 'color' if name == 'theme.json' else 'size'
        allowed = color_keys if name == 'theme.json' else size_keys
        if not isinstance(value.get(field), str) or value[field] not in allowed:
            raise ValueError('界面设置中的字号或颜色无效')
    files = {
        'appearance.json': {'version': 1, 'size': ui_size},
        'icon-appearance.json': {'version': 1, 'size': 'standard'},
        'theme.json': {'version': 1, 'color': 'pink'},
        **files,
    }
    visibility=settings.get('feature_visibility',{})
    if not isinstance(visibility,dict) or any(not isinstance(v,list) or any(not isinstance(k,str) for k in v) for v in visibility.values()):raise ValueError('显隐设置格式无效')
    section = settings.pop('personalization', None)
    pictures = {}
    if include_personalization and data['version'] == 2:
        from .personalization_backup import unpack
        settings['personalization'], pictures = unpack(section, images)
    primary=config_path()
    with settings_transaction(primary):
        local = _settings_data()
        settings = {k:v for k,v in settings.items() if k not in LOCAL_ONLY}
        settings.update({key:local[key] for key in LOCAL_ONLY if key in local})
        if 'personalization' not in settings and 'personalization' in local:
            settings['personalization'] = local['personalization']
        originals={name:json.loads(primary.with_name(name).read_text(encoding='utf-8-sig')) if primary.with_name(name).exists() else None for name in files}
        try:
            if pictures:
                from .personalization import keep_image
                for kind, content in pictures.items():
                    keep_image(kind, content)
            for name,value in files.items():write_json(primary.with_name(name),value)
            _write_settings(settings,primary)
        except Exception:
            for name,value in originals.items():
                if value is None:primary.with_name(name).unlink(missing_ok=True)
                else:write_json(primary.with_name(name),value)
            raise
    return '设置已导入，重启软件后全部生效。'


def run(cancelled, mode, target, mount=None, include_personalization=True):
    from pathlib import Path
    if cancelled.is_set():return ''
    exporting=mode=='export'
    if exporting:
        document = snapshot(include_personalization=include_personalization)
        raw=json.dumps(document,ensure_ascii=False,indent=2).encode('utf-8')
        if len(raw)>LIMIT:raise ValueError('设置备份超过 56 MB 限制')
    if mount is None:
        path=Path(target)
        if path.resolve().parent==config_path().resolve().parent:raise ValueError('请在配置目录之外保存备份文件')
        if exporting:write_json(path,document)
        else:
            with path.open('rb') as stream:raw=stream.read(LIMIT+1)
    else:
        from .cloud_storage import WebDAV, remote_path
        dav=WebDAV(mount);remote=remote_path(target)
        with dav.client() as client:
            if exporting:
                with dav.request(client,'PUT',dav.url(remote),content=raw,headers={'Content-Type':'application/json; charset=utf-8'}) as response:
                    if response.status_code not in (200,201,204):dav.check(response,201)
            else:
                with dav.request(client,'GET',dav.url(remote)) as response:
                    dav.check(response);chunks=[];size=0
                    for chunk in response.iter_bytes():
                        size+=len(chunk)
                        if size>LIMIT:raise ValueError('设置备份超过 56 MB 限制')
                        if cancelled.is_set():return ''
                        chunks.append(chunk)
                    raw=b''.join(chunks)
    if cancelled.is_set():return ''
    return '设置备份已导出。' if exporting else restore(raw, include_personalization=include_personalization)
