import json
import os
import sys
import tempfile
import unittest
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import detect  # noqa: E402

HERE = os.path.dirname(__file__)
ISO = ("https://software-static.download.prss.microsoft.com/dbazure/26300.1.260101-0000."
       "x_CLIENTENTERPRISEEVAL_OEMRET_x64FRE_en-us.iso")
LINK = "https://go.microsoft.com/fwlink/?LinkId=1000001&clcid=0x409&culture=en-us&country=us"


def page():
    with open(os.path.join(HERE, "fixtures", "evalcenter.html"), encoding="utf-8") as f:
        return f.read()


def fake(final=ISO, size=8 << 30, etag='"a"', modified="Mon", page_text=None, page_error=None, head_error=None):
    def fetch(url, method):
        if url == detect.PAGE:
            if page_error:
                raise page_error
            return url, {}, page() if page_text is None else page_text
        if head_error:
            raise head_error
        return final, {"Content-Length": str(size), "ETag": etag, "Last-Modified": modified}, ""
    return fetch


def state(**image):
    base = {"link": LINK, "url": ISO, "size": 8 << 30, "last_modified": "Mon", "etag": '"a"'}
    base.update(image)
    return {"image": base}


class DetectTest(unittest.TestCase):
    def test_finds_only_the_en_us_non_ltsc_link(self):
        self.assertEqual(detect.find_link(page()), LINK.replace("&clcid", "&clcid"))

    def test_unchanged(self):
        o = detect.observe(fetch=fake())
        self.assertTrue(detect.unchanged(o, state()))

    def test_new_image(self):
        new = ISO.replace("26300.1", "26300.2")
        o = detect.observe(fetch=fake(final=new))
        self.assertFalse(detect.unchanged(o, state()))

    def test_replaced_in_place(self):
        o = detect.observe(fetch=fake(etag='"b"'))
        self.assertFalse(detect.unchanged(o, state()))

    def test_page_changed(self):
        with self.assertRaises(detect.Unresolvable):
            detect.observe(fetch=fake(page_text="<html>new layout</html>"))

    def test_other_host_or_kind_of_image(self):
        for final in ("https://example.com/x_CLIENTENTERPRISEEVAL_en-us.iso",
                      "https://software-static.download.prss.microsoft.com/a/x_CLIENT_LTSC_EVAL_x64FRE_en-us.iso"):
            with self.assertRaises(detect.Unresolvable):
                detect.observe(fetch=fake(final=final))

    def test_dead_link(self):
        with self.assertRaises(detect.Unresolvable):
            detect.observe(fetch=fake(head_error=urllib.error.URLError("404")))

    def test_page_unreachable_falls_back_to_recorded_link(self):
        o = detect.observe(LINK, fetch=fake(page_error=urllib.error.URLError("403")))
        self.assertEqual(o["link"], LINK)
        self.assertTrue(o["note"])
        with self.assertRaises(detect.Unresolvable):
            detect.observe(None, fetch=fake(page_error=urllib.error.URLError("403")))

    def test_check_writes_issue_for_unresolvable(self):
        with tempfile.TemporaryDirectory() as d:
            args = type("A", (), {"state": os.path.join(d, "none.json"), "out": None,
                                  "issue": os.path.join(d, "issue.md")})
            real = detect.http
            detect.http = fake(page_text="<html></html>")
            try:
                detect.check(args)
            finally:
                detect.http = real
            with open(args.issue, encoding="utf-8") as f:
                self.assertIn("could not find", f.read())


if __name__ == "__main__":
    unittest.main()
