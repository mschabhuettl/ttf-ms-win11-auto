# ttf-ms-win11-auto

The Microsoft Windows 11 fonts (Arial, Calibri, Cambria, Consolas, Segoe UI,
Times New Roman and many more) for Fedora, installed and updated with dnf.

This is the Fedora counterpart of the Arch Linux AUR package
[ttf-ms-win11-auto](https://aur.archlinux.org/packages/ttf-ms-win11-auto),
built on Fedora's [lpf](https://github.com/leamas/lpf) (local package
factory) with the same package split. It does not depend on the AUR: it finds
new Windows images by itself and checks every font against Microsoft's signed
catalog files before a release.

It works on any current Fedora release, x86_64 and aarch64 alike (including
Fedora Asahi Remix on Apple silicon). All packages are `noarch`.

## Licence

**Installing `ttf-ms-win11-auto` means you accept Microsoft's license terms
for these fonts.** As with the AUR package, there is no separate prompt: the
fonts are downloaded and installed as part of the installation.

The fonts belong to Microsoft and its font suppliers. They are licensed under
Microsoft's license terms for Windows; they may only be used as permitted by
a valid Windows license and may not be redistributed. Read the terms
(`/usr/share/licenses/ttf-ms-win11/license.rtf` once installed, summary in
[eula.txt](eula.txt)) and decide for yourself whether you may use the fonts.
Whether these terms are enforceable outside Windows depends on where you live.

That is why this repository and the COPR project hold **only the recipe**. No
font file, no Windows image and nothing extracted from one is ever published
here, in the COPR, in CI artifacts or anywhere else. The fonts are downloaded
from Microsoft's own server and built into packages **on your machine**, for
your own use.

The recipe itself (spec files and scripts in this repository) is MIT licensed.

## Packages

| Package | Built where | Contents |
| --- | --- | --- |
| `ttf-ms-win11-auto` | COPR (public) | The recipe, lpf and dnf hooks, no fonts |
| `ttf-ms-win11` | your machine | Latin, Greek, Cyrillic and symbol fonts |
| `ttf-ms-win11-japanese` | your machine | Japanese fonts |
| `ttf-ms-win11-korean` | your machine | Korean fonts |
| `ttf-ms-win11-sea` | your machine | Southeast Asian fonts |
| `ttf-ms-win11-thai` | your machine | Thai fonts |
| `ttf-ms-win11-zh_cn` | your machine | Simplified Chinese fonts |
| `ttf-ms-win11-zh_tw` | your machine | Traditional Chinese fonts |
| `ttf-ms-win11-other` | your machine | Ebrima, Gadugi, MV Boli |

The fonts are installed to `/usr/share/fonts/ttf-ms-win11/`, the subpackages
in subdirectories of it (`japanese/`, `korean/`, ...).

## Install

By installing you accept Microsoft's license terms (see [Licence](#licence)).

```
sudo dnf copr enable mschabhuettl/ttf-ms-win11-auto
sudo dnf install ttf-ms-win11-auto
```

That is all. About a minute after dnf has finished, the fonts are built and
installed: about 450 MiB are downloaded from Microsoft, every font is checked
against the checksums of the recipe, and `ttf-ms-win11` with all
subpackages is installed. The build runs in the background as the
unprivileged user `pkg-build`; `lpf state` shows `OK` when it is done.

lpf comes from Fedora itself (it used to live in RPM Fusion, which is not
needed). Neither your user nor any lpf command is needed.

Check the result:

```
fc-list : family | grep -E 'Calibri|Segoe UI'
```

## Choosing subpackages

The first installation installs all subpackages. Remove the ones you don't
want:

```
sudo dnf remove ttf-ms-win11-zh_tw ttf-ms-win11-korean
```

Updates keep exactly the set you have: removed subpackages stay removed. The
main package `ttf-ms-win11` is required by all subpackages.

## Updates

```
sudo dnf upgrade
```

When Microsoft publishes a new Windows image, a new `ttf-ms-win11-auto` arrives with the next
`dnf upgrade`, and the fonts are rebuilt and updated within the same dnf run
(you see the progress in dnf's output). Installing the new recipe again counts
as accepting the license terms; if their text changed, this is noted in the
build log (`lpf log ttf-ms-win11`).

## When something goes wrong

A failed font build (no network, Microsoft's server unreachable, a checksum
mismatch) never makes dnf fail: dnf completes, prints what went wrong, and
`ttf-ms-win11-auto` stays installed. To retry, put your user in the
`pkg-build` group once (`sudo usermod -aG pkg-build $USER`, then log in
again) and run:

```
lpf update
```

`lpf state` shows where things stand, `lpf log ttf-ms-win11` shows the last
build log. The same lpf path (with a desktop notification) applies if
`ttf-ms-win11-auto` was installed or updated by a tool that does not run the
dnf hooks.

To turn the automatic build off and always use `lpf update`, comment out the
line in `/etc/dnf/libdnf5-plugins/actions.d/ttf-ms-win11-auto.actions`.

## Remove

```
sudo dnf remove 'ttf-ms-win11*'
```

This removes the fonts and the recipe package. lpf and the build tools stay
installed; remove them separately if you no longer need them.

## How the automatic build works

- **Upgrades:** `ttf-ms-win11-auto` ships an action for dnf5's actions plugin
  (`libdnf5-plugin-actions`). After every dnf transaction that installs or
  upgrades `ttf-ms-win11-auto`, it runs `dnf-hook.sh` as root, which lets lpf
  build `ttf-ms-win11` as `pkg-build` (without lpf's interactive license
  prompt) and installs the result with rpm, keeping the installed set of
  subpackages.
- **First installation:** dnf reads its plugins and actions when it starts, so
  the action cannot run in the transaction that installs it. The package's
  `%posttrans` scriptlet therefore starts the same script in the background
  (`systemd-run`), which waits for dnf to exit and then does the same. If the
  action has already done the work, the background run does nothing.
- The build dependencies are regular dependencies of `ttf-ms-win11-auto`,
  because a second dnf cannot run inside a dnf transaction.

## How the fonts are fetched

The fonts come from the Windows 11 Enterprise (en-US) evaluation image (ISO)
on Microsoft's download server. lpf runs the build as the unprivileged user
`pkg-build`, so nothing can be mounted the privileged way.
`extract-fonts.sh` therefore works like this:

1. **Partial download (default).** nbdkit's curl plugin exposes the ISO as a
   block device over HTTP range requests and nbdfuse mounts it as a file
   (FUSE, no root needed). `udf-extent.py` reads the UDF file system of the ISO
   and finds where `sources/install.wim` lies in it. A second nbdfuse mount
   exposes just that byte range, and `wimextract` (wimlib) reads only the font
   files from the WIM. Less than 500 MiB are transferred.
2. **Fallback: full download.** If FUSE is not available or the partial
   method fails, the whole ISO (about 8 GiB, twice that much free space
   needed) is downloaded, `install.wim` is unpacked with 7-Zip and the fonts
   are extracted from it. All temporary files are deleted afterwards.

Either way every font and the license text are checked against the SHA-256
checksums in `fonts.sha256` before they are packaged.

## Where the checksums come from

The checksums are not copied from anywhere. When the daily workflow finds a
new image, it fetches the fonts of `Windows/Fonts` and Microsoft's catalog
files (`Windows/System32/CatRoot/{F750E6C3-...}/*.cat`) from it and runs
`tools/catverify.py`:

- A catalog is a PKCS#7 signed list of file hashes. Its signature is checked
  with OpenSSL, as of the time the catalog was issued (Microsoft's signing
  certificates expire). Only **Microsoft Root Certificate Authority 2010**
  is pinned (`trust/`, SHA-256 fingerprint in `trust/fingerprints.txt`). The
  intermediate CA that comes with the catalog may be any one that chains to
  that root and was valid at the time of signing, so a new signing CA needs
  no change here. The signer certificate must allow code signing and
  Windows System Component Verification (1.3.6.1.4.1.311.10.3.6).
- Every file in `Windows/Fonts` (also the bitmap `.fon` files) and the license
  text must have its SHA-256 listed in such a catalog (SHA-1 only if no
  catalog lists the SHA-256, which does not happen in practice). The catalog
  that covers each font is recorded in `data/image.json`.
- Only then are the checksums adopted. A font without a valid entry blocks the
  release and opens an issue. So does a file that matches no rule in
  `data/rules.json`, which maps fonts to the subpackages (the split of the
  AUR package is the starting point).

The version is the Windows build of the image (`10.0.<build>.<revision>`). The
AUR package is looked at for information only: if it differs or lags behind,
the daily run logs a notice (and opens an issue if it lists other checksums
for the same version). No release depends on it and nothing in the build comes
from it.

On your machine nothing changes: lpf builds against the checksums in the
recipe.
## Detecting new images

A scheduled GitHub Actions workflow (`watch`) runs every day:

1. `tools/detect.py` reads the download link of the Windows 11 Enterprise
   en-US ISO from Microsoft's Evaluation Center page and follows it with HEAD
   requests only. The final URL, size, Last-Modified and ETag are compared
   with `data/image.json`. If nothing changed, nothing is downloaded. If the
   link cannot be found or leads to something unexpected, an issue is opened
   and nothing else happens.
2. For a new image the workflow scans it (see above), verifies the fonts,
   regenerates `fonts.sha256` and the spec files, runs lint, tests and the
   full install test, then commits, tags `v<version>-<release>` and submits a
   COPR build. Nothing from the image is uploaded or cached.
3. Every run re-enables the workflow through the API, so GitHub does not
   switch the schedule off after 60 days without activity.

## Repository layout

| Path | Purpose |
| --- | --- |
| `ttf-ms-win11-auto.spec` | Spec of the public lpf package |
| `ttf-ms-win11.spec.in` | Spec of the fonts packages, built locally by lpf (generated) |
| `fonts.sha256` | Verified checksums of the fonts and the license (generated) |
| `data/image.json` | Recorded image: URL, size, version, checksums, catalogs, AUR note |
| `data/rules.json` | Rule table: which font goes into which subpackage |
| `trust/` | Pinned Microsoft root certificate |
| `extract-fonts.sh` | Downloads and extracts the fonts during the local build |
| `udf-extent.py` | Locates a file in the ISO's UDF file system |
| `eula.txt` | Licence notice, also shown by `lpf update` |
| `dnf-hook.sh` | Builds and installs the fonts after dnf transactions |
| `ttf-ms-win11-auto.actions` | dnf5 actions plugin entry for `dnf-hook.sh` |
| `tools/detect.py` | Finds new images (HEAD requests only) |
| `tools/catverify.py` | Verifies fonts against Microsoft's signed catalogs |
| `tools/recipe.py` | Applies the rules, adopts an image, generates the files |
| `tools/aurinfo.py` | Compares with the AUR package (information only) |
| `tools/e2e-test.sh` | End-to-end test: install, upgrade, remove, `fc-list` |
| `tests/` | Unit tests (fixtures are generated, no Microsoft data) |

## Development

Lint, test and build the recipe package (on Fedora, with `lpf`, `rpm-build`,
`rpmlint`, `genisoimage`, `python3-cryptography` and `make` installed):

```
make lint
make test
make srpm
```

After editing `data/rules.json`, regenerate the derived files with
`tools/recipe.py generate`. `tools/detect.py check` shows whether Microsoft
published a new image. With a scan of an image (`extract-fonts.sh --scan URL
DIR`), `REAL_SCAN=DIR python3 -m unittest tests.test_real_image` verifies all
fonts and tries manipulated fonts and catalogs.

Run the end-to-end test in a throwaway container (it needs FUSE, hence
`--privileged`):

```
podman run --rm --privileged -v "$PWD:/src:Z" registry.fedoraproject.org/fedora:latest \
    /src/tools/e2e-test.sh          # or: ... e2e-test.sh copr
```

Using only dnf, it installs the recipe package built from the checkout (or
from the COPR), waits for the fonts and checks `fc-list`, removes a subpackage
and upgrades to a new release (the subpackage must stay removed), upgrades
again while Microsoft's server is unreachable (dnf must still succeed),
removes everything, and deletes all it downloaded or built.
