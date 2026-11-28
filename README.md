# OneDrive Klient

https://github.com/krovak1/onedrive-klient

Samostatný klient OneDrive pro Linux (a Windows) s moderním GUI. Vlastní OAuth2 přihlášení
(PKCE, přímo v okně aplikace) a vlastní obousměrná synchronizace přes Microsoft Graph.
Nepotřebuje žádný externí engine.

Verze: viz soubor `VERSION`. Licence: MIT (`LICENSE`).

## Co umí

- přihlášení jménem a heslem na stránce Microsoftu přímo v okně aplikace (bez registrace aplikace)
- obousměrná synchronizace: stahování, nahrávání, mazání, přesuny, velké soubory po částech
- konflikty: obě verze zůstanou (lokální se uloží jako „… (konflikt datum)“)
- paralelní přenosy a omezení rychlosti stahování a nahrávání
- rozpoznání přejmenování a přesunu v počítači (soubor se znovu nenahrává)
- okno pro řešení konfliktů: ponechat verzi, porovnat vedle sebe a sloučit textové verze
- ochrana proti hromadnému mazání (víc než 25 položek a 30 %) – synchronizace se zastaví a ptá se
- výběr složek (selektivní sync), okamžitá reakce na lokální změny, ikona v liště
- GUI: Přehled, Průběh přenosů, Historie (trvalá, export CSV), Logy, Nastavení, tmavý i světlý motiv
- Linux/KDE: volitelně overlay ikony stavu (plugin) a menu „Sdílený odkaz“ v Dolphinu – aplikace funguje i bez pluginu

## pCloud

Vedle OneDrivu umí aplikace synchronizovat i **pCloud**. V Nastavení → Služby a účty zvol *Přidat pCloud*, otevři
nový účet a přihlas se jen e-mailem a heslem. Složka se synchronizuje do `~/pCloud` (Windows `pCloud-Klient`).
Každý účet běží jako samostatná instance (`onedrive-klient --account pcloud`) s vlastní ikonou v liště, nastavením,
historií a logy. Heslo jde pouze na servery pCloudu, ukládá se jen přístupový token. Evropská a americká oblast se
pozná sama. Účty s dvoufázovým ověřením se nepodporují. Funkce byla ověřena proti simulovanému API, ne proti živému účtu.

## Struktura složky

```
VERSION                      číslo verze (z něj vycházejí všechny balíčky)
CHANGELOG.md                 seznam změn
src/                         zdrojové kódy aplikace (Python 3 + PyQt6)
  odcore.py                    jádro: OAuth2, Graph API, synchronizační engine (jen standardní knihovna)
  odwidgets.py                 motiv, ikony kreslené kódem, vlastní widgety
  odpages.py                   stránky a dialogy GUI
  install-dolphin-plugin.sh    pomocný skript pro tlačítko „Instalovat plugin“ (běží s právy správce)
  onedrive-native.py           hlavní program (okno, ikona v liště, vlákno synchronizace, CLI)
  requirements*.txt            závislosti pro pip
tests/                       testy jádra proti simulovanému Microsoft Graph / OAuth serveru
dolphin/                     plugin pro Dolphin (C++, KDE Frameworks 6) + menu
assets/                      ikony (svg, png, ico) a skript make_icons.py, který je vygeneruje
packaging/
  linux/                       spouštěč, .desktop soubory
  deb/                         build-deb.sh, build-dolphin-deb.sh
  rpm/                         spec soubory, build-rpm.sh
  arch/                        PKGBUILD (Arch/Manjaro), build-arch.sh
  windows/                     PyInstaller spec, NSIS instalátor (installer.nsi), run-from-source.bat
build-linux.sh               sestaví DEB + RPM + SRPM pluginu do dist/
build-windows.bat            sestaví Windows aplikaci a instalátor
run-tests.sh                 spustí testy
run-from-source.sh           spustí aplikaci ze zdrojů bez instalace
dist/                        hotové balíčky (DEB, RPM, SRPM a zdrojový balíček pluginu, zdrojový tarball celého projektu)
legacy/                      starší verze 1.x (nadstavba nad abraunegg/onedrive) – už se nepoužívá
.github/workflows/build.yml  automatické sestavení na GitHubu (Linux + Windows)
```

## Rychlý start (Linux)

Z hotových balíčků ve složce `dist/`:

```bash
sudo dnf install ./dist/onedrive-klient-*.noarch.rpm        # Fedora
sudo apt install ./dist/onedrive-klient_*_all.deb           # Kubuntu / KDE neon / Debian
onedrive-klient
```

Bez instalace ze zdrojů (potřebuje `python3-pyqt6` a `python3-pyqt6-webengine`):

```bash
bash run-from-source.sh
```

Při prvním spuštění klikni na **Přihlásit se**, v okně napiš jméno a heslo k Microsoft účtu a hotovo.
Přihlášení se ukládá, znovu se přihlašuješ jen při změně hesla, odvolání přístupu nebo po 90 dnech nečinnosti.

## Sestavení balíčků

Skripty lze spouštět přes `bash` (nemusí mít nastavený příznak spustitelnosti).

| Cíl | Příkaz | Potřebuje |
|---|---|---|
| DEB + RPM + SRPM pluginu + zdrojový balíček | `bash build-linux.sh` | `dpkg-deb`, `rpmbuild` |
| jen DEB | `bash packaging/deb/build-deb.sh` | `dpkg-deb` |
| jen RPM | `bash packaging/rpm/build-rpm.sh` | `rpmbuild` |
| Arch / Manjaro | `bash packaging/arch/build-arch.sh` | `makepkg` |
| Windows | `build-windows.bat` | Python 3.10+, volitelně NSIS |

### Plugin pro Dolphin (volitelný)

Aplikace funguje beze změny i bez něj (menu „Sdílený odkaz“ také). Plugin jen přidává overlay ikony stavu
u souborů. Nejjednodušší instalace: **Nastavení → Systém → Integrace s Dolphinem → Instalovat plugin**
(přeloží se ze zdrojů přibalených v balíčku, vyžaduje heslo správce a `pkexec`). Ručně, protože je to binární knihovna:

```bash
rpmbuild --rebuild dist/onedrive-klient-dolphin-*.src.rpm   # Fedora; hotové RPM pak v ~/rpmbuild/RPMS/
bash packaging/deb/build-dolphin-deb.sh                     # Kubuntu / KDE neon
bash packaging/arch/build-arch.sh --dolphin                 # Arch / Manjaro
```

Na Fedoře před tím: `sudo dnf install cmake extra-cmake-modules gcc-c++ kf6-rpm-macros qt6-qtbase-devel kf6-kio-devel rpm-build`.
Po instalaci restartuj Dolphin (`kquitapp6 dolphin; dolphin &`).

## Windows

Kód je pro Windows upravený (cesty v `%APPDATA%`, autostart přes registr, Koš přes `send2trash`,
sdílení instance přes lokální socket). **Windows verzi jsem ale nemohl sestavit ani vyzkoušet přímo na Windows**,
ověřeno je jen sestavení PyInstalleru na Linuxu a spuštění takto zabalené aplikace. První pokus na Windows může
vyžadovat drobné opravy.

Tři cesty:

1. **Ze zdrojů:** nainstaluj Python 3.10+ a spusť `packaging\windows\run-from-source.bat`.
2. **Vlastní .exe:** spusť `build-windows.bat` → `dist-win\onedrive-klient\onedrive-klient.exe`;
   vznikne i přenosný zip `dist\onedrive-klient-<verze>-windows-portable.zip` a, pokud je nainstalovaný
   [NSIS](https://nsis.sourceforge.io/Download), instalátor `dist\onedrive-klient-<verze>-setup.exe`
   (česky a anglicky, instalace bez práv správce, zástupci v nabídce Start, odinstalace).
3. **Automaticky na GitHubu:** nahraj složku do repozitáře a spusť workflow `build`
   (nebo vytvoř tag `v3.0.0`); artefakty budou ke stažení.

Výchozí složka pro soubory na Windows je `%USERPROFILE%\OneDrive-Klient`, aby se nepletla s oficiálním klientem.

## Kde jsou data

| | Linux | Windows |
|---|---|---|
| nastavení, tokeny, databáze, historie, logy | `~/.config/onedrive-native/` | `%APPDATA%\onedrive-native\` |
| log | `onedrive-klient.log` (rotace 3 × 1 MB) | stejně |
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
