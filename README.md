# GDrive Klient 1.0.0-beta.1

Nezávislý klient Marka Chromého pro Disk Google, odvozený z OneDrive Klienta 4.1.6 a mobilní verze 1.0.3. Vyžaduje souhlas s přístupem k souborům. Ověření Google není potvrzené. Pro první pokus použij testovací účet bez důležitých souborů.

## Linux a Windows

Linux používá Python 3, PyQt6 a requests. Spuštění ze zdrojů příkazem `python3 src/gdrive-klient.py`. Ve Fedoře použij RPM, v Debianu nebo Ubuntu DEB. Ve Windows rozbal celý ZIP a spusť GDrive-Klient.exe. Při problémech spusť diagnostika.cmd.

Před přihlášením zvol novou prázdnou složku. Po přihlášení se spustí obousměrná synchronizace obsahu Můj disk. Zkontroluj volné místo. Změny a mazání se přenášejí oběma směry. Obnovu smazaných souborů hledej v koši. Synchronizace nenahrazuje nezávislou zálohu. Beta synchronizuje běžné soubory a složky. Nativní dokumenty Google, zástupci a týmové disky se nesynchronizují. Duplicitní nebo neplatné názvy mohou synchronizaci pozastavit. Složky obsahující cloudové dokumenty nemaž z počítače. Integrace s Průzkumníkem a Dolphinem není součástí balíčku.

Přihlášení probíhá v systémovém prohlížeči s PKCE a náhodným portem na 127.0.0.1. Balíčky obsahují veřejné ID aplikace. Pokud Google při výměně kódu vyžádá client_secret, lze v Pokročilé vybrat vlastní JSON typu Desktop app. Soubor zůstává v profilu. Nikomu neposílej svůj token ani soubor s hesly.

## Android

Android 8+ se službami Google Play. Zvol účet Google a potvrď oprávnění. Přístup k médiím je nutný pro zálohování fotek. Záloha se řídí pravidly připojení. Veřejný odkaz umožní čtení nebo úpravy komukoli s odkazem. Dokumenty Google otevírej ve webovém rozhraní. Složky kopíruj po jednotlivých souborech.

V adresáři android použij JDK 17, Android SDK 36 a příkaz `./gradlew testGdriveReleaseUnitTest assembleGdriveRelease`. Pro vlastní podepsání nastav KEYSTORE_FILE, KEY_ALIAS a KEYSTORE_PASSWORD prostřednictvím místního prostředí. Pro novou registraci v Google Cloud přidej správné ID balíčku a otisk podpisu. Klíče ani přihlašovací údaje nepatří do repozitáře.

## Testy

`python3 -m unittest discover -s tests -v` ověřuje desktopové jádro s náhradou serveru. Po sestavení vyzkoušej přihlášení, obnovu relace, malý testovací soubor v obou směrech a obnovu z koše. Živý přístup vyžaduje povolené Google Drive API, aktivní registraci a oprávněný účet.

[Soukromí](https://krovak1.github.io/gdrive/privacy/) · [Podmínky](https://krovak1.github.io/gdrive/terms/)
