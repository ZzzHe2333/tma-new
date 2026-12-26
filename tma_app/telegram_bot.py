"""Telegram Bot API transport shared by image sharing and notifications."""
import re


def target(token, chat):
    token, chat = token.strip(), chat.strip()
    if not re.fullmatch(r'[1-9][0-9]*:[A-Za-z0-9_-]+', token):
        raise ValueError('请填写有效的 Telegram Bot Token')
    if not re.fullmatch(r'-?[1-9][0-9]*|@[a-zA-Z][a-zA-Z0-9_]{3,31}', chat):
        raise ValueError('请填写 Telegram Chat ID（群组保留负号）或 @频道用户名')
    return token + '|' + chat


def normalize(value):
    token, _, chat = value.partition('|')
    return target(token, chat)


def _post(destination, method, **kwargs):
    import httpx
    token, chat = normalize(destination).split('|')
    try:
        with httpx.Client(timeout=httpx.Timeout(60, connect=10), follow_redirects=False,
                          trust_env=False) as client:
            response = client.post(f'https://api.telegram.org/bot{token}/{method}',
                                   data={'chat_id': chat, **kwargs.pop('data', {})}, **kwargs)
        reply = response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError, OSError):
        raise ValueError('Telegram 请求失败，请检查网络和聊天记录后再重试') from None
    if not isinstance(reply, dict) or reply.get('ok') is not True:
        raise ValueError(f'Telegram 发送失败（HTTP {response.status_code}），请检查 Token、Chat ID 和机器人发送权限')


def send_text(destination, event, text):
    for index in range(0, len(text), 4096):
        _post(destination, 'sendMessage', data={'text': text[index:index + 4096]})


def send_image(destination, png, filename='TMA.png'):
    _post(destination, 'sendDocument', files={'document': (filename, png, 'image/png')})
    return 'PNG 原图已发送到 Telegram'
