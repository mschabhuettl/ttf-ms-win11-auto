import datetime
import hashlib
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
sys.path.insert(0, os.path.dirname(__file__))
import aurinfo  # noqa: E402
import pki  # noqa: E402
import recipe  # noqa: E402

NOW = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
URL = ("https://software-static.download.prss.microsoft.com/dbazure/26300.9.260101-0000."
       "x_CLIENTENTERPRISEEVAL_OEMRET_x64FRE_en-us.iso")
WIMINFO = ("Edition ID:             EnterpriseEval\nLanguages:              en-US \nMajor Version:          10\n"
           "Minor Version:          0\nBuild:                  26300\nService Pack Build:     9\n")
RULES = {"packages": [], "rules": [
    {"package": "", "names": ["a.ttf"]}, {"package": "korean", "names": ["k.ttc"]},
    {"package": None, "pattern": r"\.fon$"}]}
OBSERVED = {"link": "l", "url": URL, "size": 1, "last_modified": "m", "etag": "e"}


class AdoptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pki = pki.Pki("good", NOW)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.scan = tmp.name
        self.trust = os.path.join(tmp.name, "trust")
        self.pki.write_trust(self.trust)
        for d in ("fonts", "catalogs"):
            os.mkdir(os.path.join(self.scan, d))
        self.files = {"fonts/a.ttf": b"a", "fonts/k.ttc": b"k", "fonts/old.fon": b"f",
                      "license.rtf": b"license", "wiminfo.txt": WIMINFO.encode()}
        self.listed = [b"a", b"k", b"f", b"license"]

    def adopt(self, previous=None, observed=OBSERVED):
        for name, data in self.files.items():
            with open(os.path.join(self.scan, name), "wb") as f:
                f.write(data)
        hashes = [h(x).digest() for x in self.listed for h in (hashlib.sha1, hashlib.sha256)]
        with open(os.path.join(self.scan, "catalogs", "x.cat"), "wb") as f:
            f.write(self.pki.catalog(hashes, NOW))
        return recipe.adopt_files(self.scan, observed, RULES, previous, self.trust)

    def test_adopt(self):
        state = self.adopt()
        self.assertEqual(state["version"], "10.0.26300.9")
        self.assertEqual([f["path"] for f in state["files"]], ["a.ttf", "korean/k.ttc"])  # .fon is skipped
        self.assertEqual(state["files"][0]["sha256"], hashlib.sha256(b"a").hexdigest())
        self.assertEqual(state["release"], 1)
        self.assertIn(f"{hashlib.sha256(b'license').hexdigest()}  license.rtf\n", recipe.sums_text(state))

    def test_font_without_rule_blocks(self):
        self.files["fonts/new.ttf"] = b"n"
        self.listed.append(b"n")
        with self.assertRaisesRegex(recipe.Blocked, "no rule.*new.ttf"):
            self.adopt()

    def test_font_not_in_catalog_blocks(self):
        self.listed.remove(b"k")
        with self.assertRaisesRegex(recipe.Blocked, "no valid entry.*k.ttc"):
            self.adopt()

    def test_license_not_in_catalog_blocks(self):
        self.listed.remove(b"license")
        with self.assertRaisesRegex(recipe.Blocked, "license.rtf"):
            self.adopt()

    def test_url_and_image_must_agree(self):
        with self.assertRaisesRegex(recipe.Blocked, "names build"):
            self.adopt(observed={**OBSERVED, "url": URL.replace("26300.9", "26100.9")})

    def test_release_number(self):
        first = self.adopt()
        self.assertEqual(self.adopt(first)["release"], 1)
        self.files["fonts/a.ttf"] = b"a2"
        self.listed.append(b"a2")
        self.assertEqual(self.adopt(first)["release"], 2)

    def test_returning_version_continues_its_numbering(self):
        a = self.adopt()
        self.files["wiminfo.txt"] = WIMINFO.replace("26300", "26400").encode()
        b = self.adopt(a, {**OBSERVED, "url": URL.replace("26300.9", "26400.9")})
        self.assertEqual((b["version"], b["release"]), ("10.0.26400.9", 1))
        self.files["wiminfo.txt"] = WIMINFO.encode()
        again = self.adopt(b)
        self.assertEqual((again["version"], again["release"]), ("10.0.26300.9", 2))
        self.assertEqual(again["releases"], {"10.0.26300.9": 2, "10.0.26400.9": 1})


class AurTest(unittest.TestCase):
    def pkgbuild(self, ver, sums):
        arrays = "".join(f"{n}=(\n# (comment)\n)\n" for n in aurinfo.ARRAYS[1:])
        return (f"pkgver={ver}\n_ttf_ms_win11=(\n# Normal (x)\n'a.ttf'\n)\n{arrays}"
                f"_sha256sums=('{sums}'\n'{'0' * 64}')\n")

    def state(self):
        return {"version": "10.0.26300.9", "files": [{"path": "a.ttf", "sha256": "1" * 64}]}

    def test_statuses(self):
        for ver, sha, status in (("10.0.26300.9", "1" * 64, "confirmed"), ("10.0.26300.9", "2" * 64, "mismatch"),
                                 ("10.0.26100.1", "2" * 64, "behind"), ("10.0.26400.1", "1" * 64, "ahead")):
            self.assertEqual(aurinfo.compare(self.state(), self.pkgbuild(ver, sha))["status"], status)

    def test_changed_layout(self):
        self.assertEqual(aurinfo.compare(self.state(), "pkgver=1\n")["status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
