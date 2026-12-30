# OneDrive Klient a pCloud Klient pro Android

Dvě samostatné aplikace z jednoho kódu, stejně jako klienti pro počítač. OneDrive je modrý, pCloud oranžový, vedle sebe se nehádají. Android 8 a novější. Neoficiální, bez reklam a bez sledování, data jdou jen přímo mezi telefonem a cloudem.

## Co umí

- **Soubory:** procházení, řazení, čtyři vzhledy, hromadný výběr, nová složka, přejmenování, přesun, kopírování přímo v cloudu, mazání, koš s obnovou, starší verze, oblíbené, hledání bez diakritiky (OneDrive i v obsahu), podrobnosti, co zabírá místo.
- **Offline:** soubory i celé složky, samy se obnovují.
- **Otevírání a úpravy:** fotky, videa, hudba, PDF a texty přímo v aplikaci. Ostatní v jiné aplikaci, změny se samy nahrají zpátky; když se soubor mezitím změnil i v cloudu, uloží se vedle jako konflikt.
- **Fotky:** galerie po dnech s posuvníkem po měsících, videa, vzpomínky z tohoto dne, prezentace, alba (osobní OneDrive), složky. **Které složky galerie ukazuje, si vyberete:** všechny, nebo jen zaškrtnuté, včetně výjimek u podsložek.
- **Automatické nahrávání podle pravidel:** pro každé pravidlo zvlášť složky v telefonu, typy souborů, přípony, největší velikost, jen nové, cílová složka, dělení po rocích a měsících nebo jako v telefonu, jen přes Wi-Fi. Fotky jdou z výchozího nastavení do `Obrázky/Z fotoaparátu` (OneDrive) a `Data/Obrázky/Z fotoaparátu` (pCloud).
  - Co už v cloudu je, třeba z oficiální aplikace, pozná podle otisku a nenahraje znovu. Nic v cloudu nepřepíše.
  - Za nahraný se soubor počítá, až když otisk v cloudu souhlasí s telefonem.
- **Uvolnění místa:** smaže z telefonu jen fotky, u kterých znovu ověří, že v cloudu jsou.
- **Sdílení** odkazem s platností a heslem (podle předplatného), přehled sdíleného, zrušení, otevření cizího odkazu OneDrive.
- **Skener dokumentů** do PDF (potřebuje Služby Google Play), foťák, příjem souborů přes Sdílet z jiných aplikací.
- **Výběr souborů Androidu:** cloud vidí i ostatní aplikace při otevírání a ukládání.
- **Domů** si poskládáte: co se ukazuje a v jakém pořadí. **Povolení a běh na pozadí** má vlastní přehled a na Domů upozorní, když něco schází.
- Zámek otiskem, widgety Vzpomínka a Rychlé akce, motivy jako NewsForge včetně Mušle.

## Co cloudy jiným aplikacím nedovolí

| | OneDrive | pCloud |
|---|---|---|
| Osobní trezor / Crypto | ne | ne |
| Celý koš | ne, jen co zmizelo, co aplikaci používáte | ano |
| Seznam „Sdílené se mnou“ | ne, Microsoft ho v listopadu 2026 vypnul | ano |
| Alba | jen osobní účet | ne, místo nich složky |
| Odkaz s možností úprav | ano | ne |

## Sestavení a vydání

- `scripts/build-apk.sh` nebo `scripts\build-apk.bat`: APK na vlastním počítači, SDK si stáhne samo.
- `./"nahraj na git.sh"`: nahraje změny. GitHub Actions je sestaví, otestuje a vyzkouší v emulátoru.
- `./vse.sh` nebo `vse.bat`: celé vydání. Poprvé vytvoří podpisový klíč ve složce `~/cloud-klient-klic`. **Zálohujte si ji**, bez ní nepůjde vydat aktualizace. Každá aplikace se vydá do vlastního repozitáře (`krovak1/onedrive-android`, `krovak1/pcloud-android`), protože AppForge bere z repozitáře jedno APK.

Testy: `./gradlew testOnedriveDebugUnitTest testPcloudDebugUnitTest`. Pouští oba klienty proti náhradnímu cloudu `scripts/ci-server.py` (potřebuje Python s Pillow).

**Google Play:** nahrávání jiných souborů než fotek používá povolení `MANAGE_EXTERNAL_STORAGE`. Google ho schvaluje zvlášť přes formulář v konzoli. Bez schválení je potřeba ho pro Google Play z `AndroidManifest.xml` vyřadit; fotky a videa fungují i bez něj.

## Kód

`Cloud.kt` společné rozhraní a přihlášení, `OneDrive.kt` a `PCloud.kt` klienti API, `Db.kt` místní index celého cloudu, `Sync.kt` změny (delta / diff), `Jobs.kt` přenosy na pozadí, `Backup.kt` pravidla nahrávání, `Files.kt` offline a otevírání, `Gallery.kt` výběr fotek, `Provider.kt` výběr souborů Androidu, `*Ui.kt` obrazovky.

Licence MIT. Marek Chromý.
