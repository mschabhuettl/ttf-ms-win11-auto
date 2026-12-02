#!/usr/bin/bash
# dnf5 actions hook (libdnf5-plugin-actions), run as root after a transaction
# that installed or upgraded ttf-ms-win11-auto: builds ttf-ms-win11 with lpf as
# the unprivileged user pkg-build and installs it, without any prompt.
#
#   dnf-hook                     do it now (from the actions plugin)
#   dnf-hook --background PID    from %posttrans: do it in a detached process
#                                once process PID (dnf or rpm) has exited
#
# dnf loads the actions plugin and its files when it starts, so the hook does
# not fire in the transaction that first installs this package; the
# background run covers that case and does nothing if the hook already did.
#
# Installing ttf-ms-win11-auto counts as accepting Microsoft's license terms,
# so lpf's interactive approval is skipped. The hook never fails the dnf
# transaction: on errors it explains the problem and points to "lpf update".
#
# The actions plugin parses stdout, so all output goes to stderr.

exec 1>&2

pkg=ttf-ms-win11
lpf_pkgbuild=/usr/share/lpf/scripts/lpf-pkgbuild
spec=/usr/share/lpf/packages/$pkg/$pkg.spec
eula=/usr/share/lpf/packages/$pkg/eula/eula.txt
log=/var/lib/lpf/log/$pkg.log
resultdir=/var/lib/lpf/rpms/$pkg
accepted=/var/lib/ttf-ms-win11-auto/accepted-license.sha256
journal=/var/lib/ttf-ms-win11-auto/hook.log  # root's own record, never lpf's log

say() { echo "ttf-ms-win11-auto: $*"; }

give_up() {
    say "$*"
    say "The fonts were not installed or updated. Retry with \"lpf update\"" \
        "(your user must be in the pkg-build group), see \"lpf log $pkg\"."
    exit 0
}

# Run lpf's state-changing helper as pkg-build with a clean environment.
as_lpf() {
    timeout 2h runuser -u pkg-build -- env -i HOME=/var/lib/lpf PATH=/usr/bin:/usr/sbin \
        LANG=C.UTF-8 "$lpf_pkgbuild" "$@"
}

if [ "${1-}" = --background ]; then
    parent=$2
    cmd=("$(realpath "$0")" --after "$parent")
    if [ -d /run/systemd/system ]; then
        systemd-run --quiet --no-block --collect --description="Build ttf-ms-win11 fonts" "${cmd[@]}"
    else
        setsid nohup "${cmd[@]}" </dev/null &>>/var/lib/ttf-ms-win11-auto/hook.log &
    fi
    # Say so on a first installation, or when this dnf process does not run
    # the actions plugin (upgrades are otherwise done in the foreground).
    if ! rpm -q "$pkg" &>/dev/null || ! grep -q 'libdnf5/plugins/actions\.so' "/proc/$parent/maps" 2>/dev/null; then
        say "The fonts are built and installed in the background once this transaction" \
            "has finished (about a minute; see \"lpf state\" and \"lpf log $pkg\")."
    fi
    exit 0
fi
if [ "${1-}" = --after ]; then
    while kill -0 "$2" 2>/dev/null; do sleep 1; done
fi

[ -f "$spec" ] || exit 0
target=$(rpm --specfile "$spec" -q --qf '%{VERSION}-%{RELEASE}\n' 2>/dev/null | head -1)
current=$(rpm -q --qf '%{VERSION}-%{RELEASE}' "$pkg" 2>/dev/null) || current=
[ "$current" = "$target" ] && exit 0

# First installation: the main package and all subpackages. Update: exactly
# the packages installed now, so removed subpackages stay removed.
if [ -n "$current" ]; then
    mapfile -t wanted < <(rpm -qa --qf '%{NAME}\n' "$pkg" "$pkg-*" | grep -vx ttf-ms-win11-auto | sort)
else
    wanted=()
fi

say "Building $pkg $target from Microsoft's Windows 11 image (about 450 MiB download)."
say "Installing ttf-ms-win11-auto means you accept Microsoft's license terms ($eula)."
as_lpf set-state "$pkg" build-wait >/dev/null 2>&1
as_lpf build "$pkg"
mkdir -p "${journal%/*}"
echo "$(date -u +%FT%TZ) license accepted by installing ttf-ms-win11-auto ($target)" >> "$journal"
grep -a '^- ' "$log" | tail -6 | sed 's/^/  /'
if [ "$(cat "/var/lib/lpf/packages/$pkg/state" 2>/dev/null)" != install-wait ]; then
    as_lpf set-state "$pkg" failed >/dev/null 2>&1
    give_up "Building $pkg failed (no network, Microsoft's server unreachable or a checksum mismatch?)."
fi

rpms=()
if [ ${#wanted[@]} = 0 ]; then
    rpms=("$resultdir"/*-"$target".noarch.rpm)
else
    for name in "${wanted[@]}"; do
        [ -f "$resultdir/$name-$target.noarch.rpm" ] && rpms+=("$resultdir/$name-$target.noarch.rpm")
    done
fi
# dnf holds its lock until the hook returns, so install with rpm directly.
# The packages are built locally and therefore unsigned.
rpm -U --replacepkgs --nosignature "${rpms[@]}" || give_up "Installing the built packages failed."
as_lpf clear-results "$pkg" >/dev/null 2>&1
as_lpf set-state "$pkg" OK >/dev/null 2>&1
say "Installed: $(printf '%s ' "${rpms[@]##*/}")"

# Record the accepted license texts and note when they changed.
mkdir -p "${accepted%/*}"
new=$(sha256sum "$eula" /usr/share/licenses/$pkg/license.rtf 2>/dev/null)
if [ -f "$accepted" ] && [ "$new" != "$(cat "$accepted")" ]; then
    msg="license text changed since the last acceptance; accepted again by installing ttf-ms-win11-auto $target"
    say "$msg"
    echo "$(date -u +%FT%TZ) $msg" >> "$journal"
fi
echo "$new" > "$accepted"
exit 0
