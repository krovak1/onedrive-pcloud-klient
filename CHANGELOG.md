# Změny

## 3.2.0 (2026-11-09)

- **Sestavení:** instalátor pro Windows je nově v NSIS (`packaging/windows/installer.nsi`, česky a anglicky, bez práv správce,
  odinstalace s volbou smazání nastavení), `build-windows.bat` vyrábí i přenosný zip. `build-linux.sh` vyrábí navíc zdrojový
  tarball celého projektu. Ikona `.ico` je nově v BMP formátu (NSIS neumí PNG uvnitř ICO).

- **Oprava:** seznam „Poslední změny“ na Přehledu se po spuštění aplikace zobrazil stlačený (text nebyl vidět, dokud se
  nezvětšilo okno). Řádky mají nyní pevnou výšku, karta pevné minimum a rozvržení se po zobrazení znovu přepočítá.
- **Nové:** v Nastavení → Systém → Integrace s Dolphinem je tlačítko **Instalovat plugin**. Plugin se přeloží ze zdrojů
  přibalených v balíčku, doinstalují se potřebné vývojové balíčky (dnf, apt, pacman, zypper) a nainstaluje se s právy
  správce přes pkexec. Průběh je vidět v okně, po úspěchu lze Dolphin rovnou restartovat.

## 3.1.0 (2026-11-07)

- **Oprava:** ukazatel průběhu se u velkých souborů (nahrávání po částech) zastavil na ~98 %, i když byl soubor celý odeslán.
  Příčina: po poslední části se nikdy neposlalo hlášení o dokončení a předchozí hlášení se mohla potlačit omezením četnosti.
  Nyní každý přenos vždy skončí hlášením 100 %, řádek v Průběhu se zavře i podle události o dokončení souboru
  a hlášení se neduplikují. Přidán regresní test.
- **Plugin pro Dolphin je opravdu volitelný:** aplikace funguje stejně bez něj. Stav pro overlay ikony se zapisuje jen
  tehdy, když je plugin nainstalovaný. V Nastavení → Systém je vidět, jestli ho aplikace našla. Menu „Sdílený odkaz“
  v Dolphinu funguje i bez pluginu.

## 3.0.0 (2026-11-07)

- Nové GUI: Přehled, Průběh, Historie, Logy, Nastavení, tmavý a světlý motiv.
- Jádro: historie změn v databázi, hlášení průběhu přenosů, logování do souboru.
- Příprava pro Windows, balíčky pro DEB, RPM a Arch.

## 2.x

- Samostatný klient s vlastním OAuth2 (PKCE) a vlastní synchronizací; přihlášení ve vestavěném okně.
