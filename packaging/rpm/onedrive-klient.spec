Name:           onedrive-klient
Version:        @VERSION@
Release:        1%{?dist}
Summary:        Samostatný OneDrive klient s moderním GUI
License:        MIT
URL:            https://github.com/krovak1/onedrive-klient
BuildArch:      noarch
Source0:        odcore.py
Source1:        onedrive-native.py
Source2:        onedrive-klient
Source3:        onedrive-klient.desktop
Source4:        onedrive-klient.svg
Source5:        onedrive-servicemenu.desktop
Source6:        odwidgets.py
Source7:        odpages.py
Source8:        onedrive-klient.png
Source9:        install-dolphin-plugin.sh
Source10:       CMakeLists.txt
Source11:       onedriveoverlay.cpp
Source12:       onedriveoverlay.json
Source13:       odpcloud.py
Requires:       python3
Requires:       python3-pyqt6
Requires:       python3-pyqt6-webengine
Recommends:     wl-clipboard
Recommends:     xdg-utils
Recommends:     libnotify
Recommends:     glib2
Suggests:       onedrive-klient-dolphin
Obsoletes:      onedrive-klient < @VERSION@

%global debug_package %{nil}
%global __os_install_post %{nil}

%description
Vlastní OAuth2 přihlášení přímo v okně aplikace, obousměrná synchronizace přes
Microsoft Graph, přehled, průběh přenosů, historie a logy.

%prep

%build

%install
install -Dm755 %{SOURCE2} %{buildroot}%{_bindir}/onedrive-klient
install -Dm644 %{SOURCE0} %{buildroot}%{_datadir}/onedrive-klient/odcore.py
install -Dm644 %{SOURCE1} %{buildroot}%{_datadir}/onedrive-klient/onedrive-native.py
install -Dm644 %{SOURCE6} %{buildroot}%{_datadir}/onedrive-klient/odwidgets.py
install -Dm644 %{SOURCE7} %{buildroot}%{_datadir}/onedrive-klient/odpages.py
install -Dm644 %{SOURCE13} %{buildroot}%{_datadir}/onedrive-klient/odpcloud.py
install -Dm644 %{SOURCE3} %{buildroot}%{_datadir}/applications/onedrive-klient.desktop
install -Dm644 %{SOURCE4} %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/onedrive-klient.svg
install -Dm644 %{SOURCE8} %{buildroot}%{_datadir}/icons/hicolor/512x512/apps/onedrive-klient.png
install -Dm755 %{SOURCE5} %{buildroot}%{_datadir}/kio/servicemenus/onedrive-klient.desktop
install -Dm755 %{SOURCE9} %{buildroot}%{_datadir}/onedrive-klient/install-dolphin-plugin.sh
install -Dm644 %{SOURCE10} %{buildroot}%{_datadir}/onedrive-klient/dolphin/CMakeLists.txt
install -Dm644 %{SOURCE11} %{buildroot}%{_datadir}/onedrive-klient/dolphin/onedriveoverlay.cpp
install -Dm644 %{SOURCE12} %{buildroot}%{_datadir}/onedrive-klient/dolphin/onedriveoverlay.json

%files
%{_bindir}/onedrive-klient
%{_datadir}/onedrive-klient
%{_datadir}/applications/onedrive-klient.desktop
%{_datadir}/icons/hicolor/scalable/apps/onedrive-klient.svg
%{_datadir}/icons/hicolor/512x512/apps/onedrive-klient.png
%{_datadir}/kio/servicemenus/onedrive-klient.desktop

%changelog
* Sat Nov 28 2026 Marek Chromý <noreply@example.com> - @VERSION@-1
- pCloud má oranžový vzhled a ikonu
* Sat Nov 28 2026 Marek Chromý <noreply@example.com> - @VERSION@-1
- pCloud: výpis složek po jedné při chybě 1101
* Sat Nov 28 2026 Marek Chromý <noreply@example.com> - @VERSION@-1
- pCloud: přesnější chybové hlášky
* Sat Nov 28 2026 Marek Chromý <noreply@example.com> - @VERSION@-1
- pCloud: přihlášení přes web bez registrace aplikace
* Sat Nov 28 2026 Marek Chromý <noreply@example.com> - @VERSION@-1
- pCloud: přihlášení přes web
* Sat Nov 28 2026 Marek Chromý <noreply@example.com> - @VERSION@-1
- pCloud: dvoufázové ověření
* Sat Nov 28 2026 Marek Chromý <noreply@example.com> - @VERSION@-1
- Podpora pCloudu, více účtů
* Sat Nov 07 2026 Marek Chromý <noreply@example.com> - @VERSION@-1
- Paralelní přenosy a omezení rychlosti, rozpoznání přejmenování, okno pro řešení konfliktů (porovnání a slučování)
