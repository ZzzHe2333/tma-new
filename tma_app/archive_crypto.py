"""Versioned password protection for complete portable workspace archives."""
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
import os
from zipfile import ZipFile


MAGIC = b'ZZZHETMA\x00\x01'
PREFIX = b'ZZZHETMA\x00'
MAX_ZIP_BYTES = 512 * 1024 * 1024


class ArchivePasswordRequired(ValueError):
    def __init__(self, path, *, retry=False):
        self.path = Path(path).absolute()
        self.retry = retry
        super().__init__('密码错误或加密存档已损坏。' if retry else '此存档需要密码。')


def key_for(password, salt):
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    if not password:
        raise ValueError('请输入存档密码。')
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(password.encode('utf-8'))


def write_encrypted(stream, payload, password):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if len(payload) > MAX_ZIP_BYTES:
        raise ValueError('分享存档超过大小限制。')
    salt, nonce = os.urandom(16), os.urandom(12)
    header = MAGIC + salt + nonce
    ciphertext = AESGCM(key_for(password, salt)).encrypt(nonce, payload, header)
    stream.write(header)
    stream.write(ciphertext)


@contextmanager
def open_archive(path, passwords=None):
    path = Path(path).absolute()
    with path.open('rb') as stream:
        magic = stream.read(len(MAGIC))
        if not magic.startswith(PREFIX):
            stream.seek(0)
            with ZipFile(stream) as archive:
                yield archive
            return
        if magic != MAGIC:
            raise ValueError('不支持的加密存档版本。')
        salt, nonce = stream.read(16), stream.read(12)
        if len(nonce) != 12:
            raise ValueError('加密存档不完整。')
        password = (passwords or {}).get(path)
        if not password:
            raise ArchivePasswordRequired(path)
        if os.fstat(stream.fileno()).st_size - stream.tell() > MAX_ZIP_BYTES + 16:
            raise ValueError('分享存档超过大小限制。')
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        try:
            plaintext = AESGCM(key_for(password, salt)).decrypt(nonce, stream.read(MAX_ZIP_BYTES + 17),
                                                               magic + salt + nonce)
        except InvalidTag:
            raise ArchivePasswordRequired(path, retry=True) from None
        with BytesIO(plaintext) as buffer, ZipFile(buffer) as archive:
            del plaintext
            yield archive
