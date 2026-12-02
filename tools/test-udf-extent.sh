#!/usr/bin/bash
# Unit test for udf-extent.py on a small UDF image built with genisoimage.
set -euo pipefail

root=$(dirname "$(dirname "$(realpath "$0")")")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

mkdir -p "$tmp/tree/sources" "$tmp/tree/other"
head -c 3000000 /dev/urandom > "$tmp/tree/sources/install.wim"
head -c 5000 /dev/urandom > "$tmp/tree/other/file.bin"
for i in $(seq 200); do : > "$tmp/tree/sources/padding-file-with-a-long-name-$i.txt"; done
genisoimage -quiet -udf -o "$tmp/test.iso" "$tmp/tree"

for path in sources/install.wim SOURCES/Install.WIM other/file.bin; do
    read -r offset size < <(python3 -I "$root/udf-extent.py" "$tmp/test.iso" "$path")
    expected=$tmp/tree/$(echo "$path" | tr 'A-Z' 'a-z')
    [ "$size" = "$(stat -c %s "$expected")" ] || { echo "FAIL: size of $path" >&2; exit 1; }
    cmp <(tail -c +$((offset + 1)) "$tmp/test.iso" | head -c "$size") "$expected" ||
        { echo "FAIL: content of $path" >&2; exit 1; }
    echo "ok: $path at $offset, $size bytes"
done

if python3 -I "$root/udf-extent.py" "$tmp/test.iso" sources/missing.wim 2>/dev/null; then
    echo "FAIL: missing file found" >&2; exit 1
fi
echo "ok: missing file reported"
