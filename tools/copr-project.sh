#!/usr/bin/bash
# Create the COPR project if it does not exist and keep its description and
# chroots current: every active Fedora release and rawhide, x86_64 and aarch64.
# Needs copr-cli with a valid ~/.config/copr.
set -euo pipefail

project="$(copr-cli whoami)/ttf-ms-win11-auto"

description='Microsoft Windows 11 fonts for Fedora, built on your own machine.

This project holds **only the recipe** (spec files and scripts), no fonts.
Installing ttf-ms-win11-auto means you accept Microsoft'"'"'s license terms for
the fonts. Right after installation and after every upgrade, a dnf hook
downloads the fonts from Microsoft and builds the ttf-ms-win11 packages with
lpf (local package factory) on your own machine, for your own use. The font
checksums come from Microsoft'"'"'s signed catalog files and are verified
before every release. Port of the AUR package ttf-ms-win11-auto.

Source: https://github.com/mschabhuettl/ttf-ms-win11-auto'

instructions='By installing ttf-ms-win11-auto you accept Microsoft'"'"'s license terms.

sudo dnf copr enable mschabhuettl/ttf-ms-win11-auto
sudo dnf install ttf-ms-win11-auto

The fonts are built and installed by the install itself, no other command is
needed. If that fails, "lpf update" retries.

See https://github.com/mschabhuettl/ttf-ms-win11-auto#readme for details,
choosing subpackages, updates and removal.'

args=(--description "$description" --instructions "$instructions")
while read -r chroot; do
    args+=(--chroot "$chroot")
done < <(copr-cli list-chroots | grep -E '^fedora-([0-9]+|rawhide)-(x86_64|aarch64)$' | sort)

if copr-cli get "$project" &>/dev/null; then
    copr-cli modify "${args[@]}" "$project"
else
    copr-cli create "${args[@]}" "$project"
fi
copr-cli get "$project"
