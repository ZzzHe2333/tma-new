"""Sign a group of Windows packages with one in-memory test identity."""
import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa, utils
from tma_app import APP_NAME


def identity():
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    now = datetime.now(timezone.utc)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, APP_NAME.split()[0])])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=1095))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.CODE_SIGNING]), critical=False)
            .sign(key, hashes.SHA256()))
    return key, cert


def verify(exe, cer):
    subprocess.run([shutil.which('pwsh.exe') or 'powershell.exe', '-NoProfile', '-NonInteractive', '-File',
                    Path(__file__).with_name('verify_self_signed.ps1'), exe, cer], check=True)


def sign(folder, tool, key, cert):
    exe = folder / (APP_NAME + '.exe')
    with TemporaryDirectory(dir=folder) as temporary:
        stage = Path(temporary)
        public = stage / 'Publisher.cer'
        public.write_bytes(cert.public_bytes(serialization.Encoding.DER))
        pending = stage / exe.name
        shutil.copyfile(exe, pending)
        subprocess.run([tool, 'sign', '/fd', 'SHA256', '/f', public, '/dg', stage, pending], check=True)
        digest = base64.b64decode((stage / (exe.name + '.dig')).read_bytes())
        signature = key.sign(digest, padding.PKCS1v15(), utils.Prehashed(hashes.SHA256()))
        (stage / (exe.name + '.dig.signed')).write_bytes(base64.b64encode(signature))
        subprocess.run([tool, 'sign', '/di', stage, pending], check=True)
        verify(pending, public)
        checksum = hashlib.sha256(pending.read_bytes()).hexdigest()
        report = dict(status='self_signed', signing_enabled=True, signature_status='SelfSigned',
                      publisher=cert.subject.rfc4514_string(), timestamp_present=False,
                      certificate_sha256=cert.fingerprint(hashes.SHA256()).hex(),
                      executable=exe.name, sha256=checksum)
        (stage / 'release-security.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        (stage / 'SHA256SUMS.txt').write_text(f'{checksum}  *{exe.name}\n', encoding='ascii')
        for file in (pending, public, stage / 'release-security.json', stage / 'SHA256SUMS.txt'):
            file.replace(folder / file.name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tool', type=Path)
    parser.add_argument('packages', nargs='+', type=Path)
    args = parser.parse_args()
    pair = identity()
    for package in args.packages:
        sign(package.resolve(), args.tool, *pair)
