#!/usr/bin/python3
"""Verify fonts against Microsoft's signed catalog (.cat) files of a Windows image.

catverify.py [--trust DIR] [--report FILE] FONTDIR CATDIR

FONTDIR holds the files of Windows/Fonts, CATDIR the catalogs of
Windows/System32/CatRoot/{F750E6C3-38EE-11D1-85E5-00C04FC295EE}. A catalog is
a PKCS#7 signed list of file hashes (a certificate trust list). A font counts
as verified when its SHA-256 (or, if no catalog lists that, its SHA-1) is
listed in a catalog whose signature is valid and whose signer chains to the
Microsoft certificate authority pinned in DIR (default: trust/ of this
repository, see trust/fingerprints.txt). The signature is checked with
OpenSSL at the time the catalog was issued, since Microsoft's signing
certificates expire. The report maps every font to the catalog and hash that
cover it. Exit status 1 if any font is not verified.
"""

import argparse
import datetime
import hashlib
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRUST = os.path.join(ROOT, "trust")
FONT_EXT = (".ttf", ".ttc", ".otf", ".fon")
CTL_OID = bytes.fromhex("2b0601040182370a01")  # 1.3.6.1.4.1.311.10.1
SIGNED_DATA_OID = bytes.fromhex("2a864886f70d010702")


class Invalid(Exception):
    pass


def tlv(d, pos):
    """Return (tag, content_start, content_end) of the DER element at pos."""
    try:
        tag, first = d[pos], d[pos + 1]
        if first == 0x80:
            raise Invalid("indefinite length")
        if first & 0x80:
            n = first & 0x7F
            length, start = int.from_bytes(d[pos + 2:pos + 2 + n], "big"), pos + 2 + n
        else:
            length, start = first, pos + 2
    except IndexError:
        raise Invalid("truncated") from None
    if start + length > len(d):
        raise Invalid("truncated")
    return tag, start, start + length


def children(d, start, end):
    pos = start
    while pos < end:
        tag, s, e = tlv(d, pos)
        yield tag, s, e
        pos = e


def parse_catalog(data):
    """Return (issued_at, hashes) of a catalog: the signing time (UTC datetime)
    and the set of file hashes (20 and 32 byte values) it lists."""
    try:
        return _parse_catalog(data)
    except (StopIteration, IndexError, ValueError):
        raise Invalid("malformed catalog") from None


def _parse_catalog(data):
    tag, s, e = tlv(data, 0)
    top = list(children(data, s, e))
    if tag != 0x30 or len(top) != 2 or data[top[0][1]:top[0][2]] != SIGNED_DATA_OID:
        raise Invalid("not PKCS#7 signedData")
    _, s, e = top[1]  # [0] EXPLICIT
    _, s, e = tlv(data, s)  # SignedData
    encap = [c for c in children(data, s, e)][2]  # version, digestAlgorithms, contentInfo
    kids = list(children(data, encap[1], encap[2]))
    if len(kids) != 2 or data[kids[0][1]:kids[0][2]] != CTL_OID:
        raise Invalid("not a certificate trust list")
    _, s, e = tlv(data, kids[1][1])  # CTL
    issued, hashes = None, set()
    for tag, cs, ce in children(data, s, e):
        if tag == 0x17 and issued is None:  # thisUpdate
            issued = datetime.datetime.strptime(data[cs:ce].decode(), "%y%m%d%H%M%SZ").replace(
                tzinfo=datetime.timezone.utc)
        elif tag == 0x30:
            members = list(children(data, cs, ce))
            if members and members[0][0] == 0x30:  # the list of subjects
                for _, ss, se in members:
                    first = next(children(data, ss, se))
                    if first[0] == 0x04 and first[2] - first[1] in (20, 32):
                        hashes.add(bytes(data[first[1]:first[2]]))
    if issued is None:
        raise Invalid("no issue time")
    return issued, hashes


def load_trust(trust_dir):
    """Check the pinned certificates and return the path of a combined file of
    the signing CAs. Each ca-*.pem must chain to a root-*.pem."""
    pins = {}
    with open(os.path.join(trust_dir, "fingerprints.txt")) as f:
        for line in f:
            digest, name = line.split()
            pins[name] = digest
    names = sorted(n for n in os.listdir(trust_dir) if n.endswith(".pem"))
    if set(names) != set(pins):
        raise Invalid("trust/ and trust/fingerprints.txt list different certificates")
    for name in names:
        if read_bytes(os.path.join(trust_dir, name)).count(b"BEGIN CERTIFICATE") != 1:
            raise Invalid(f"{name} must hold exactly one certificate")
        der = subprocess.run(["openssl", "x509", "-in", os.path.join(trust_dir, name), "-outform", "DER"],
                             check=True, capture_output=True).stdout
        if hashlib.sha256(der).hexdigest() != pins[name]:
            raise Invalid(f"{name} does not match its pinned fingerprint")
    roots = [os.path.join(trust_dir, n) for n in names if n.startswith("root-")]
    cas = [os.path.join(trust_dir, n) for n in names if n.startswith("ca-")]
    if not roots or not cas:
        raise Invalid("trust/ needs root-*.pem and ca-*.pem")
    rootfile = tempfile.NamedTemporaryFile("wb", suffix=".pem", delete=False)
    for p in roots:
        rootfile.write(read_bytes(p))
    rootfile.close()
    try:
        for ca in cas:  # the CAs have expired by now, so time is not checked here
            subprocess.run(["openssl", "verify", "-CAfile", rootfile.name, "-no_check_time", ca],
                           check=True, capture_output=True)
    except subprocess.CalledProcessError as e:
        raise Invalid("pinned CA does not chain to the pinned root: " + e.stdout.decode()) from None
    finally:
        os.unlink(rootfile.name)
    return cas


def signature_valid(cat_path, cas, issued):
    """True if the catalog's PKCS#7 signature is valid, its signer was issued by
    one of the pinned CAs and the chain was valid when the catalog was issued."""
    with tempfile.NamedTemporaryFile("wb", suffix=".pem") as anchors:
        for ca in cas:
            anchors.write(read_bytes(ca))
        anchors.flush()
        r = subprocess.run(["openssl", "smime", "-verify", "-inform", "DER", "-binary", "-in", cat_path,
                            "-CAfile", anchors.name, "-partial_chain", "-purpose", "any",
                            "-attime", str(int(issued.timestamp())), "-out", os.devnull],
                           capture_output=True)
    return r.returncode == 0


def file_hashes(path):
    sha256, sha1 = hashlib.sha256(), hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            sha256.update(block)
            sha1.update(block)
    return sha256.digest(), sha1.digest()


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def font_files(fontdir):
    """The fonts of a Windows/Fonts directory: {name: path}."""
    return {n: os.path.join(fontdir, n) for n in sorted(os.listdir(fontdir))
            if n.lower().endswith(FONT_EXT) and os.path.isfile(os.path.join(fontdir, n))}


def verify(files, catdir, trust_dir=None):
    """Check {name: path} against the catalogs in catdir. Return
    {name: {"sha256", "verified", "catalog", "hash"}} and the list of catalogs
    that were consulted and failed their signature check."""
    cas = load_trust(trust_dir or TRUST)
    index = {}  # hash -> [catalog names]
    for name in sorted(os.listdir(catdir)):
        if not name.lower().endswith(".cat"):
            continue
        try:
            issued, hashes = parse_catalog(read_bytes(os.path.join(catdir, name)))
        except Invalid:
            continue
        for h in hashes:
            index.setdefault(h, []).append((name, issued))
    trusted = {}  # catalog name -> bool, checked on demand

    def trust(name, issued):
        if name not in trusted:
            trusted[name] = signature_valid(os.path.join(catdir, name), cas, issued)
        return trusted[name]

    result = {}
    for font, path in files.items():
        sha256, sha1 = file_hashes(path)
        entry = {"sha256": sha256.hex(), "verified": False, "catalog": None, "hash": None}
        for algo, digest in (("sha256", sha256), ("sha1", sha1)):
            for name, issued in index.get(digest, []):
                if trust(name, issued):
                    entry.update(verified=True, catalog=name, hash=algo)
                    break
            if entry["verified"]:
                break
        result[font] = entry
    bad = sorted(n for n, ok in trusted.items() if not ok)
    return result, bad


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--trust", default=TRUST)
    parser.add_argument("--report")
    parser.add_argument("fontdir")
    parser.add_argument("catdir")
    args = parser.parse_args()
    try:
        result, bad = verify(font_files(args.fontdir), args.catdir, args.trust)
    except Invalid as e:
        sys.exit(f"catverify: {e}")
    unverified = sorted(n for n, e in result.items() if not e["verified"])
    if args.report:
        with open(args.report, "w") as f:
            json.dump({"fonts": result, "bad_catalogs": bad}, f, indent=1, sort_keys=True)
    by_hash = {a: sum(1 for e in result.values() if e["hash"] == a) for a in ("sha256", "sha1")}
    print(f"catverify: {len(result) - len(unverified)} of {len(result)} fonts verified "
          f"(sha256: {by_hash['sha256']}, sha1 only: {by_hash['sha1']}), "
          f"{len(bad)} catalog(s) with a failing signature")
    for n in unverified:
        print(f"catverify: NOT VERIFIED: {n}")
    sys.exit(1 if unverified else 0)


if __name__ == "__main__":
    main()
