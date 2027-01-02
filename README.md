# OneDrive Klient a pCloud Klient

![OneDrive Klient](docs/onedrive-klient.png)
![pCloud Klient](docs/pcloud-klient.png)

https://github.com/krovak1/onedrive-pcloud-klient

Dvě samostatné aplikace pro Linux (a Windows) se stejným moderním GUI a společným kódem. Každá má vlastní
program, ikonu (OneDrive modrá, pCloud oranžová), nastavení, historii, logy, balíčky a plugin pro Dolphin;
můžeš nainstalovat jen jednu nebo obě a běží nezávisle.

- **OneDrive Klient** – vlastní OAuth2 přihlášení (PKCE, v prohlížeči) a obousměrná synchronizace přes Microsoft Graph.
- **pCloud Klient** – přihlášení e-mailem a heslem nebo přes web pCloudu a obousměrná synchronizace přes API pCloudu.

Nepotřebují žádný externí engine.

Verze: viz soubor `VERSION`. Licence: MIT (`LICENSE`).

## Co umí

- přihlášení na stránce Microsoftu v prohlížeči (bez vlastní registrace aplikace)
- okamžité pozastavení, které přeruší i rozběhnuté přenosy a platí i po restartu
- obousměrná synchronizace: stahování, nahrávání, mazání, přesuny, velké soubory po částech
- konflikty: obě verze zůstanou (lokální se uloží jako „… (konflikt datum)“)
- paralelní přenosy a omezení rychlosti stahování a nahrávání
- rozpoznání přejmenování a přesunu v počítači (soubor se znovu nenahrává)
- okno pro řešení konfliktů: ponechat verzi, porovnat vedle sebe a sloučit textové verze
- ochrana proti hromadnému mazání (víc než 25 položek a 30 %) – synchronizace se zastaví a ptá se
- výběr složek (selektivní sync), okamžitá reakce na lokální změny, ikona v liště
- GUI: Přehled, Průběh přenosů, Historie (trvalá, export CSV), Logy, Nastavení, šest motivů stejných jako v AudioForge a NewsForge
- Linux/KDE: volitelně overlay ikony stavu (plugin) a menu „Sdílený odkaz“ v Dolphinu – aplikace funguje i bez pluginu

## pCloud Klient

Přihlášení: e-mail a heslo, nebo tlačítko **Přihlásit přes web pCloudu** (nutné, pokud pCloud po heslu žádá ověřovací kód).
Složka se synchronizuje do `~/pCloud` (Windows `pCloud-Klient`). Heslo jde pouze na servery pCloudu, ukládá se jen
přístupový token (`pcloud-token.json`, práva 600). Evropská a americká oblast se pozná sama.
Pokud jsi pCloud používal ve verzi 3.4 (jako druhý účet OneDrive Klienta), pCloud Klient při prvním spuštění
převezme přihlášení i stav a nic se nestahuje znovu.

## Struktura složky

```
VERSION                      číslo verze (z něj vycházejí všechny balíčky)
CHANGELOG.md                 seznam změn
src/                         zdrojové kódy aplikace (Python 3 + PyQt6)
  odbrand.py                   profil aplikace (OneDrive Klient / pCloud Klient): názvy, složky, plugin
  odcore.py                    jádro: OAuth2, Graph API, synchronizační engine (jen standardní knihovna)
  odpcloud.py                  pCloud: přihlášení a klient API
  odwidgets.py                 motiv, ikony kreslené kódem, vlastní widgety
  odpages.py                   stránky a dialogy GUI
  install-dolphin-plugin.sh    pomocný skript pro tlačítko „Instalovat plugin“ (běží s právy správce)
  odapp.py                     společný program (okno, ikona v liště, vlákno synchronizace, CLI)
  onedrive-native.py           spouštěč OneDrive Klienta
  pcloud-klient.py             spouštěč pCloud Klienta
  requirements*.txt            závislosti pro pip
tests/                       testy proti simulovanému Microsoft Graph a pCloud serveru + zkouška GUI
dolphin/                     plugin pro Dolphin (C++, KDE Frameworks 6) + menu – OneDrive
dolphin-pcloud/              totéž pro pCloud
explorer/                    doplněk pro Průzkumníka Windows (overlay ikony – C++ COM knihovna, hotové DLL v bin/, překlad build.sh)
assets/                      ikony (svg, png, ico) a skript make_icons.py, který je vygeneruje
packaging/
  brands/                      profily obou aplikací (názvy balíčků, spouštěče, pluginy)
  linux/                       šablony spouštěče a .desktop souboru
  deb/                         build-deb.sh, build-dolphin-deb.sh
  rpm/                         spec soubory, build-rpm.sh
  arch/                        PKGBUILD (Arch/Manjaro), build-arch.sh
  windows/                     PyInstaller spec, NSIS instalátor (installer.nsi), run-from-source.bat
build-linux.sh               sestaví DEB + RPM + SRPM pluginu obou aplikací do dist/
build-windows.bat            sestaví Windows aplikace a instalátory (obě, nebo jen `onedrive` / `pcloud`)
run-tests.sh                 spustí testy
run-from-source.sh           spustí aplikaci ze zdrojů bez instalace (`onedrive` nebo `pcloud`)
dist/                        hotové balíčky (DEB, RPM, SRPM a zdrojový balíček pluginu, zdrojový tarball celého projektu)
legacy/                      starší verze 1.x (nadstavba nad abraunegg/onedrive) – už se nepoužívá
.github/workflows/build.yml  automatické sestavení na GitHubu (Linux + Windows)
```

## Rychlý start (Linux)

Z hotových balíčků ve složce `dist/`:

```bash
sudo dnf install ./dist/onedrive-klient-*.noarch.rpm        # Fedora – OneDrive Klient
sudo dnf install ./dist/pcloud-klient-*.noarch.rpm          # Fedora – pCloud Klient
sudo apt install ./dist/onedrive-klient_*_all.deb           # Kubuntu / KDE neon / Debian – OneDrive Klient
sudo apt install ./dist/pcloud-klient_*_all.deb             # Kubuntu / KDE neon / Debian – pCloud Klient
onedrive-klient        # nebo pcloud-klient
```

Bez instalace ze zdrojů (potřebuje `python3-pyqt6`, QtSvg a `python3-pyqt6-webengine`):

```bash
bash run-from-source.sh
```

Při prvním spuštění klikni na **Přihlásit se**, v prohlížeči se přihlas k Microsoft účtu a hotovo.
Přihlášení se ukládá, znovu se přihlašuješ jen při změně hesla, odvolání přístupu nebo po 90 dnech nečinnosti.

## Sestavení balíčků

Skripty lze spouštět přes `bash` (nemusí mít nastavený příznak spustitelnosti).

| Cíl | Příkaz | Potřebuje |
|---|---|---|
| DEB + RPM + SRPM pluginu obou aplikací + zdrojový balíček | `bash build-linux.sh` | `dpkg-deb`, `rpmbuild` |
| jen DEB | `bash packaging/deb/build-deb.sh onedrive` (nebo `pcloud`) | `dpkg-deb` |
| jen RPM | `bash packaging/rpm/build-rpm.sh onedrive` (nebo `pcloud`) | `rpmbuild` |
| Arch / Manjaro | `bash packaging/arch/build-arch.sh onedrive` (nebo `pcloud`) | `makepkg` |
| Windows | `build-windows.bat` | Python 3.10+, volitelně NSIS |

### Plugin pro Dolphin (volitelný)

Aplikace funguje beze změny i bez něj (menu „Sdílený odkaz“ také). Plugin jen přidává overlay ikony stavu
u souborů. Nejjednodušší instalace: **Nastavení → Systém → Integrace s Dolphinem → Instalovat plugin**
(přeloží se ze zdrojů přibalených v balíčku, vyžaduje heslo správce a `pkexec`). Ručně, protože je to binární knihovna:

```bash
rpmbuild --rebuild dist/onedrive-klient-dolphin-*.src.rpm   # Fedora; hotové RPM pak v ~/rpmbuild/RPMS/ (pCloud: pcloud-klient-dolphin-*.src.rpm)
bash packaging/deb/build-dolphin-deb.sh onedrive            # Kubuntu / KDE neon (nebo pcloud)
bash packaging/arch/build-arch.sh onedrive --dolphin        # Arch / Manjaro (nebo pcloud)
```

Na Fedoře před tím: `sudo dnf install cmake extra-cmake-modules gcc-c++ kf6-rpm-macros qt6-qtbase-devel kf6-kio-devel rpm-build`.
Po instalaci restartuj Dolphin (`kquitapp6 dolphin; dolphin &`).

## Windows

### Integrace s Průzkumníkem

Instalátor (NSIS) nabízí dvě volitelné části, pro každou aplikaci zvlášť:

- **Menu pravého tlačítka** – podmenu „OneDrive Klient“ / „pCloud Klient“ u souborů a složek: *Zkopírovat odkaz ke sdílení*
  a *Otevřít na webu*. Zapisuje se jen do registru aktuálního uživatele, nepotřebuje práva správce.
  (Ve Windows 11 je v klasickém menu, tedy po kliknutí na „Zobrazit další možnosti“.)
- **Overlay ikony stavu** (zelená = synchronizováno, modrá = probíhá, červená = chyba) – malá COM knihovna
  (`onedriveoverlay.dll` / `pcloudoverlay.dll`), kterou instalátor zaregistruje pomocí `regsvr32` s výzvou UAC.
  Ikony se objeví po restartu Průzkumníka. Windows načítá jen prvních 15 overlay ikon systému, takže při
  více nainstalovaných klientech (OneDrive, Dropbox…) se nemusí zobrazit; názvy začínají mezerami kvůli vyšší prioritě.

Knihovny se překládají cross-překladačem na Linuxu: `bash explorer/build.sh` (vyžaduje `g++` a `mingw-w64`);
hotová DLL jsou v repozitáři v `explorer/bin/`. Logika ikon se zkouší testem `explorer/test_logic.cpp`.


Kód je pro Windows upravený (cesty v `%APPDATA%`, autostart přes registr, Koš přes `send2trash`,
sdílení instance přes lokální socket). **Windows verzi jsem ale nemohl sestavit ani vyzkoušet přímo na Windows**,
ověřeno je jen sestavení PyInstalleru na Linuxu a spuštění takto zabalené aplikace. První pokus na Windows může
vyžadovat drobné opravy.

Tři cesty:

1. **Ze zdrojů:** nainstaluj Python 3.10+ a spusť `packaging\windows\run-from-source.bat`.
2. **Vlastní .exe:** spusť `build-windows.bat` → `dist-win\onedrive-klient\onedrive-klient.exe` a `dist-win\pcloud-klient\pcloud-klient.exe`;
   vzniknou i přenosné zipy `dist\<program>-<verze>-windows-portable.zip` a, pokud je nainstalovaný
   [NSIS](https://nsis.sourceforge.io/Download), instalátory `dist\<program>-<verze>-setup.exe`
   (česky a anglicky, instalace bez práv správce, zástupci v nabídce Start, odinstalace).
3. **Automaticky na GitHubu:** nahraj složku do repozitáře a spusť workflow `build`
   (nebo vytvoř tag `v3.0.0`); artefakty budou ke stažení.

Výchozí složka pro soubory na Windows je `%USERPROFILE%\OneDrive-Klient`, aby se nepletla s oficiálním klientem.

## Kde jsou data

| | Linux | Windows |
|---|---|---|
| nastavení, tokeny, databáze, historie, logy | `~/.config/onedrive-native/` (OneDrive), `~/.config/pcloud-klient/` (pCloud) | `%APPDATA%\onedrive-native\`, `%APPDATA%\pcloud-klient\` |
| log | `onedrive-klient.log` / `pcloud-klient.log` (rotace 3 × 1 MB) | stejně |
| koš pro smazané soubory | koš desktopu (`gio trash`) | Koš (`send2trash`) |

Přihlašovací tokeny jsou v souboru `tokens.json` (na Linuxu s právy 600), ne v klíčence.

## Testy

```bash
bash run-tests.sh
```

28 testů jádra: PKCE přihlášení a obnova tokenu, první stažení, obousměrné změny, přesuny, konflikty, velké soubory
po částech, výběr složek, ochrana proti hromadnému mazání, historie a průběh přenosů. Bez internetu a bez účtu.

## Známá omezení

- Žádné Files On-Demand (soubory jsou vždy celé na disku).
- Přejmenování se rozpoznává podle velikosti a času změny; po úpravě souboru současně s přejmenováním (nebo při dvou
  shodných souborech) se použije smazání a nové nahrání.
- Porovnání a slučování konfliktů funguje u textových souborů v UTF-8 do 2 MB; ostatní lze jen otevřít a vybrat verzi.
- Ověřeno proti simulovanému serveru; proti skutečnému Microsoftu se mohou projevit rozdíly
  (zejména u firemních účtů a SharePointu).
- Aplikace používá veřejné ID aplikace open-source klienta abraunegg/onedrive. Pokud by ho Microsoft zablokoval,
  použij v Nastavení → Pokročilé vlastní Client ID (registrace zdarma v Microsoft Entra, typ
  „Mobilní a desktopové aplikace“, přesměrování `http://localhost`).
