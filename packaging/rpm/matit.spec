%global debug_package %{nil}
%global __os_install_post %{nil}

Name:           matit
Version:        0.2.0
Release:        1.fc45
Summary:        Maths-first GPU photo editor and album
License:        MIT
URL:            https://github.com/chrngc/MatIt
Source0:        matit-0.2.0.tar.gz
Source1:        matit-vendor-0.2.0.tar.xz
BuildArch:      x86_64
ExclusiveArch:  x86_64
AutoReqProv:    no

Requires: python3
Requires: python3-gobject
Requires: gtk4
Requires: python3-numpy
Requires: python3-pillow
Requires: mesa-libEGL
Requires: mesa-libGL
Requires: libglvnd-egl
Requires: hicolor-icon-theme
Requires: glibc, libstdc++, libgcc, zlib

%description
MatIt is a lightweight native GTK4 photo editor and album for people who
want to understand and tune the mathematics behind their edits. It develops
Sony RAW (ARW), Apple ProRAW DNG and other DNG files through LibRaw, renders
every adjustment through one OpenGL 3.3 pipeline for preview and export, and
offers selectable algorithms with explanations, formulas and parameters for
every feature. Includes batch import, copy/paste of edits and full-resolution
export to JPEG, PNG, WebP and TIFF.

%prep
%setup -q -n matit-0.2.0
tar -xJf %{SOURCE1}

%build
# Python application: nothing to compile.

%install
install -d %{buildroot}/usr/lib/matit %{buildroot}%{_bindir}
install -d %{buildroot}%{_datadir}/applications %{buildroot}%{_datadir}/metainfo
cp -a main.py matit %{buildroot}/usr/lib/matit/
cp -a vendor %{buildroot}/usr/lib/matit/vendor
find %{buildroot}/usr/lib/matit -type d -name '__pycache__' -prune -exec rm -rf {} +
find %{buildroot}/usr/lib/matit -type f -name '*.pyc' -delete

cat > %{buildroot}%{_bindir}/matit <<'WRAP'
#!/bin/sh
export PYTHONPATH="/usr/lib/matit:/usr/lib/matit/vendor${PYTHONPATH:+:$PYTHONPATH}"
exec /usr/bin/python3 /usr/lib/matit/main.py "$@"
WRAP
chmod 755 %{buildroot}%{_bindir}/matit

install -Dm644 packaging/com.matit.MatIt.desktop %{buildroot}%{_datadir}/applications/com.matit.MatIt.desktop
install -Dm644 packaging/com.matit.MatIt.metainfo.xml %{buildroot}%{_datadir}/metainfo/com.matit.MatIt.metainfo.xml
for s in 64 128 256 512; do
  install -Dm644 packaging/icons/com.matit.MatIt-$s.png %{buildroot}%{_datadir}/icons/hicolor/${s}x${s}/apps/com.matit.MatIt.png
done

%files
%doc README.md
%license LICENSE
%{_bindir}/matit
/usr/lib/matit
%{_datadir}/applications/com.matit.MatIt.desktop
%{_datadir}/metainfo/com.matit.MatIt.metainfo.xml
%{_datadir}/icons/hicolor/64x64/apps/com.matit.MatIt.png
%{_datadir}/icons/hicolor/128x128/apps/com.matit.MatIt.png
%{_datadir}/icons/hicolor/256x256/apps/com.matit.MatIt.png
%{_datadir}/icons/hicolor/512x512/apps/com.matit.MatIt.png

%changelog
* Sun Dec 27 2026 chrngc <chrngc03@gmail.com> - 0.2.0-1.fc45
- Initial packaged release: GTK4 library/develop app, GPU OpenGL pipeline, LibRaw RAW/ProRAW/DNG, batch workflow, export.
