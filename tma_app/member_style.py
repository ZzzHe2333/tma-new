"""Local display preferences. No identity or membership data is stored here."""
from dataclasses import asdict, dataclass
import json
import re

from .path_settings import config_path
from .personalization import preferences, update


FRAMES = (('none', '无边框'), ('stars', '星光'), ('blossom', '花瓣'), ('orbit', '星轨'))
SYMBOLS = (('', '无前缀'), ('★', '星星'), ('♥', '爱心'), ('◆', '钻石'), ('♪', '音符'), ('☾', '月亮'))
POSITIONS = (('center', '正中'), ('top_left', '左上角'), ('top_right', '右上角'),
             ('bottom_left', '左下角'), ('bottom_right', '右下角'))
ICONS = (('app', '应用图标'), ('avatar', '我的头像'), ('text', '仅文字'))
COLORS = (('#d62839', '经典红'), ('#bd4479', '玫瑰粉'), ('#8252b7', '紫藤'),
          ('#2664ad', '海蓝'), ('#147768', '松绿'), ('#a85a19', '琥珀'))
DEFAULT_HEADING = 'ZzzHe TMA Analysis'
DEFAULT_TAGLINE = '打开文件，开始分析'


def style_path():
    """Legacy standalone settings, read only when the profile has no style."""
    return config_path().with_name('member-style.json')


@dataclass(frozen=True)
class MemberStyle:
    color: str = COLORS[0][0]
    symbol: str = ''
    frame: str = 'none'
    heading: str = ''
    tagline: str = ''
    position: str = 'center'
    icon: str = 'app'

    def display_name(self, nickname):
        return f'{self.symbol} {nickname}' if self.symbol else nickname

    def nickname_css(self):
        from PySide6.QtGui import QColor
        css = f'color:{self.color}; font-weight:bold;'
        if QColor(self.color).lightnessF() > .67 or QColor(self.color).green() > 176:
            css += 'background:#393348; border-radius:4px;'
        return css

    def home_icon(self, avatar=None):
        """Prepare the decoration on changes only, never on every paint."""
        if self.icon == 'text' or (self.icon == 'app' and self.frame == 'none'):
            return None
        from .theme import app_icon
        from .member_frames import framed_pixmap
        if self.icon == 'avatar' and avatar is None:
            from PySide6.QtGui import QPixmap
            from .avatar import avatar_path
            avatar = QPixmap(str(avatar_path()))
        if self.icon != 'avatar' or avatar is None or avatar.isNull():
            avatar = app_icon().pixmap(256, 256)
        return framed_pixmap(avatar, self.frame, self.color, 128, 2.)


def clean_text(text, limit):
    if not isinstance(text, str):
        return ''
    return ' '.join(text.encode('utf-8', 'replace').decode('utf-8').split())[:limit]


def load_style():
    prefs = preferences()
    if 'style' in prefs:
        return parse_style(prefs['style'])
    return legacy_style()


def legacy_style():
    try:
        with style_path().open('rb') as src:
            raw = json.loads(src.read(4096).decode('utf-8'))
    except (OSError, ValueError, RecursionError):
        return MemberStyle()
    return parse_style(raw)


def parse_style(raw):
    if not isinstance(raw, dict):
        return MemberStyle()

    def choice(key, options):
        return next((v for v, _ in options if raw.get(key) == v), options[0][0])

    color = raw.get('color')
    if not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
        color = COLORS[0][0]
    return MemberStyle(color=color.lower(), symbol=choice('symbol', SYMBOLS),
                       frame=choice('frame', FRAMES), icon=choice('icon', ICONS),
                       position=choice('position', POSITIONS),
                       heading=clean_text(raw.get('heading'), 24),
                       tagline=clean_text(raw.get('tagline'), 48))


def save_style(style):
    update('style', asdict(style))
