# Změny

## 5.0.0 (2027-01-02)

**Pozastavení**
- Pozastavení opravdu zastaví synchronizaci, a to hned, i uprostřed stahování nebo nahrávání velkého souboru. Dřív se pauza projevila až po dokončení celého průchodu.
- Pauza platí i po restartu aplikace a nejde obejít ruční synchronizací. Po pokračování se nedokončené soubory přenesou znovu.

**Ochrana souborů**
- Soubory na serveru s dočasným názvem (`*.tmp`, `Thumbs.db`, `desktop.ini`…) nebo s nepovolenými znaky se po stažení mazaly ze serveru. Teď zůstávají.
- Odpojený disk nebo prázdná složka už nevypadá jako smazání všech souborů. Dřív ochrana fungovala až od 26 položek.
- Nečitelná složka, chyba stahování po konfliktu nebo přerušený průchod nevedou ke smazání na serveru.
- Změna složky nebo výběru složek se použije až po zastavení běžícího průchodu.
- Přihlášení k jinému účtu začne s čistým seznamem souborů.
- Shoda souborů se u OneDrive ověřuje podle obsahu (quickXorHash), ne jen podle velikosti.

**Další opravy**
- Změna omezení rychlosti během synchronizace způsobila chybu (nekonečné volání).
- Stejná změna na obou stranách nebo výpadek sítě uprostřed nahrávání nevytváří falešné konflikty.
- Odmítnutí jednoho souboru serverem nezastaví celou synchronizaci jako „bez připojení“.
- Soubory s časem změny v budoucnosti se nahrají.
- pCloud: „Otevřít na webu“ vytvářelo veřejný odkaz, teď otevře správce souborů. Tlačítko webu vede na pCloud, ne na OneDrive.
- Po vypršení přihlášení se okno přepne na přihlašovací stránku. Čekání na prohlížeč jde zrušit.
- Stejná chyba se nezapisuje do historie každou minutu, okno se u velkých složek nezasekává a neošetřená chyba aplikaci neukončí.
- Windows: nastavení se ukládá v UTF-8 a nepovolené názvy zůstanou jen na serveru.

**Vzhled**
- Nový vzhled podle AudioForge a NewsForge: barevné dlaždice, přechody, velké tlačítko pozastavit / pokračovat a šest motivů (Tmavý, Světlý, Mušle, Retro, Jantar, Neon).
- Nové ikony: OneDrive Klient modrá, pCloud Klient oranžová.

## 4.1.6 (2026-12-03)

- OneDrive: scope `Sites.ReadWrite.All` odebrán (vyžaduje souhlas správce a aplikace ho nepoužívá); odpovídá oprávněním vlastní registrace v Microsoft Entra.

## 4.1.5 (2026-12-03)

- OneDrive: vlastní registrace aplikace OneDrive Klient v Microsoft Entra místo cizího ID. Přihlášení běží v systémovém prohlížeči (OAuth + PKCE, přesměrování na `http://localhost`), bez vestavěného okna. Už přihlášení uživatelé zůstanou přihlášení: token si pamatuje ID, se kterým vznikl.

## 4.1.4 (2026-12-02)

- pCloud: OAuth token se posílá v parametru `access_token` (ne `auth`); dřív ho pCloud odmítl hláškou „Log in failed.“ i po úspěšném povolení v prohlížeči.

## 4.1.3 (2026-12-02)

- pCloud: přihlášení přes web běží v systémovém prohlížeči (OAuth, lokální přijímač na localhost:53682) – ve vestavěném okně nešlo kliknout na Povolit a token se nezachytil. Při chybě se do logu zapíšou názvy vrácených parametrů.

## 4.1.2 (2026-12-02)

- pCloud: vestavěné ID aplikace (OAuth) – tlačítko „Přihlásit přes web pCloudu“ otevře oficiální autorizaci pCloudu, vlastní ID už není potřeba (zůstává v Pokročilém). OAuth token nevyprší jako webová relace.

## 4.1.1 (2026-11-28)

- Windows: přihlašovací okno pCloudu už nezůstane bílé (softwarové vykreslování WebEngine, hlášení chyby načtení do okna a logu).
- pCloud: webové přihlášení má trvalý profil, takže po vypršení tokenu se okno samo zavře; do logu se zapisuje cesta k tokenu.
- `build-windows.bat` si umí nainstalovat Python a NSIS přes winget a kontroluje výstup PyInstalleru.
- `installer.nsi`: cesty se zpětnými lomítky, srozumitelná chyba při spuštění bez sestavené aplikace.

## 4.1.0 (2026-11-28)

- **Průzkumník Windows (pro obě aplikace):** v instalátoru jsou nové volitelné části – menu pravého tlačítka
  (*Zkopírovat odkaz ke sdílení*, *Otevřít na webu*) a overlay ikony stavu synchronizace (COM knihovna
  `onedriveoverlay.dll` / `pcloudoverlay.dll`, registrace přes UAC). Aplikace na Windows zapisuje stav do
  `%LOCALAPPDATA%\<onedrive-gui|pcloud-gui>\state.json` a Průzkumníku posílá oznámení o změně.
- Windows: akce z menu (`--share`, `--link`) fungují i ve Windows (schránka, oznámení); Nastavení ukazuje stav integrace s Průzkumníkem.
- Instalátory NSIS pro obě aplikace jsou ověřené kompilací; na skutečném Windows nezkoušené.

## 4.0.0 (2026-11-28)

- **Dvě samostatné aplikace:** OneDrive Klient a pCloud Klient. Společný kód, ale každá má vlastní program
  (`onedrive-klient`, `pcloud-klient`), ikonu (modrá / oranžová), nastavení, historii, logy, balíčky (DEB, RPM, Arch,
  Windows instalátor) a **vlastní plugin pro Dolphin** (`onedriveoverlay`, `pcloudoverlay` + samostatné menu sdílení).
  Lze nainstalovat jednu nebo obě, běží nezávisle.
- pCloud Klient při prvním spuštění převezme přihlášení a stav z verze 3.4 (druhý účet OneDrive Klienta); původní soubory zůstanou.
- Odstraněna správa více účtů uvnitř jedné aplikace (Nastavení → Služby a účty, přepínač `--account`).
- Sestavení balíčků je řízené profily (`packaging/brands/*.env`); `build-linux.sh` a `build-windows.bat` sestaví obě aplikace.
- Zdrojový kód: nový `odbrand.py` (profil), `odapp.py` (společný program), spouštěče `onedrive-native.py` a `pcloud-klient.py`.

## 3.4.6 (2026-11-28)

- **pCloud je oranžový:** okno, tlačítka, grafy i ikona v liště mají u účtu pCloud oranžovou barvu (OneDrive zůstává modrý),
  takže je na první pohled vidět, ve kterém účtu právě jsi.

## 3.4.5 (2026-11-28)

- **pCloud:** když server odmítne rekurzivní výpis kořene (chyba 1101), strom se načte složku po složce.

## 3.4.4 (2026-11-28)

- **pCloud:** chybové hlášky teď uvádějí, který požadavek selhal (a log i jeho parametry bez tokenu); počáteční diffid se zjišťuje podle dokumentace (`diff last=0`).

## 3.4.3 (2026-11-28)

- **pCloud:** tlačítko „Přihlásit přes web pCloudu“ – přihlášení na stránce my.pcloud.com ve vestavěném okně
  (funguje i s ověřovacím kódem), bez registrace vlastní aplikace. Přístupový token se převezme z přihlášené relace.
  Ověřeno jen na simulaci; na skutečném pCloudu je to nezkoušené.
- Přihlášení e-mailem a heslem u účtu s ověřovacím kódem pCloud odmítne („Please provide code“) – použij přihlášení přes web.

## 3.4.2 (2026-11-28)

- **pCloud:** přihlášení přes web (OAuth2 ve vestavěném okně). Vyžaduje ID vlastní aplikace z pCloud My Apps
  (Redirect URI `http://localhost:53682/`); heslo aplikace nevidí. Ověřeno jen na simulaci.

## 3.4.1 (2026-11-28)

- **pCloud:** podpora dvoufázového ověření – po zadání e-mailu a hesla se zobrazí políčko pro kód z ověřovací aplikace.
  Název parametru pCloud nedokumentuje, proto je to ověřeno jen na simulaci.

## 3.4.0 (2026-11-28)

- **Podpora pCloudu:** přihlášení jen e-mailem a heslem (bez prohlížeče a portálů), obousměrná synchronizace
  složky ~/pCloud (diff API: změny, mazání, přejmenování, přesuny), paralelní přenosy, omezení rychlosti,
  konflikty (ponechat obě / porovnat / sloučit), kontrola SHA-1 při převzetí existujících souborů,
  odkazy ke sdílení z Dolphinu. Heslo se pošle jen serveru pCloudu; ukládá se pouze přístupový token (chmod 600).
  Evropská i americká oblast se pozná automaticky.
- **Více účtů:** v Nastavení → Služby a účty lze přidat pCloud; každý účet běží jako samostatná instance
  aplikace (vlastní ikona v liště, nastavení, historie a logy). OneDrive zůstává beze změny.
- Texty v aplikaci se řídí aktivní službou (OneDrive / pCloud).
- Omezení: účty pCloudu s dvoufázovým ověřením se nepodporují; pCloud ověřen jen proti simulovanému API.
- Testy: 28 + 15 (pCloud) + zkouška GUI.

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
