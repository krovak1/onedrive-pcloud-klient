# Změny

## 3.3.0 (2026-11-20)

- **Paralelní přenosy:** soubory se stahují a nahrávají souběžně (výchozí 4, nastavitelné 1–8 v Nastavení → Synchronizace).
  Síťová část běží ve vláknech, všechny změny stavu a databáze zůstávají v jednom vlákně, takže je to bezpečné.
- **Omezení rychlosti:** zvlášť pro stahování a nahrávání (kB/s, 0 = bez omezení), sdílené mezi všemi souběžnými přenosy
  a platí hned i uprostřed synchronizace.
- **Rozpoznání lokálního přejmenování a přesunu:** soubor nebo složka, která se v počítači přejmenuje nebo přesune,
  se na OneDrive přejmenuje/přesune jediným požadavkem a už se znovu nenahrává. Rozpoznává se podle velikosti a času změny;
  u nejednoznačných případů (třeba dva stejné soubory) se použije dřívější postup smazání a nahrání.
- **Okno pro řešení konfliktů:** nová stránka Konflikty (štítek s počtem v postranním panelu a upozornění v Přehledu).
  Ke každému konfliktu lze ponechat svou verzi, verzi z OneDrive nebo obě, **porovnat** textové verze vedle sebe
  se zvýrazněnými rozdíly a **sloučit** je (u každého rozdílu vybrat serverovou, místní nebo obě části).
  Smazaná verze jde do koše. Řešení se zapisuje do historie.
- **Oprava:** soubor smazaný v počítači dřív, než přišlo jeho vlastní nahrání v odpovědi serveru, se už nestahuje zpět.
- **Oprava:** když se lokální soubor během stahování změní, nepřepíše se, ale uloží se jako konfliktní kopie.
- Testy: 28 (nově paralelní přenosy, omezení rychlosti, přejmenování a přesuny, řešení konfliktů, souběh při stahování).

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
