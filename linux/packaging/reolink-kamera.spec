Name:           reolink-kamera
Version:        @VERSION@
Release:        1
Summary:        Reolink-Kameras und Türklingel ohne Reolink-App
License:        Apache-2.0
URL:            https://github.com/b05at/Reolink-NsPanel-App
Source0:        reolink-kamera-root.tar.gz
BuildArch:      noarch
# Alle Laufzeit-Bibliotheken aus der Distribution (dnf/zypper aktualisieren sie)
Requires:       python3 >= 3.9
Requires:       (python3-gobject or python3-gobject-Gdk)
Requires:       (gtk3 or libgtk-3-0)
Requires:       (gstreamer1 or gstreamer)
Requires:       (gstreamer1-plugins-base or gstreamer-plugins-base)
Requires:       (gstreamer1-plugins-good or gstreamer-plugins-good)
Requires:       (gstreamer1-plugins-good-gtk or gstreamer-plugins-good-gtk)
Requires:       python3-cryptography
Requires:       (librsvg2 or gdk-pixbuf-loader-rsvg)
Recommends:     (gstreamer1-plugin-libav or gstreamer1-plugin-openh264 or gstreamer-plugins-libav)
Recommends:     (gstreamer1-plugins-bad-free or gstreamer-plugins-bad)
Recommends:     polkit
%global debug_package %{nil}
%global __brp_mangle_shebangs %{nil}

%description
Livebild (RTSP über GStreamer), Übersicht mehrerer Kameras, Aufnahmen mit
Vorschaubildern, Türklingel-Anruf mit Gegensprechen, Sirene, Scheinwerfer,
Schwenken/Neigen und Webhooks. Für H.265-Kameras unter Fedora den
Codec aus RPM Fusion (gstreamer1-libav) installieren.

%prep
%setup -q -c -n reolink-kamera-root

%build

%install
cp -a . %{buildroot}/

%post
update-desktop-database -q /usr/share/applications >/dev/null 2>&1 || :
gtk-update-icon-cache -q -t /usr/share/icons/hicolor >/dev/null 2>&1 || :

%postun
update-desktop-database -q /usr/share/applications >/dev/null 2>&1 || :
gtk-update-icon-cache -q -t /usr/share/icons/hicolor >/dev/null 2>&1 || :

%files
/usr/bin/reolink-kamera
/usr/share/reolink-kamera
/usr/share/applications/at.reolinkpanel.Kamera.desktop
/usr/share/icons/hicolor/scalable/apps/at.reolinkpanel.Kamera.svg
%doc /usr/share/doc/reolink-kamera
