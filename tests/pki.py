"""Test helpers: a throwaway PKI and Windows-style catalogs signed by it."""

import datetime
import hashlib
import os

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID

CTL_OID = bytes.fromhex("2b0601040182370a01")
SIGNED_DATA_OID = bytes.fromhex("2a864886f70d010702")
DATA_OID = bytes.fromhex("2a864886f70d010701")
SHA256_OID = bytes.fromhex("608648016503040201")
RSA_OID = bytes.fromhex("2a864886f70d010101")
CONTENT_TYPE_OID = bytes.fromhex("2a864886f70d010903")
DIGEST_OID = bytes.fromhex("2a864886f70d010904")


def der(tag, content):
    n = len(content)
    if n < 0x80:
        head = bytes([tag, n])
    else:
        raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
        head = bytes([tag, 0x80 | len(raw)]) + raw
    return head + content


def seq(*parts):
    return der(0x30, b"".join(parts))


def oid(value):
    return der(0x06, value)


def name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def make_cert(cn, key, issuer_cn, issuer_key, ca, now):
    builder = (x509.CertificateBuilder().subject_name(name(cn)).issuer_name(name(issuer_cn))
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now - datetime.timedelta(days=30))
               .not_valid_after(now + datetime.timedelta(days=30))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
    return builder.sign(issuer_key, hashes.SHA256())


class Pki:
    """root -> ca -> signer, like Microsoft's chain."""

    def __init__(self, label, now):
        mk = lambda: rsa.generate_private_key(public_exponent=65537, key_size=2048)  # noqa: E731
        self.root_key, self.ca_key, self.signer_key = mk(), mk(), mk()
        self.root = make_cert(f"{label} root", self.root_key, f"{label} root", self.root_key, True, now)
        self.ca = make_cert(f"{label} ca", self.ca_key, f"{label} root", self.root_key, True, now)
        self.signer = make_cert(f"{label} signer", self.signer_key, f"{label} ca", self.ca_key, False, now)

    def write_trust(self, directory):
        """Write a trust directory in the layout of trust/."""
        os.makedirs(directory, exist_ok=True)
        lines = []
        for fname, cert in (("root-test.pem", self.root), ("ca-test.pem", self.ca)):
            pem = cert.public_bytes(serialization.Encoding.PEM)
            with open(os.path.join(directory, fname), "wb") as f:
                f.write(pem)
            digest = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()
            lines.append(f"{digest}  {fname}\n")
        with open(os.path.join(directory, "fingerprints.txt"), "w") as f:
            f.write("".join(lines))

    def catalog(self, file_hashes, issued):
        """A signed catalog listing the given hashes (bytes of 20 or 32)."""
        subjects = seq(*(seq(der(0x04, h), der(0x31, b"")) for h in file_hashes))
        ctl_body = (seq(oid(bytes.fromhex("2b0601040182370c0101"))) +
                    der(0x04, os.urandom(16)) +
                    der(0x17, issued.strftime("%y%m%d%H%M%SZ").encode()) +
                    seq(oid(bytes.fromhex("2b0601040182370c0103")), der(0x05, b"")) +
                    subjects)
        ctl = der(0x30, ctl_body)
        # As in Authenticode, the digest covers the CTL without its outer tag and length.
        attrs = (seq(oid(CONTENT_TYPE_OID), der(0x31, oid(CTL_OID))) +
                 seq(oid(DIGEST_OID), der(0x31, der(0x04, hashlib.sha256(ctl_body).digest()))))
        signature = self.signer_key.sign(der(0x31, attrs), padding.PKCS1v15(), hashes.SHA256())
        serial = self.signer.serial_number
        serial_der = der(0x02, serial.to_bytes((serial.bit_length() + 8) // 8, "big"))
        signer_info = seq(der(0x02, b"\x01"),
                          seq(self.signer.issuer.public_bytes(), serial_der),
                          seq(oid(SHA256_OID), der(0x05, b"")),
                          der(0xA0, attrs),
                          seq(oid(RSA_OID), der(0x05, b"")),
                          der(0x04, signature))
        certs = b"".join(c.public_bytes(serialization.Encoding.DER) for c in (self.signer, self.ca))
        signed = seq(der(0x02, b"\x01"), der(0x31, seq(oid(SHA256_OID), der(0x05, b""))),
                     seq(oid(CTL_OID), der(0xA0, ctl)), der(0xA0, certs), der(0x31, signer_info))
        return seq(oid(SIGNED_DATA_OID), der(0xA0, signed))
