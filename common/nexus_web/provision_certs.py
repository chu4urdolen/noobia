#!/usr/bin/env python3
"""One-time private CA, Nexus server cert, and Nexus Firefox client cert."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import ipaddress
import os
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

ROOT = Path(os.environ.get("NOOBIA", "/noobia")) / "argus/private/web_tls"


def key():
    return ec.generate_private_key(ec.SECP256R1())


def name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def cert(subject, issuer, public_key, signing_key, years, is_ca=False, usage=None, san=None):
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer)
               .public_key(public_key).serial_number(x509.random_serial_number())
               .not_valid_before(now - timedelta(days=1))
               .not_valid_after(now + timedelta(days=365 * years))
               .add_extension(x509.BasicConstraints(ca=is_ca, path_length=0 if is_ca else None), critical=True)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signing_key.public_key()),
                              critical=False)
               .add_extension(x509.KeyUsage(digital_signature=not is_ca, content_commitment=False,
                                            key_encipherment=False, data_encipherment=False,
                                            key_agreement=False, key_cert_sign=is_ca, crl_sign=is_ca,
                                            encipher_only=False, decipher_only=False), critical=True))
    if usage:
        builder = builder.add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
    if san:
        builder = builder.add_extension(x509.SubjectAlternativeName(san), critical=False)
    return builder.sign(signing_key, hashes.SHA256())


def write(path, data):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)


def private_bytes(value):
    return value.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption())


def main():
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(ROOT, 0o700)
    if any(ROOT.iterdir()):
        raise SystemExit("Certificate directory is not empty; existing keys preserved")
    ca_key = key()
    ca_name = name("Noobia Nexus local CA")
    ca = cert(ca_name, ca_name, ca_key.public_key(), ca_key, 10, is_ca=True)
    server_key = key()
    server = cert(name("Nexus web"), ca_name, server_key.public_key(), ca_key, 5,
                  usage=ExtendedKeyUsageOID.SERVER_AUTH,
                  san=[x509.IPAddress(ipaddress.ip_address("192.168.100.106")),
                       x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                       x509.DNSName("localhost")])
    client_key = key()
    client = cert(name("Noob Nexus Firefox"), ca_name, client_key.public_key(), ca_key, 5,
                  usage=ExtendedKeyUsageOID.CLIENT_AUTH)
    write(ROOT / "ca.key", private_bytes(ca_key))
    write(ROOT / "ca.crt", ca.public_bytes(serialization.Encoding.PEM))
    write(ROOT / "server.key", private_bytes(server_key))
    write(ROOT / "server.crt", server.public_bytes(serialization.Encoding.PEM))
    write(ROOT / "nexus-firefox.key", private_bytes(client_key))
    write(ROOT / "nexus-firefox.crt", client.public_bytes(serialization.Encoding.PEM))
    write(ROOT / "nexus-firefox.p12", pkcs12.serialize_key_and_certificates(
        b"Noob Nexus Firefox", client_key, client, [ca], serialization.NoEncryption()))
    print("Created private Nexus HTTPS CA, server certificate, and one Firefox client certificate")


if __name__ == "__main__":
    main()
