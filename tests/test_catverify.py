import datetime
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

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

    def test_entry_that_names_its_file(self):
        sha = hashlib.sha256(self.data).digest()
        self.write(self.cats, "n.cat", self.ms.catalog([sha], NOW, names={sha: "A.TTF"}))
        entry, _ = self.run_verify()
        self.assertTrue(entry["verified"])

    def test_entry_for_another_file_name_does_not_cover_the_font(self):
        sha = hashlib.sha256(self.data).digest()
        self.write(self.cats, "n.cat", self.ms.catalog([sha], NOW, names={sha: "b.ttf"}))
        self.assertFalse(self.run_verify()[0]["verified"])
        # another catalog that lists the same hash without a name still covers it
        self.write(self.cats, "plain.cat", self.ms.catalog([sha], NOW))
        entry, _ = self.run_verify()
        self.assertEqual((entry["verified"], entry["catalog"]), (True, "plain.cat"))

    def test_system_trust_store_is_not_consulted(self):
        pem = os.path.join(self.tmp.name, "foreign-root.pem")
        self.write(self.tmp.name, "foreign-root.pem", self.other.root.public_bytes(pki.serialization.Encoding.PEM))
        certdir = os.path.join(self.tmp.name, "certs")
        os.mkdir(certdir)
        subject_hash = subprocess.run(["openssl", "x509", "-in", pem, "-hash", "-noout"], check=True,
                                      capture_output=True, text=True).stdout.strip()
        shutil.copy(pem, os.path.join(certdir, subject_hash + ".0"))
        self.write(self.cats, "foreign.cat", self.other.catalog(self.hashes(self.data), NOW))
        env = {"SSL_CERT_DIR": certdir, "SSL_CERT_FILE": pem}
        with unittest.mock.patch.dict(os.environ, env):
            self.assertFalse(self.run_verify()[0]["verified"])

    def test_new_intermediate_under_the_same_root(self):
        newer = pki.Pki("reissued", NOW, root_of=self.ms)
        self.write(self.cats, "new.cat", newer.catalog(self.hashes(self.data), NOW))
        entry, bad = self.run_verify()
        self.assertEqual((entry["verified"], bad), (True, []))

    def test_expired_intermediate_is_fine_for_a_catalog_issued_while_valid(self):
        past = NOW - datetime.timedelta(days=400)
        old = pki.Pki("old", past, root_of=self.ms)  # the root lives for ten years
        self.write(self.cats, "old.cat", old.catalog(self.hashes(self.data), past))
        self.assertTrue(self.run_verify()[0]["verified"])
        self.write(self.cats, "old.cat", old.catalog(self.hashes(self.data), NOW))  # signed after expiry
        self.assertFalse(self.run_verify()[0]["verified"])

    def test_signer_without_the_extended_key_usages(self):
        for label, eku in (("none", None), ("code only", [pki.CODE_SIGNING]),
                           ("component only", [pki.SYSTEM_COMPONENT])):
            with self.subTest(label):
                bad_signer = pki.Pki(label, NOW, root_of=self.ms, eku=eku)
                self.write(self.cats, "x.cat", bad_signer.catalog(self.hashes(self.data), NOW))
                entry, bad = self.run_verify()
                self.assertEqual((entry["verified"], bad), (False, ["x.cat"]))

    def test_intermediate_missing_from_the_catalog(self):
        self.write(self.cats, "x.cat", self.ms.catalog(self.hashes(self.data), NOW, embed_ca=False))
        self.assertFalse(self.run_verify()[0]["verified"])

    def test_foreign_root_with_the_same_names(self):
        twin = pki.Pki("good", NOW)  # same subject names, other keys
        self.write(self.cats, "twin.cat", twin.catalog(self.hashes(self.data), NOW))
        entry, bad = self.run_verify()
        self.assertEqual((entry["verified"], bad), (False, ["twin.cat"]))

    def test_wrong_pin(self):
        bad_trust = os.path.join(self.tmp.name, "bad-trust")
        self.other.write_trust(bad_trust)
        with open(os.path.join(bad_trust, "root-test.pem"), "wb") as f:  # a different certificate
            f.write(catverify.read_bytes(os.path.join(self.trust, "root-test.pem")))
        with self.assertRaises(catverify.Invalid):
            catverify.load_trust(bad_trust)

    def test_intermediate_in_the_trust_dir_is_refused(self):
        with open(os.path.join(self.trust, "ca-test.pem"), "wb") as f:
            f.write(self.ms.ca.public_bytes(pki.serialization.Encoding.PEM))
        with open(os.path.join(self.trust, "fingerprints.txt"), "a") as f:
            f.write(hashlib.sha256(self.ms.ca.public_bytes(pki.serialization.Encoding.DER)).hexdigest()
                    + "  ca-test.pem\n")
        with self.assertRaises(catverify.Invalid):
            catverify.load_trust(self.trust)

    def test_extra_certificate_in_a_pinned_file_is_refused(self):
        with open(os.path.join(self.trust, "root-test.pem"), "ab") as f:
            f.write(self.other.root.public_bytes(pki.serialization.Encoding.PEM))
        with self.assertRaises(catverify.Invalid):
            catverify.load_trust(self.trust)

    def test_pinned_certificates_of_the_repository(self):
        roots = catverify.load_trust(catverify.TRUST)
        self.assertEqual([os.path.basename(r) for r in roots], ["root-ms-root-ca-2010.pem"])

    def test_garbage_catalog_is_ignored(self):
        self.write(self.cats, "junk.cat", b"not a catalog")
        entry, _ = self.run_verify()
        self.assertFalse(entry["verified"])


if __name__ == "__main__":
    unittest.main()
