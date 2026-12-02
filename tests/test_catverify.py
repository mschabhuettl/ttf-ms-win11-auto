import datetime
import hashlib
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
sys.path.insert(0, os.path.dirname(__file__))
import catverify  # noqa: E402
import pki  # noqa: E402

NOW = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


class CatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ms = pki.Pki("good", NOW)
        cls.other = pki.Pki("foreign", NOW)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fonts = os.path.join(self.tmp.name, "fonts")
        self.cats = os.path.join(self.tmp.name, "cats")
        self.trust = os.path.join(self.tmp.name, "trust")
        for d in (self.fonts, self.cats):
            os.mkdir(d)
        self.ms.write_trust(self.trust)
        self.data = b"font data"
        self.write(self.fonts, "a.ttf", self.data)

    def write(self, d, name, data):
        with open(os.path.join(d, name), "wb") as f:
            f.write(data)

    def hashes(self, data):
        return [hashlib.sha1(data).digest(), hashlib.sha256(data).digest()]

    def run_verify(self):
        result, bad = catverify.verify(catverify.font_files(self.fonts), self.cats, self.trust)
        return result["a.ttf"], bad

    def test_valid_catalog_verifies(self):
        self.write(self.cats, "ok.cat", self.ms.catalog(self.hashes(self.data), NOW))
        entry, bad = self.run_verify()
        self.assertTrue(entry["verified"])
        self.assertEqual((entry["catalog"], entry["hash"], bad), ("ok.cat", "sha256", []))

    def test_sha1_only_is_accepted_and_reported(self):
        self.write(self.cats, "ok.cat", self.ms.catalog(self.hashes(self.data)[:1], NOW))
        entry, _ = self.run_verify()
        self.assertEqual((entry["verified"], entry["hash"]), (True, "sha1"))

    def test_tampered_font(self):
        self.write(self.cats, "ok.cat", self.ms.catalog(self.hashes(self.data), NOW))
        self.write(self.fonts, "a.ttf", self.data + b"x")
        entry, _ = self.run_verify()
        self.assertFalse(entry["verified"])

    def test_tampered_catalog(self):
        cat = bytearray(self.ms.catalog(self.hashes(self.data), NOW))
        # Change the listed hash of another file into the font's hash: the
        # content now lists the font but the signature no longer matches.
        other = hashlib.sha256(b"other").digest()
        cat = bytearray(self.ms.catalog([other, hashlib.sha1(b"other").digest()], NOW))
        pos = cat.index(other)
        cat[pos:pos + 32] = hashlib.sha256(self.data).digest()
        self.write(self.cats, "bad.cat", bytes(cat))
        entry, bad = self.run_verify()
        self.assertFalse(entry["verified"])
        self.assertEqual(bad, ["bad.cat"])

    def test_foreign_certificate(self):
        self.write(self.cats, "foreign.cat", self.other.catalog(self.hashes(self.data), NOW))
        entry, bad = self.run_verify()
        self.assertFalse(entry["verified"])
        self.assertEqual(bad, ["foreign.cat"])

    def test_foreign_root_in_trust_dir_is_detected(self):
        bad_trust = os.path.join(self.tmp.name, "bad-trust")
        self.other.write_trust(bad_trust)
        with open(os.path.join(bad_trust, "ca-test.pem"), "wb") as f:  # CA of a different chain
            f.write(catverify.read_bytes(os.path.join(self.trust, "ca-test.pem")))
        with self.assertRaises(catverify.Invalid):
            catverify.load_trust(bad_trust)

    def test_extra_certificate_in_a_pinned_file_is_refused(self):
        with open(os.path.join(self.trust, "ca-test.pem"), "ab") as f:
            f.write(self.other.ca.public_bytes(pki.serialization.Encoding.PEM))
        with self.assertRaises(catverify.Invalid):
            catverify.load_trust(self.trust)

    def test_pinned_certificates_of_the_repository(self):
        cas = catverify.load_trust(catverify.TRUST)
        self.assertEqual(len(cas), 1)

    def test_garbage_catalog_is_ignored(self):
        self.write(self.cats, "junk.cat", b"not a catalog")
        entry, _ = self.run_verify()
        self.assertFalse(entry["verified"])


if __name__ == "__main__":
    unittest.main()
