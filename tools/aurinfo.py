#!/usr/bin/python3
"""Compare the recipe with the Arch Linux AUR package ttf-ms-win11-auto.

aurinfo.py [--state FILE] [--pkgbuild FILE] [--out FILE] [--issue FILE]

Information only: no release depends on it. The PKGBUILD is parsed as text,
never executed. Prints one status:
  confirmed    same version, every checksum the AUR lists matches
  mismatch     same version, but checksums differ (--issue gets a body)
  behind       the AUR has an older version (it has not caught up yet)
  ahead        the AUR has a newer version than the recipe
  unavailable  the PKGBUILD could not be fetched or parsed
--out writes the result as JSON for "recipe.py aur".
"""

import argparse
import datetime
import http.client
import json
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "https://aur.archlinux.org/cgit/aur.git/plain/PKGBUILD?h=ttf-ms-win11-auto"
ARRAYS = ("_ttf_ms_win11", "_ttf_ms_win11_japanese", "_ttf_ms_win11_korean", "_ttf_ms_win11_sea",
          "_ttf_ms_win11_thai", "_ttf_ms_win11_zh_cn", "_ttf_ms_win11_zh_tw", "_ttf_ms_win11_other")


def array(text, name):
    text = "\n".join(re.sub(r"(^|\s)#.*$", "", line) for line in text.splitlines())
    m = re.search(rf"^{name}=\((.*?)\)", text, re.M | re.S)
    if not m:
        raise ValueError(f"no array {name}")
    return [w.strip("'\"") for w in m.group(1).split()]


def parse(text):
    ver = re.search(r"^pkgver=(\S+)", text, re.M)
    if not ver:
        raise ValueError("no pkgver")
    fonts = [f for name in ARRAYS for f in array(text, name)]
    sums = array(text, "_sha256sums")
    if len(sums) != len(fonts) + 1:  # the last one belongs to license.rtf
        raise ValueError("checksum count does not match the font lists")
    return ver.group(1), dict(zip((f.lower() for f in fonts), sums))


def version_key(v):
    return [int(x) for x in re.findall(r"\d+", v)]


def compare(state, text):
    try:
        version, aur = parse(text)
    except ValueError as e:
        return {"status": "unavailable", "notes": [str(e)]}
    mine = {f["path"].rpartition("/")[2].lower(): f["sha256"] for f in state["files"]}
    result = {"aur_version": version, "notes": []}
    if version_key(version) < version_key(state["version"]):
        result["status"] = "behind"
    elif version_key(version) > version_key(state["version"]):
        result["status"] = "ahead"
    else:
        diff = sorted(n for n, h in aur.items() if mine.get(n) != h)
        result["status"] = "mismatch" if diff else "confirmed"
        result["notes"] = [f"differs: {n}" for n in diff]
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--state", default=os.path.join(ROOT, "data", "image.json"))
    p.add_argument("--pkgbuild")
    p.add_argument("--out")
    p.add_argument("--issue")
    args = p.parse_args()
    with open(args.state, encoding="utf-8") as f:
        state = json.load(f)
    try:
        if args.pkgbuild:
            with open(args.pkgbuild, encoding="utf-8") as f:
                text = f.read()
        else:
            req = urllib.request.Request(URL, headers={"User-Agent": "aurinfo"})
            text = urllib.request.urlopen(req, timeout=60).read().decode()
        result = compare(state, text)
    except (OSError, ValueError, http.client.HTTPException) as e:
        result = {"status": "unavailable", "notes": [str(e)]}
    result["checked"] = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    print(result["status"])
    for n in result["notes"][:20]:
        print("  " + n, file=sys.stderr)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
    if result["status"] == "mismatch" and args.issue:
        with open(args.issue, "w", encoding="utf-8") as f:
            f.write(f"The AUR package has the same version ({state['version']}) as the recipe, but different "
                    "checksums:\n\n" + "\n".join(f"- {n}" for n in result["notes"]) +
                    "\n\nThis is information only, no release depended on it. The recipe's checksums were "
                    "verified against Microsoft's signed catalogs.\n")


if __name__ == "__main__":
    main()
