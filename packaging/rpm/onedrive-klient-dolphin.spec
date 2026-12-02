Name:           onedrive-klient-dolphin
Version:        @VERSION@
Release:        1%{?dist}
Summary:        Overlay ikony stavu OneDrive v Dolphinu
License:        MIT
URL:            https://github.com/krovak1/onedrive-klient
Source0:        %{name}-%{version}.tar.gz

BuildRequires:  cmake
BuildRequires:  gcc-c++
BuildRequires:  extra-cmake-modules
BuildRequires:  kf6-rpm-macros
BuildRequires:  qt6-qtbase-devel
BuildRequires:  kf6-kio-devel
Requires:       onedrive-klient
Requires:       dolphin

%description
Plugin KOverlayIconPlugin zobrazující stav synchronizace OneDrive
(synchronizováno / probíhá / chyba) přímo v ikonách souborů v Dolphinu.

%prep
%autosetup

%build
%cmake_kf6
%cmake_build

%install
%cmake_install

%files
%{_qt6_plugindir}/kf6/overlayicon/onedriveoverlay.so

%changelog
* Sat Nov 07 2026 Marek Chromý <noreply@example.com> - @VERSION@-1
- Plugin pro Dolphin
