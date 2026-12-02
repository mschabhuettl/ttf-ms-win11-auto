#!/usr/bin/bash
# Fetch the Windows 11 fonts from Microsoft's evaluation ISO and verify them.
#
# Usage: extract-fonts.sh ISO_URL SUMS DESTDIR
#        extract-fonts.sh --scan ISO_URL DESTDIR
#
# SUMS lists "sha256  path" lines, where path is a font file name, optionally
# prefixed with a subpackage directory (japanese/msgothic.ttc), and the line
# for license.rtf. The verified fonts end up in DESTDIR at these paths, the
# image's EULA as DESTDIR/license.rtf.
#
# --scan (used by the maintainers' workflow, not by package builds) extracts
# everything needed to derive and verify a new recipe instead: DESTDIR/fonts
# (all of Windows/Fonts), DESTDIR/catalogs (Microsoft's signed catalogs),
# DESTDIR/license.rtf and DESTDIR/wiminfo.txt. Nothing is checked here, see
# tools/recipe.py.
#
# Method 1 (partial download, about 340 MiB): nbdkit exposes the ISO over
# HTTP range requests and nbdfuse mounts it as a file. udf-extent.py finds
# sources/install.wim inside the UDF file system, a second nbdfuse mount
# exposes just that byte range, and wimextract reads only the font data.
# Everything runs as an unprivileged user; it needs FUSE (/dev/fuse and
# fusermount3).
#
# Method 2 (fallback, also when method 1 fails midway): download the full ISO (about 5 GiB, 10 GiB of free
# space needed), unpack install.wim with 7z and extract the fonts from it. Set EXTRACT_METHOD=full to force this method.

set -euo pipefail

if [ "$1" = --scan ]; then
    scan=1
    iso_url=$2
    dest=$3
else
    scan=0
    iso_url=$1
    sums=$(realpath "$2")
    dest=$3
fi
here=$(dirname "$(realpath "$0")")

mkdir -p "$dest"
dest=$(realpath "$dest")
work=$(mktemp -d "$dest/../extract.XXXXXX")
# FUSE mount points live in /tmp: some hosts (Ubuntu's AppArmor profile for
# fusermount3) only allow unprivileged FUSE mounts below a few such paths.
mnt=$(mktemp -d /tmp/ttf-ms-win11.XXXXXX)
mounts=()
pids=()

cleanup() {
    local m
    for m in "${mounts[@]}"; do
        fusermount3 -u "$m" 2>/dev/null || fusermount3 -uz "$m" 2>/dev/null || :
    done
    # nbdfuse may still be retrying a mount that never appeared.
    kill "${pids[@]}" 2>/dev/null || :
    wait 2>/dev/null || :
    rm -rf "$work"
    rmdir "$mnt"/* "$mnt" 2>/dev/null || :
}
trap cleanup EXIT

# Paths inside install.wim, one per line, for wimextract @LISTFILE.
{
    if [ $scan = 1 ]; then
        echo '/Windows/Fonts/*'
        echo '/Windows/System32/CatRoot/{F750E6C3-38EE-11D1-85E5-00C04FC295EE}/*.cat'
    else
        while read -r _ path; do
            [ "$path" = license.rtf ] || echo "/Windows/Fonts/${path##*/}"
        done < "$sums"
    fi
    echo '/Windows/System32/Licenses/neutral/*/*/license.rtf'
} > "$work/wimpaths"

# mount_nbd DIR NBDKIT_ARGS...: mount an nbdkit export at DIR/nbd.
mount_nbd() {
    local dir=$1 i
    shift
    mkdir -p "$dir"
    nbdfuse "$dir" --command nbdkit -s "$@" &
    mounts+=("$dir")
    pids+=($!)
    for i in $(seq 120); do
        [ -s "$dir/nbd" ] && return 0
        kill -0 $! 2>/dev/null || return 1
        sleep 0.5
    done
    return 1
}

online_wim() {
    local offset size
    echo "- Mounting the ISO over HTTP (nbdkit, nbdfuse)"
    mount_nbd "$mnt/iso" curl "$iso_url" --filter=retry-request retry-request-retries=5 || return 1
    read -r offset size < <(python3 -I "$here/udf-extent.py" "$mnt/iso/nbd" sources/install.wim) ||
        return 1
    echo "- install.wim: offset $offset, $size bytes"
    mount_nbd "$mnt/wim" curl "$iso_url" --filter=offset offset="$offset" range="$size" \
        --filter=retry-request retry-request-retries=5
}

local_wim() {
    local need free
    need=$(curl -sIL "$iso_url" | tr -d '\r' | awk 'tolower($1) == "content-length:" { n = $2 } END { print n }')
    [ -n "$need" ] || { echo "Cannot determine the size of $iso_url" >&2; exit 1; }
    free=$(( $(stat -f --format='%a*%S' "$work") ))
    if (( need * 2 > free )); then
        echo "Not enough free disk space: need $(( need * 2 / 1048576 )) MiB, have $(( free / 1048576 )) MiB" >&2
        exit 1
    fi
    echo "- Downloading the full ISO ($(( need / 1048576 )) MiB)"
    curl -fL --retry 3 -o "$work/windows.iso" "$iso_url"
    echo "- Unpacking install.wim"
    7z e -tudf -o"$work" "$work/windows.iso" sources/install.wim >/dev/null
    rm -f "$work/windows.iso"
}

extract() {
    echo "- Extracting fonts from install.wim"
    rm -rf "$work/out"
    [ $scan = 0 ] || wiminfo "$1" 1 > "$work/wiminfo.txt" || return 1
    wimextract "$1" 1 @"$work/wimpaths" --dest-dir="$work/out" --no-acls --no-attributes
}

if [ "${EXTRACT_METHOD:-partial}" = full ] || ! { online_wim && extract "$mnt/wim/nbd"; }; then
    [ "${EXTRACT_METHOD:-partial}" = full ] || echo "- Partial download failed, falling back to the full ISO"
    local_wim
    extract "$work/install.wim"
    rm -f "$work/install.wim"
fi

if [ $scan = 1 ]; then
    mkdir -p "$dest/catalogs"
    mv "$work/out/Windows/Fonts" "$dest/fonts"
    mv "$work"/out/Windows/System32/CatRoot/*/*.cat "$dest/catalogs/"
    mv "$work/wiminfo.txt" "$dest/wiminfo.txt"
    find "$work/out" -name license.rtf | sort | head -1 | xargs -I{} mv {} "$dest/license.rtf"
    [ -f "$dest/license.rtf" ] || { echo "Missing in the image: license.rtf" >&2; exit 1; }
    echo "- Scanned $(ls "$dest/fonts" | wc -l) files of Windows/Fonts and $(ls "$dest/catalogs" | wc -l) catalogs"
    exit 0
fi

while read -r _ path; do
    [ "$path" = license.rtf ] && continue
    src=$work/out/Windows/Fonts/${path##*/}
    [ -f "$src" ] || { echo "Missing in the image: $path" >&2; exit 1; }
    install -Dpm 644 "$src" "$dest/$path"
done < "$sums"
find "$work/out" -name license.rtf | sort | head -1 | xargs -I{} install -pm 644 {} "$dest/license.rtf"
[ -f "$dest/license.rtf" ] || { echo "Missing in the image: license.rtf" >&2; exit 1; }

echo "- Verifying file integrity"
(cd "$dest" && sha256sum -c --quiet "$sums")
echo "- All $(wc -l < "$sums") files verified"
