"""Test helpers: a throwaway PKI and Windows-style catalogs signed by it."""

import datetime
import hashlib
import os

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID

NAMEVALUE_OID = bytes.fromhex("2b0601040182370c0201")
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


CODE_SIGNING = x509.ObjectIdentifier("1.3.6.1.5.5.7.3.3")
SYSTEM_COMPONENT = x509.ObjectIdentifier("1.3.6.1.4.1.311.10.3.6")


def make_cert(cn, key, issuer_cn, issuer_key, ca, now, eku=None, days=30):
    builder = (x509.CertificateBuilder().subject_name(name(cn)).issuer_name(name(issuer_cn))
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now - datetime.timedelta(days=days))
               .not_valid_after(now + datetime.timedelta(days=days))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
    if eku:
        builder = builder.add_extension(x509.ExtendedKeyUsage(eku), critical=False)
    return builder.sign(issuer_key, hashes.SHA256())


class Pki:
    """root -> ca -> signer, like Microsoft's chain. With root_of, a new
    intermediate CA and signer under the root of another Pki (as Microsoft
    issues a new signing CA). eku is the signer's extended key usage."""

    def __init__(self, label, now, root_of=None, eku=(CODE_SIGNING, SYSTEM_COMPONENT)):
        mk = lambda: rsa.generate_private_key(public_exponent=65537, key_size=2048)  # noqa: E731
        self.ca_key, self.signer_key = mk(), mk()
        if root_of:
            self.root_key, self.root = root_of.root_key, root_of.root
            root_cn = root_of.root_cn
        else:
            self.root_key, root_cn = mk(), f"{label} root"
            self.root = make_cert(root_cn, self.root_key, root_cn, self.root_key, True, now, days=3650)
        self.root_cn = root_cn
        self.ca = make_cert(f"{label} ca", self.ca_key, root_cn, self.root_key, True, now)
        self.signer = make_cert(f"{label} signer", self.signer_key, f"{label} ca", self.ca_key, False, now,
                                list(eku) if eku else None)

    def write_trust(self, directory):
        """Write a trust directory in the layout of trust/: the root only."""
        os.makedirs(directory, exist_ok=True)
        with open(os.path.join(directory, "root-test.pem"), "wb") as f:
            f.write(self.root.public_bytes(serialization.Encoding.PEM))
        digest = hashlib.sha256(self.root.public_bytes(serialization.Encoding.DER)).hexdigest()
        with open(os.path.join(directory, "fingerprints.txt"), "w") as f:
            f.write(f"{digest}  root-test.pem\n")

    def catalog(self, file_hashes, issued, embed_ca=True, names=None):
        """A signed catalog listing the given hashes (bytes of 20 or 32). names
        maps a hash to the file name its entry carries, as makecat writes it."""
        names = names or {}

        def attrs_of(h):
            if h not in names:
                return b""
            value = seq(der(0x1E, "File".encode("utf-16-be")), der(0x02, b"\x01\x00\x01\x10"),
                        der(0x04, names[h].encode("utf-16-le")))
            return seq(oid(NAMEVALUE_OID), der(0x31, der(0x04, value)))

        subjects = seq(*(seq(der(0x04, h), der(0x31, attrs_of(h))) for h in file_hashes))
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
        certs = b"".join(c.public_bytes(serialization.Encoding.DER) for c in ((self.signer, self.ca) if embed_ca else (self.signer,)))
        signed = seq(der(0x02, b"\x01"), der(0x31, seq(oid(SHA256_OID), der(0x05, b""))),
                     seq(oid(CTL_OID), der(0xA0, ctl)), der(0xA0, certs), der(0x31, signer_info))
        return seq(oid(SIGNED_DATA_OID), der(0xA0, signed))
