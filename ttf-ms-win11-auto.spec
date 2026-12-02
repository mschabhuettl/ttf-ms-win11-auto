%global target_pkg ttf-ms-win11

Name:           ttf-ms-win11-auto
Version:        10.0.26300.9457
Release:        1%{?dist}
Summary:        Builds and installs the Microsoft Windows 11 fonts locally

License:        MIT
URL:            https://github.com/mschabhuettl/ttf-ms-win11-auto
BuildArch:      noarch
Source0:        %{target_pkg}.spec.in
Source1:        eula.txt
Source2:        extract-fonts.sh
Source3:        udf-extent.py
Source4:        fonts.sha256
Source5:        README.md
Source6:        LICENSE
Source7:        dnf-hook.sh
Source8:        %{name}.actions

BuildRequires:  lpf
Requires:       lpf
# Runs dnf-hook.sh after this package is installed or upgraded.
Requires:       libdnf5-plugin-actions
Requires:       util-linux
# The BuildRequires of %%{target_pkg}.spec.in: the hook runs inside the dnf
# transaction, where lpf cannot install build dependencies itself.
Requires:       7zip
Requires:       curl
Requires:       fuse3
Requires:       nbdfuse
Requires:       nbdkit
Requires:       nbdkit-basic-filters
Requires:       nbdkit-curl-plugin
Requires:       python3
Requires:       wimlib-utils

%description
Installing this package means accepting Microsoft's license terms for the
Windows 11 fonts (see eula.txt): the fonts may only be used as permitted by
a valid Windows license and must not be redistributed.

The package carries only the recipe for the %{target_pkg} packages. Right after
it is installed or upgraded with dnf, a dnf hook downloads the fonts from
Microsoft, builds %{target_pkg} with the lpf local package factory as an
unprivileged user and installs it, without further commands. If that fails,
or the package was installed without dnf, "lpf update" does the same.

The font checksums are verified against Microsoft's signed catalog files before
each release of this recipe.


%prep
%setup -c -T
cp -p %{SOURCE5} %{SOURCE6} .


%build


%install
# lpf-setup-pkg [-e eula] <topdir> <specfile> [sources...]
/usr/share/lpf/scripts/lpf-setup-pkg -e %{SOURCE1} %{buildroot} %{SOURCE0} \
    %{SOURCE2} %{SOURCE3} %{SOURCE4}
install -Dpm 755 %{SOURCE7} %{buildroot}%{_libexecdir}/%{name}/dnf-hook
install -Dpm 644 %{SOURCE8} %{buildroot}%{_sysconfdir}/dnf/libdnf5-plugins/actions.d/%{name}.actions
install -dm 755 %{buildroot}%{_sharedstatedir}/%{name}


%check
%lpf_check %{SOURCE0}


%post
%lpf_post

%posttrans
%{_libexecdir}/%{name}/dnf-hook --background $PPID || :

%postun
%lpf_postun

%lpf_triggerpostun


%files
%doc README.md
%license LICENSE
%config(noreplace) %{_sysconfdir}/dnf/libdnf5-plugins/actions.d/%{name}.actions
%{_libexecdir}/%{name}/
%dir %{_sharedstatedir}/%{name}
%ghost %attr(0644,root,root) %{_sharedstatedir}/%{name}/accepted-license.sha256
%ghost %attr(0644,root,root) %{_sharedstatedir}/%{name}/hook.log
%{_datadir}/applications/lpf-%{target_pkg}.desktop
%{_datadir}/lpf/packages/%{target_pkg}
%dir %attr(755,pkg-build,pkg-build) /var/lib/lpf/packages/%{target_pkg}
%attr(644,pkg-build,pkg-build) /var/lib/lpf/packages/%{target_pkg}/state


%changelog
* Wed Dec 02 2026 Matthias Schabhüttl <63157170+mschabhuettl@users.noreply.github.com> - 10.0.26300.9457-1
- Initial package for Windows 11 image 10.0.26300.9457

