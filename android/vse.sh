#!/usr/bin/env bash
# Udělá všechno: podpisový klíč, nahrání na GitHub, sestavení, stažení APK a vydání obou aplikací.
#   ./vse.sh             nahraje změny, sestaví, vyzkouší a vydá verzi z app/build.gradle.kts
#   ./vse.sh --hotove       vydá už sestavená APK ze složky APK (nic nesestavuje)
#   ./vse.sh --bez-vydani   jen nahraje a stáhne hotová APK do dist/
# Kód je ve společném repozitáři. Vydání má každá aplikace ve vlastním, protože AppForge bere z repozitáře jedno APK.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO="krovak1/onedrive-pcloud-klient"
OD="krovak1/onedrive-android"; PC="krovak1/pcloud-android"
VER=$(grep -m1 versionName android/app/build.gradle.kts | sed -E 's/.*"(.+)".*/\1/')
die() { echo; echo "✘ $*"; exit 1; }
command -v gh >/dev/null || die "Chybí GitHub CLI. Fedora: sudo dnf install gh, Ubuntu: sudo apt install gh, Windows: winget install GitHub.cli"
command -v git >/dev/null || die "Chybí git."
gh auth status >/dev/null 2>&1 || gh auth login -w -p https
gh auth setup-git >/dev/null 2>&1 || true

if [ "${1:-}" = "--hotove" ]; then
  D=APK; ls "$D"/*-"$VER"-android.apk >/dev/null 2>&1 || die "Ve složce APK chybí hotové soubory verze $VER."
else
D=android/dist
echo "== 1/4 Podpisový klíč"
K="$HOME/cloud-klient-klic"
if [ ! -s "$K/podpis.jks" ]; then
  # nový klíč jen tehdy, když ještě žádný není: s jiným by nešly aktualizovat už nainstalované aplikace
  gh secret list -R "$REPO" | grep -q KEYSTORE_BASE64 && die "Klíč už na GitHubu je, ale tady chybí. Obnovte ze zálohy složku $K."
  command -v keytool >/dev/null || die "Chybí Java (keytool). Fedora: sudo dnf install java-latest-openjdk-headless, Ubuntu: sudo apt install default-jre-headless"
  mkdir -p "$K"; chmod 700 "$K"
  head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' > "$K/heslo.txt"
  keytool -genkeypair -keystore "$K/podpis.jks" -storetype PKCS12 -storepass "$(cat "$K/heslo.txt")" -alias klient -keyalg RSA -keysize 4096 -validity 20000 -dname "CN=Marek Chromy, O=krovak1, C=CZ" >/dev/null 2>&1
  echo "Vznikl nový klíč ve složce $K. ZÁLOHUJTE SI JI, bez ní nepůjdou vydávat aktualizace."
fi
base64 < "$K/podpis.jks" | tr -d '\r\n' | gh secret set KEYSTORE_BASE64 -R "$REPO"
tr -d '\r\n' < "$K/heslo.txt" | gh secret set KEYSTORE_PASSWORD -R "$REPO"
gh secret set KEY_ALIAS -b klient -R "$REPO"

echo "== 2/4 Nahrávám změny"
bash "android/nahraj na git.sh"
B=$(git rev-parse --abbrev-ref HEAD); SHA=$(git rev-parse HEAD)

echo "== 3/4 Sestavení a zkoušky na GitHubu"
# běh už podepsaný klíčem; push sám o sobě ho spustí jen při změně ve složce android, proto se spouští výslovně
OLD=$(gh run list -R "$REPO" --workflow android.yml --event workflow_dispatch -L 1 --json databaseId --jq '.[0].databaseId // 0')
gh workflow run android.yml -R "$REPO" --ref "$B" || die "Workflow nejde spustit. Musí být i ve větvi main (sloučte větev android do main)."
ID=$OLD; for _ in $(seq 30); do sleep 3; ID=$(gh run list -R "$REPO" --workflow android.yml --event workflow_dispatch -L 1 --json databaseId --jq '.[0].databaseId // 0'); [ "$ID" != "$OLD" ] && break; done
[ "$ID" != "$OLD" ] || die "GitHub běh nespustil: https://github.com/$REPO/actions"
echo "Trvá to asi 10 minut. Průběh: https://github.com/$REPO/actions/runs/$ID"
gh run watch "$ID" -R "$REPO" --exit-status --interval 15 >/dev/null || die "Sestavení nebo testy selhaly: https://github.com/$REPO/actions/runs/$ID"
rm -rf android/dist; mkdir -p android/dist; gh run download "$ID" -R "$REPO" -n apk -D android/dist; ls -la android/dist
[ "${1:-}" = "--bez-vydani" ] && { echo "✔ APK jsou v android/dist"; exit 0; }
fi

echo "== 4/4 Vydání $VER"
ZMENY=$(mktemp)
vydej() { # repozitář, název, soubor, popis, ikona
  gh repo view "$1" >/dev/null 2>&1 || {
    gh repo create "$1" --public --description "$4"
    T=$(mktemp -d); mkdir -p "$T/assets"; cp "$5" "$T/assets/icon.png"
    printf '# %s\n\n%s\n\nAPK stáhnete ve [vydáních](https://github.com/%s/releases). Zdrojový kód obou aplikací je v [%s](https://github.com/%s/tree/main/android).\n' "$2" "$4" "$1" "$REPO" "$REPO" > "$T/README.md"
    (cd "$T"; git init -qb main; git add -A; git -c user.name=krovak1 -c user.email=krovak1@users.noreply.github.com commit -qm "$2"; git push -q "https://github.com/$1.git" main); rm -rf "$T"
  }
  gh release view "v$VER" -R "$1" >/dev/null 2>&1 && { echo "Vydání $VER v $1 už je, přeskakuji. Pro nové zvyšte versionName i versionCode v android/app/build.gradle.kts."; return; }
  awk -v v="## $VER" 'index($0, v) == 1 {p = 1; next} /^## /{p = 0} p' android/CHANGELOG.md > "$ZMENY"
  gh release create "v$VER" -R "$1" --title "$2 $VER" --notes-file "$ZMENY" "$3"
}
vydej "$OD" "OneDrive Klient pro Android" "$D/OneDrive-Klient-$VER-android.apk" "OneDrive pro Android: správce souborů, galerie a automatické zálohování" assets/onedrive-klient.png
vydej "$PC" "pCloud Klient pro Android" "$D/pCloud-Klient-$VER-android.apk" "pCloud pro Android: správce souborů, galerie a automatické zálohování" assets/pcloud-klient.png
echo "✔ Hotovo: https://github.com/$OD/releases a https://github.com/$PC/releases"
