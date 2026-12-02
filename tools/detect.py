#!/usr/bin/python3
"""Find out whether Microsoft's Windows 11 Enterprise evaluation image changed.

detect.py check [--state FILE] [--out FILE] [--issue FILE]
    Resolve the download link of the Windows 11 Enterprise (en-US, 64-bit) ISO
    on Microsoft's Evaluation Center page, follow it with HEAD requests only
    and compare the final URL, size, Last-Modified and ETag with the recorded
    state (data/image.json). Nothing is downloaded. Prints one of:
      unchanged     same image
      changed       a new or replaced image; --out gets its data as JSON
      unresolvable  link not found or not the expected kind of image;
                    --issue gets an issue body
    When GITHUB_OUTPUT is set, the status is written there too.

If the Evaluation Center page cannot be fetched (it sometimes refuses
automated clients), the link recorded in the state is used instead.
"""

import argparse
import html.parser
import json
import os
import re
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "data", "image.json")
PAGE = "https://www.microsoft.com/en-us/evalcenter/download-windows-11-enterprise"
LABEL = re.compile(r"Download Windows 11 Enterprise ISO 64-bit \(en-US\)")
LINK = re.compile(r"https://go\.microsoft\.com/fwlink/\?[\w=&%.-]+")
ISO = re.compile(r"https://software-static\.download\.prss\.microsoft\.com/[\w./%~-]+"
                 r"_CLIENTENTERPRISEEVAL_[\w-]*en-us\.iso")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0",
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}


class Unresolvable(Exception):
    pass


class Anchors(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and LABEL.search(a.get("aria-label") or ""):
            self.found.append(a.get("data-target") or a.get("href") or "")


def find_link(page):
    """The fwlink of the right download button on the Evaluation Center page."""
    parser = Anchors()
    parser.feed(page)
    links = {u for u in parser.found if LINK.fullmatch(u)}
    if len(links) != 1:
        raise Unresolvable(f"found {len(links)} matching download links on the Evaluation Center page")
    return links.pop()


def http(url, method="GET"):
    """Return (final URL, headers, body) of a request that follows redirects."""
    req = urllib.request.Request(url, headers=HEADERS, method=method)
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read().decode("utf-8", "replace") if method == "GET" else ""
        return resp.geturl(), resp.headers, body


def observe(recorded_link=None, fetch=None):
    """Return the data of the current image. fetch(url, method) is replaceable
    for tests."""
    fetch = fetch or http
    note = None
    try:
        link = find_link(fetch(PAGE, "GET")[2])
    except urllib.error.URLError as e:
        if not recorded_link:
            raise Unresolvable(f"the Evaluation Center page cannot be fetched: {e}") from None
        link, note = recorded_link, f"the Evaluation Center page cannot be fetched ({e}); using the recorded link"
    try:
        url, headers, _ = fetch(link, "HEAD")
    except urllib.error.URLError as e:
        raise Unresolvable(f"the download link {link} does not resolve: {e}") from None
    if not ISO.fullmatch(url):
        raise Unresolvable(f"the download link {link} leads to {url}, which is not a Windows 11 Enterprise "
                           "evaluation ISO on Microsoft's download server")
    try:
        size = int(headers["Content-Length"])
    except (KeyError, ValueError):
        raise Unresolvable(f"no Content-Length for {url}") from None
    if size < 1 << 30:
        raise Unresolvable(f"{url} is only {size} bytes")
    return {"link": link, "url": url, "size": size, "last_modified": headers.get("Last-Modified"),
            "etag": headers.get("ETag"), "note": note}


def unchanged(observed, state):
    image = state["image"]
    return all(observed[k] == image[k] for k in ("url", "size", "last_modified", "etag"))


def check(args):
    state = None
    if os.path.exists(args.state):
        with open(args.state, encoding="utf-8") as f:
            state = json.load(f)
    status, observed = "unchanged", None
    try:
        observed = observe(state["image"]["link"] if state else None)
        if observed["note"]:
            print("warning: " + observed["note"], file=sys.stderr)
        if not state or not unchanged(observed, state):
            status = "changed"
    except Unresolvable as e:
        status = "unresolvable"
        print(f"unresolvable: {e}", file=sys.stderr)
        if args.issue:
            with open(args.issue, "w", encoding="utf-8") as f:
                f.write(f"The daily check could not find the Windows 11 Enterprise evaluation image:\n\n> {e}\n\n"
                        f"Page: {PAGE}\n\nMicrosoft probably changed the page or the link scheme. Nothing was "
                        "released; tools/detect.py needs a look.\n")
    print(status)
    if status == "changed" and args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(observed, f, indent=1)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"status={status}\n")
            if observed:
                f.write(f"url={observed['url']}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--state", default=STATE)
    c.add_argument("--out")
    c.add_argument("--issue")
    args = parser.parse_args()
    check(args)


if __name__ == "__main__":
    main()
