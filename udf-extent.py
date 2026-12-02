#!/usr/bin/python3
"""Print the byte offset and length of one file inside a UDF image.

Usage: udf-extent.py IMAGE PATH

IMAGE is a seekable file (for example an ISO exposed by nbdfuse) and PATH a
slash separated path inside it, such as sources/install.wim. The output is
"OFFSET LENGTH". Only files stored as one contiguous run of blocks are
supported; anything else exits with status 2, so the caller can fall back to
a full download.
"""

import struct
import sys

SECTOR = 2048


def read(f, pos, size):
    f.seek(pos)
    data = f.read(size)
    if len(data) != size:
        sys.exit("udf-extent: short read")
    return data


def tag(data, expected):
    ident = struct.unpack_from("<H", data, 0)[0]
    if ident != expected:
        sys.exit(f"udf-extent: expected descriptor {expected}, found {ident}")


def entry_extents(f, part_start, bs, lbn):
    """Return (length, [(abs_offset, length), ...]) of a (extended) file entry."""
    data = read(f, part_start + lbn * bs, bs)
    ident = struct.unpack_from("<H", data, 0)[0]
    if ident == 261:  # File Entry
        ea_off, ad_off = 168, 176
    elif ident == 266:  # Extended File Entry
        ea_off, ad_off = 208, 216
    else:
        sys.exit(f"udf-extent: unexpected entry descriptor {ident}")
    alloc = struct.unpack_from("<H", data, 34)[0] & 7
    size = struct.unpack_from("<Q", data, 56)[0]
    l_ea, l_ad = struct.unpack_from("<II", data, ea_off)
    ads = data[ad_off + l_ea:ad_off + l_ea + l_ad]
    if alloc == 3:  # data embedded in the entry
        return size, [("embedded", ads)]
    step = {0: 8, 1: 16}.get(alloc)
    if step is None:
        sys.exit(f"udf-extent: unsupported allocation type {alloc}")
    extents = []
    for i in range(0, len(ads), step):
        length, pos = struct.unpack_from("<II", ads, i)
        if length & 0x3FFFFFFF == 0:
            break
        if length >> 30:
            sys.exit("udf-extent: unrecorded or continued extents are not supported")
        extents.append((part_start + pos * bs, length))
    return size, extents


def read_entry(f, part_start, bs, lbn):
    size, extents = entry_extents(f, part_start, bs, lbn)
    if extents and extents[0][0] == "embedded":
        return extents[0][1][:size]
    data = b"".join(read(f, off, length) for off, length in extents)
    return data[:size]


def lookup(f, part_start, bs, dir_lbn, name):
    data = read_entry(f, part_start, bs, dir_lbn)
    pos = 0
    while pos + 38 <= len(data):
        tag(data[pos:], 257)
        chars, l_fi = data[pos + 18], data[pos + 19]
        icb_lbn = struct.unpack_from("<I", data, pos + 24)[0]
        l_iu = struct.unpack_from("<H", data, pos + 36)[0]
        raw = data[pos + 38 + l_iu:pos + 38 + l_iu + l_fi]
        pos += (38 + l_iu + l_fi + 3) & ~3
        if chars & 8 or not raw:  # parent entry
            continue
        text = raw[1:].decode("utf-16-be" if raw[0] == 16 else "latin-1")
        if text.lower() == name.lower():
            return icb_lbn
    sys.exit(f"udf-extent: {name} not found")


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    with open(sys.argv[1], "rb") as f:
        avdp = read(f, 256 * SECTOR, SECTOR)
        tag(avdp, 2)
        vds_len, vds_loc = struct.unpack_from("<II", avdp, 16)
        part_start = bs = fsd = None
        for i in range(vds_len // SECTOR):
            d = read(f, (vds_loc + i) * SECTOR, SECTOR)
            ident = struct.unpack_from("<H", d, 0)[0]
            if ident == 5:  # Partition Descriptor
                part_start = struct.unpack_from("<I", d, 188)[0] * SECTOR
            elif ident == 6:  # Logical Volume Descriptor
                bs = struct.unpack_from("<I", d, 212)[0]
                fsd = struct.unpack_from("<I", d, 252)[0]
            elif ident == 8:  # Terminating Descriptor
                break
        if None in (part_start, bs, fsd):
            sys.exit("udf-extent: volume descriptors incomplete")
        fsd_data = read(f, part_start + fsd * bs, bs)
        tag(fsd_data, 256)
        lbn = struct.unpack_from("<I", fsd_data, 404)[0]
        for name in sys.argv[2].strip("/").split("/"):
            lbn = lookup(f, part_start, bs, lbn, name)
        size, extents = entry_extents(f, part_start, bs, lbn)
    if extents and extents[0][0] == "embedded":
        print("udf-extent: file data is embedded in its entry", file=sys.stderr)
        sys.exit(2)
    start = extents[0][0] if extents else 0
    end = start
    for off, length in extents:
        if off != end:
            print("udf-extent: file is fragmented", file=sys.stderr)
            sys.exit(2)
        end = off + length
    print(start, size)


if __name__ == "__main__":
    main()
