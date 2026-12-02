"""Checks against a real image scan (output of "extract-fonts.sh --scan").

Skipped unless REAL_SCAN names the scan directory. The data is only read, and
the manipulated copies live in a temporary directory that is deleted.
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import catverify  # noqa: E402

SCAN = os.environ.get("REAL_SCAN")


@unittest.skipUnless(SCAN, "REAL_SCAN not set")
class RealImageTest(unittest.TestCase):
    def test_every_font_is_verified(self):
        result, bad = catverify.verify(catverify.font_files(os.path.join(SCAN, "fonts")),
                                       os.path.join(SCAN, "catalogs"))
        unverified = [n for n, e in result.items() if not e["verified"]]
        print(f"\nreal image: {len(result) - len(unverified)} of {len(result)} fonts verified, "
              f"{len(bad)} catalogs with failing signatures")
        self.assertEqual(unverified, [])
        self.assertGreater(len(result), 300)
        self.assertEqual(bad, [])

    def test_manipulated_font_and_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            fonts, cats = os.path.join(tmp, "fonts"), os.path.join(tmp, "cats")
            os.mkdir(fonts)
            shutil.copytree(os.path.join(SCAN, "catalogs"), cats)
            shutil.copy(os.path.join(SCAN, "fonts", "arial.ttf"), fonts)
            shutil.copy(os.path.join(SCAN, "fonts", "calibri.ttf"), fonts)
            files = catverify.font_files(fonts)
            good, _ = catverify.verify(files, cats)
            self.assertTrue(good["arial.ttf"]["verified"] and good["calibri.ttf"]["verified"])
            with open(files["arial.ttf"], "r+b") as f:  # one flipped bit in the font
                f.seek(1000)
                b = f.read(1)
                f.seek(1000)
                f.write(bytes([b[0] ^ 1]))
            needle = bytes.fromhex(good["calibri.ttf"]["sha256"])
            flipped = []
            for name in os.listdir(cats):  # every catalog that lists the font gets one flipped bit
                with open(os.path.join(cats, name), "r+b") as f:
                    data = f.read()
                    pos = data.find(needle)
                    if pos >= 0:
                        f.seek(pos)
                        f.write(bytes([data[pos] ^ 1]))
                        flipped.append(name)
            self.assertIn(good["calibri.ttf"]["catalog"], flipped)
            bad_result, bad = catverify.verify(files, cats)
            self.assertFalse(bad_result["arial.ttf"]["verified"])
            self.assertFalse(bad_result["calibri.ttf"]["verified"])


if __name__ == "__main__":
    unittest.main()
