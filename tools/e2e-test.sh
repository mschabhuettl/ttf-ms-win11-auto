#!/usr/bin/bash
# End-to-end test on a disposable Fedora system (container or CI job), as root.
#
#   podman run --rm --privileged -v "$PWD:/src:Z" registry.fedoraproject.org/fedora:latest \
#       /src/tools/e2e-test.sh [local|copr]
#
# local (default) installs ttf-ms-win11-auto from a local repository (createrepo_c)
# with packages built from this checkout, copr installs it from the COPR project. Only dnf is used, no lpf command and no
# group change:
#   1. dnf install: the hook builds and installs all fonts, fc-list shows them
#   2. dnf remove of one subpackage, then dnf upgrade to a new release: the
#      fonts are rebuilt, the removed subpackage stays removed
#   3. dnf upgrade while Microsoft's server is unreachable: dnf still succeeds
#   4. dnf remove 'ttf-ms-win11*' removes everything
# Everything downloaded or built is deleted at the end, also on failure.

set -euo pipefail

mode=${1:-local}
src=$(dirname "$(dirname "$(realpath "$0")")")
families=("Arial" "Calibri" "Cambria" "Consolas" "Segoe UI" "Times New Roman")
ms_host=software-static.download.prss.microsoft.com
top=/var/tmp/e2e-rpmbuild
repo=/var/tmp/e2e-repo

# /etc/hosts is a bind mount in containers, so it can only be rewritten in place.
block_ms() { echo "127.0.0.1 $ms_host" >> /etc/hosts; }
unblock_ms() { local t; t=$(grep -v "$ms_host" /etc/hosts) && printf '%s\n' "$t" > /etc/hosts || :; }

cleanup() {
    echo "== Cleaning up"
    unblock_ms
    dnf -q remove -y 'ttf-ms-win11*' >/dev/null 2>&1 || :
    rm -rf /var/lib/lpf/rpms/* /var/lib/lpf/log/* /var/lib/lpf/rpmbuild "$top" "$repo" /etc/yum.repos.d/e2e.repo
    find / -xdev \( -iname '*.iso' -o -iname '*.wim' -o -iname 'segoeui.ttf' \
        -o -iname 'calibri.ttf' -o -name 'license.rtf' -o -name 'ttf-ms-win11-*.rpm' \) -print 2>/dev/null | grep . &&
        { echo "Leftover files found" >&2; exit 1; }
    echo "No downloaded or extracted files left"
}
trap cleanup EXIT

# build_rpm SUFFIX: build ttf-ms-win11-auto from the checkout, with SUFFIX
# appended to the release of both specs (simulates a new release), and
# publish it in the local repository.
build_rpm() {
    local work=$top/src$1
    rm -rf "$work" && mkdir -p "$work" && cp -p "$src"/* "$work"/ 2>/dev/null || :
    sed -i -E "s/^(Release:\s*[^%]+)(%\{\?dist\})/\1$1\2/" "$work/ttf-ms-win11-auto.spec" "$work/ttf-ms-win11.spec.in"
    rpmbuild -bb --define "_sourcedir $work" --define "_topdir $top" "$work/ttf-ms-win11-auto.spec" &>/dev/null
    mkdir -p "$repo"
    cp "$top"/RPMS/noarch/ttf-ms-win11-auto-*"$1".fc*.noarch.rpm "$repo"/
    createrepo_c -q --update "$repo"
    dnf -q clean expire-cache
}

check_fonts() {
    local family missing=0
    for family in "${families[@]}"; do
        if fc-list : family | tr ',' '\n' | grep -qx "$family"; then
            echo "found: $family"
        else
            echo "MISSING: $family"; missing=1
        fi
    done
    [ "$missing" = 0 ]
}

installed() { rpm -qa --qf '%{NAME}-%{VERSION}-%{RELEASE}\n' 'ttf-ms-win11*' | sort; }

echo "== Installing tools"
dnf -q install -y fontconfig rpm-build lpf createrepo_c >/dev/null

echo "== 1. dnf install ttf-ms-win11-auto ($mode)"
if [ "$mode" = copr ]; then
    dnf -q install -y 'dnf-command(copr)' >/dev/null
    dnf -q copr enable -y mschabhuettl/ttf-ms-win11-auto
    dnf install -y ttf-ms-win11-auto 2>&1 | grep 'ttf-ms-win11-auto:\|^  - '
else
    printf '[e2e]\nname=e2e\nbaseurl=file://%s\nenabled=1\ngpgcheck=0\n' "$repo" > /etc/yum.repos.d/e2e.repo
    build_rpm ''
    dnf install -y ttf-ms-win11-auto 2>&1 | grep 'ttf-ms-win11-auto:\|^  - '
fi
# The first installation builds in the background after dnf has exited.
for i in $(seq 600); do
    rpm -q ttf-ms-win11 &>/dev/null && ! pgrep -f dnf-hook >/dev/null && break
    [ "$(cat /var/lib/lpf/packages/ttf-ms-win11/state)" = failed ] && break
    sleep 2
done
grep -a '^- \|license accepted' /var/lib/lpf/log/ttf-ms-win11.log | sed 's/^/  /'
installed
[ "$(installed | wc -l)" = 9 ]
check_fonts

echo "== 2. dnf remove ttf-ms-win11-thai, then dnf upgrade to a new release"
dnf -q remove -y ttf-ms-win11-thai >/dev/null
build_rpm .1
dnf upgrade -y 2>&1 | grep 'ttf-ms-win11-auto:\|^  - '
installed
[ "$(installed | wc -l)" = 8 ] && ! installed | grep -q thai
[ "$(installed | grep -c '\.1\.fc')" = 8 ]
check_fonts

echo "== 3. dnf upgrade while Microsoft's server is unreachable"
block_ms
rc=0
build_rpm .2
dnf upgrade -y > /tmp/dnf.out 2>&1 || rc=$?
grep 'ttf-ms-win11-auto:' /tmp/dnf.out || tail -20 /tmp/dnf.out
echo "dnf exit code: $rc"
[ "$rc" = 0 ]
installed
rpm -q ttf-ms-win11 | grep -q '\.1\.fc'
unblock_ms
check_fonts

echo "== 4. dnf remove 'ttf-ms-win11*'"
dnf -q remove -y 'ttf-ms-win11*' >/dev/null
installed | grep . && exit 1
echo "no ttf-ms-win11 packages left"
echo "== OK"
