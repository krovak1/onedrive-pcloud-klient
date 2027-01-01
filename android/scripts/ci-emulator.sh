#!/usr/bin/env bash
# Zkouška jedné aplikace v emulátoru proti náhradnímu cloudu. Snímky jdou do shots/, chyby do poznámek běhu.
APP=$1; API=$2; FAILED=0; mkdir -p shots
if [ "$APP" = pcloud ]; then PKG=cz.marek.pcloudklient; NAME="pCloud Klient"; CIL="Data/Obrázky/Z fotoaparátu"; else PKG=cz.marek.onedriveklient; NAME="OneDrive Klient"; CIL="Obrázky/Z fotoaparátu"; fi
# POMALU=2 zdvojnásobí čekání (emulátor bez KVM); souřadnice jsou v procentech displeje
sleep() { command sleep "$(awk "BEGIN{print $1*${POMALU:-1}}")"; }
VEL=$(adb shell wm size | tail -1 | grep -oE '[0-9]+x[0-9]+'); W=${VEL%x*}; H=${VEL#*x}
sw() { adb shell input swipe $((W*$1/100)) $((H*$2/100)) $((W*$3/100)) $((H*$4/100)) ${5:-400}; }
radek() { ui t; echo $((W*89/100)) $(python3 scripts/ci_ui.py find shots/t.xml "$1" | cut -d' ' -f2); }
ui() { adb shell uiautomator dump /sdcard/ui.xml >/dev/null 2>&1; adb pull /sdcard/ui.xml "shots/$1.xml" >/dev/null 2>&1; }
text() { python3 scripts/ci_ui.py texts "shots/$1.xml"; }
shot() { ui "$1"; adb exec-out screencap -p > "shots/$1.png" 2>/dev/null; echo "OBRAZOVKA $1: $(text "$1")"
  python3 - "$1" "$APP-$API" <<'P'
import base64, io, sys
from PIL import Image
try:
    im = Image.open(f"shots/{sys.argv[1]}.png").convert("RGB"); im = im.resize((420, im.height * 420 // im.width)); b = io.BytesIO(); im.save(b, "WEBP", quality=62)
    s = base64.b64encode(b.getvalue()).decode()
    for i in range(0, len(s), 8000): print("SNIMEK", f"{sys.argv[2]}-{sys.argv[1]}", i // 8000, s[i:i + 8000])
except Exception as e: print("bez snímku", e)
P
}
fail() { echo "::error title=$APP API $API: $1::$(echo "$2" | tr '\n' ' ' | cut -c1-900)"; FAILED=1; }
has() { local n; for n in 1 2 3 4; do text "$1" | grep -qF "$2" && return 0; sleep 3; ui "$1"; done; fail "Na obrazovce $1 chybí: $2" "$(text "$1")"; }
hasnt() { ui "$1"; text "$1" | grep -qF "$2" && fail "Na obrazovce $1 nemá být: $2" "$(text "$1")"; }
tap() { local xy n; for n in 1 2 3 4; do ui t; xy=$(python3 scripts/ci_ui.py find shots/t.xml "$1" $2); [ -n "$xy" ] && { adb shell input tap $xy; sleep "${3:-2}"; return 0; }; sleep 3; done; fail "Nenalezeno: $1" "$(text t)"; return 1; }
hold() { local xy; ui t; xy=$(python3 scripts/ci_ui.py find shots/t.xml "$1" $2); [ -n "$xy" ] && adb shell input swipe $xy $xy 900 || fail "Nenalezeno k podržení: $1" "$(text t)"; sleep 2; }
back() { adb shell input keyevent 4; sleep 2; }
crash() {
  local f; f=$(adb logcat -d | grep -A 45 "FATAL EXCEPTION" | head -90)
  if echo "$f" | grep -q "$PKG"; then fail "PÁD: $1" "$(echo "$f" | grep -E 'Caused by|Exception|Error|at cz\.marek' | awk '!s[$0]++' | head -14)"; echo "$f"; fi
  adb shell pidof $PKG >/dev/null || fail "Aplikace neběží: $1" ""
  adb logcat -c
}
go() { adb shell "am start -n $PKG/cz.marek.klient.MainActivity $1" >/dev/null; sleep "${2:-4}"; }
stav() { curl -s http://127.0.0.1:8099/stav | python3 -c "import json,sys; f=json.load(sys.stdin)['soubory']; print('\n'.join(f))"; }
ceka() { local n; for n in $(seq 25); do stav | grep -qF "$1" && return 0; sleep 4; done; fail "V cloudu chybí: $1" "$(stav | tail -8)"; return 1; }

OD=${OD:-00}; cast() { [[ "$1" > "$OD" || "$1" = "$OD" ]]; }
for _ in $(seq 40); do curl -s http://127.0.0.1:8099/stav >/dev/null && break; sleep 1; done
adb logcat -G 8M; adb shell settings put global hide_error_dialogs 1
# fotky a soubory v telefonu
python3 - <<'P'
import importlib.util, os, sys
sys.argv = ["x"]
s = importlib.util.spec_from_file_location("s", "scripts/ci-server.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
os.makedirs("tel", exist_ok=True)
for n in range(3): open(f"tel/IMG_2026051{n}_101112.jpg", "wb").write(m.scene(400 + n))
open("tel/vypis.pdf", "wb").write(m.pdf()); open("tel/hra.apk", "wb").write(b"PK123")
P
adb shell mkdir -p /sdcard/DCIM/Camera /sdcard/Pictures/Jine /sdcard/Download/Prace
photo() {
  local name=$1 dir=$2 uri
  if [ "$API" -ge 30 ]; then
    uri=$(adb shell content insert --uri content://media/external_primary/images/media --bind _display_name:s:"$name" --bind mime_type:s:image/jpeg --bind relative_path:s:"$dir/" | tr -d '\r' | grep -o 'content://[^ ]*' | tail -1)
    if [[ ! "$uri" =~ /[0-9]+$ ]]; then
      local id
      id=$(adb shell content query --uri content://media/external_primary/images/media --projection _id:_display_name | grep "$name" | sed -E 's/.*_id=([0-9]+).*/\1/' | tail -1)
      [[ "$id" =~ ^[0-9]+$ ]] || return 1
      uri="content://media/external_primary/images/media/$id"
    fi
    adb shell -T content write --uri "$uri" < "tel/$name" || return 1
    adb shell content update --uri "$uri" --bind is_pending:i:0
  else
    adb push "tel/$name" "/sdcard/$dir/" >/dev/null
    adb shell am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d "file:///storage/emulated/0/$dir/$name" >/dev/null
  fi
}
if [ "$API" -ge 30 ]; then
  for _ in $(seq 45); do
    adb shell content query --uri content://media/external_primary/images/media --projection _id 2>&1 | grep -Eq 'No result|Row:' && break
    sleep 2
  done
  sleep 5
fi
photo IMG_20260510_101112.jpg DCIM/Camera || { sleep 5; photo IMG_20260510_101112.jpg DCIM/Camera; }
photo IMG_20260511_101112.jpg DCIM/Camera || { sleep 5; photo IMG_20260511_101112.jpg DCIM/Camera; }
photo IMG_20260512_101112.jpg Pictures/Jine || { sleep 5; photo IMG_20260512_101112.jpg Pictures/Jine; }
adb push tel/vypis.pdf /sdcard/Download/Prace/ >/dev/null; adb push tel/hra.apk /sdcard/Download/Prace/ >/dev/null
adb shell content query --uri content://media/external/images/media --projection _id:_display_name:_size

for _ in $(seq 30); do
  indexed=$(adb shell content query --uri content://media/external/images/media --projection _display_name | grep -c 'IMG_2026051[012]_101112.jpg')
  [ "$indexed" -ge 3 ] && break
  sleep 1
done
[ "$indexed" -ge 3 ] || { fail "MediaStore nezařadil testovací fotografie" "$indexed"; exit 1; }
adb install -r "$APP.apk" || { fail "Instalace" ""; exit 1; }
if [ "$API" -ge 33 ]; then for p in POST_NOTIFICATIONS READ_MEDIA_IMAGES READ_MEDIA_VIDEO; do adb shell pm grant $PKG android.permission.$p; done; else adb shell pm grant $PKG android.permission.READ_EXTERNAL_STORAGE; adb shell pm grant $PKG android.permission.WRITE_EXTERNAL_STORAGE; fi
[ "$API" -ge 29 ] && adb shell pm grant $PKG android.permission.ACCESS_MEDIA_LOCATION
[ "$API" -ge 30 ] && adb shell appops set --uid $PKG MANAGE_EXTERNAL_STORAGE allow
adb shell dumpsys deviceidle whitelist +$PKG >/dev/null
[ -n "${POMALU:-}" ] && adb shell cmd package compile -m speed -f $PKG
adb logcat -c
go "" 8; shot 01-prihlaseni; has 01-prihlaseni "Přihlásit se k"; crash "první spuštění"
adb shell am force-stop $PKG
go "--es test http://10.0.2.2:8099 --es ucet T" 10; shot 02-domu; has 02-domu "Volné"; has 02-domu "V tento den"; crash "Domů"
if [ "${MOBILE_ONLY:-0}" != 1 ]; then
sw 50 72 50 25 400; sleep 3; shot 02-domu-dole; crash "Domů dole"
# soubory
go "--es karta files"; shot 03-soubory; has 03-soubory "Dokumenty"; has 03-soubory "Obrázky"; crash "Soubory"
tap Dokumenty "" 4; shot 03-slozka; has 03-slozka "Smlouva.docx"; crash "složka"
for v in "Velké karty" Kompaktní Karty Řádky; do tap "Vzhled"; tap "$v"; shot "03-$(echo $v | tr -d ' ' | tr -cd A-Za-z)"; crash "vzhled $v"; done
tap "Nabídka: Smlouva.docx"; shot 03-nabidka; has 03-nabidka "Sdílet odkazem"; crash "nabídka"
tap "Sdílet odkazem"; tap "Vytvořit odkaz" "" 4; shot 03-odkaz; has 03-odkaz "https://"; tap "Hotovo"; crash "odkaz"
tap "Nabídka: Smlouva.docx"; tap "Přejmenovat"; shot 03-prejmenovat; has 03-prejmenovat "Název"; tap "Zrušit"; crash "přejmenování"
hold "Poznámky.txt"; tap "Rozpočet domu.xlsx"; shot 03-vyber; has 03-vyber "Přesunout"; tap "Přesunout"; shot 03-kam; has 03-kam "Přesunout sem"; back; tap "Zavřít"; tap "Zrušit výběr"; crash "výběr"
tap "Přidat"; shot 03-pridat; has 03-pridat "Skenovat dokument"; tap "Nová složka"; adb shell input text Zkouska; sleep 1; tap "Vytvořit" "" 4; shot 03-nova; has 03-nova "Zkouska"; crash "nová složka"
tap "Poznámky.txt" "" 5; shot 03-text; has 03-text "dřevo"; crash "text"; back
tap "Faktura 2026.pdf" "" 6; shot 03-pdf; has 03-pdf "1 strana"; crash "PDF"; back
tap "Nabídka: Poznámky.txt"; tap "Smazat"; sleep 1; tap "Smazat" last 4; hasnt 03-smazano "Poznámky.txt"; crash "mazání"
go "--es karta kos" 5; shot 04-kos; has 04-kos "Poznámky.txt"; tap "Obnovit" "" 6; ceka "Dokumenty/Poznámky.txt"; crash "koš"
# fotky
go "--es karta photos" 6; shot 05-fotky; has 05-fotky "Dnes"; crash "Fotky"
sw 50 81 50 21 300; sleep 4; shot 05-fotky-dole; crash "posun Fotek"
tap "Vzpomínky" "" 4; shot 05-vzpominky; has 05-vzpominky "Před rokem"; crash "Vzpomínky"
tap "Složky" "" 4; shot 05-slozky; has 05-slozky "Dovolená"; crash "složky"
if [ $APP = onedrive ]; then tap "Alba" "" 4; shot 05-alba; crash "alba"; fi
go "--es karta photos" 2; go "--es karta photos" 5; adb shell input tap $((W/6)) $((H*42/100)); sleep 6; shot 06-fotka; has 06-fotka "Upravit"; crash "prohlížeč"
sw 83 47 13 47 200; sleep 4; shot 06-dalsi; tap "Info"; shot 06-info; has 06-info "Rozměry"; tap "Zavřít"; back; crash "prohlížeč 2"
# které složky ukazuje galerie
go "--es karta galerie" 5; shot 07-galerie; has 07-galerie "Všechny složky"; tap "Jen vybrané" "" 4; shot 07-jen; tap "Obrázky" "" 4; shot 07-podslozky; has 07-podslozky "Dovolená"
adb shell input tap $(radek "Dovolená"); sleep 4; shot 07-vybrano; go "--es karta photos" 5; shot 07-vysledek; hasnt 07-vysledek "Dnes"; crash "výběr galerie"
go "--es karta galerie" 4; tap "Všechny složky"
go "--es karta uloziste" 4; shot 08-misto; has 08-misto "Největší soubory"; go "--es karta shared" 4; shot 08-sdilene; has 08-sdilene "Smlouva.docx"; crash "Sdílené"
fi
# automatické nahrávání: fotoaparát ano, jiná složka ne
go "--es karta set" 3; shot 09-nastaveni; has 09-nastaveni "Automatické nahrávání"; tap "Fotky a videa" "" 4; shot 09-pravidlo; has 09-pravidlo "Fotoaparát"; crash "pravidlo"
sw 50 81 50 21 300; sleep 2; shot 09-pravidlo-dole; sw 50 81 50 12 300; sleep 2; shot 09-pravidlo-konec; has 09-pravidlo-konec "/$CIL"; crash "pravidlo dole"
if [ "$API" -ge 34 ]; then
  adb shell svc data enable
  adb shell svc wifi disable
  sleep 8
  adb shell dumpsys connectivity | grep -E 'Active default network|Transports: CELLULAR' | head -5
  tap "Zapnout automatické" "" 8
  stav | grep -q IMG_20260510 && fail "Záloha před povolením mobilních dat" "$(stav | tail -5)"
  tap "Jen přes Wi-Fi" "" 4
else
  tap "Zapnout automatické" "" 6
fi
ceka "$CIL/2026/05/IMG_20260510_101112.jpg"; ceka "$CIL/2026/05/IMG_20260511_101112.jpg"
stav | grep -q "IMG_20260512_101112" && fail "Nahrála se i nevybraná složka" "$(stav | tail -5)"
adb shell svc wifi enable; sleep 6; crash "nahrávání fotek"; for _ in 1 2 3; do sw 50 25 50 90 250; done; sleep 2; shot 09-nahrano; has 09-nahrano "Všechno už je nahrané"
if [ "${MOBILE_ONLY:-0}" = 1 ]; then
  stav | grep IMG_202605
  exit "$FAILED"
fi
# pravidlo na soubory z Download
go "--es karta set" 3; tap "Soubory" last 4; tap "Vybrat složky v telefonu" "" 4; shot 10-telefon; has 10-telefon "Download"
tap "Download" "" 3; adb shell input tap $(radek "Prace"); sleep 2; shot 10-vyber; tap "Použít výběr" "" 4; shot 10-soubory; has 10-soubory "Download/Prace"; crash "složky telefonu"
ceka "Dokumenty/Z telefonu/vypis.pdf"; ceka "Dokumenty/Z telefonu/hra.apk"
go "--es karta misto" 5; tap "Nic" "" 6; shot 11-uvolnit; has 11-uvolnit "2 položky"; crash "uvolnění místa"
go "--es karta prenosy" 3; shot 12-prenosy; go "--es karta home" 4; shot 12-domu; has 12-domu "Všechno je nahrané"; crash "Přenosy"
# hledání, motivy, naležato
tap "Hledat"; adb shell input text faktura; sleep 4; shot 13-hledani; has 13-hledani "Faktura 2026.pdf"; back; back; back; crash "hledání"
for m in light mussel retro amber neon dark; do go "--es motiv $m --es karta home" 4; shot "14-$m"; go "--es karta photos" 2; go "--es karta photos" 3; [ $m = mussel ] && { shot 14-mussel-fotky; go "--es karta set" 3; shot 14-mussel-nastaveni; }; crash "motiv $m"; done
# povolení a vlastní Domů
go "--es karta povoleni" 4; shot 16-povoleni; has 16-povoleni "Běh na pozadí bez omezení"; crash "povolení"
go "--es karta home" 3; for _ in 1 2 3 4 5; do sw 50 80 50 20 250; done; sleep 2; tap "Upravit Domů" "" 3; shot 16-domu; has 16-domu "Rychlé akce"; tap "Dolů: Místo v cloudu"; tap "Uložit" "" 3; go "--es karta home" 3; for _ in 1 2 3 4 5; do sw 50 25 50 90 250; done; sleep 2; shot 16-domu-po; crash "Domů"
adb shell settings put system accelerometer_rotation 0; adb shell settings put system user_rotation 1; sleep 4; go "--es karta photos" 4; shot 15-nalezato; crash "naležato"; adb shell settings put system user_rotation 0; sleep 3
# cloud ve výběru souborů Androidu
adb shell content query --uri content://$PKG.dokumenty/root 2>&1 | grep -q "title=$NAME" || adb shell dumpsys package providers | grep -q "$PKG.dokumenty" || fail "Chybí ve výběru souborů" ""
# pravidelná práce na pozadí je naplánovaná a přežije zavření
adb shell dumpsys jobscheduler | grep -q "$PKG/androidx.work.impl.background.systemjob.SystemJobService" || fail "Práce na pozadí není naplánovaná" ""
python3 -c "
import importlib.util,sys; sys.argv=['x']; s=importlib.util.spec_from_file_location('s','scripts/ci-server.py'); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); open('tel/IMG_20260601_080000.jpg','wb').write(m.scene(777))"
adb shell input keyevent 3; photo IMG_20260601_080000.jpg DCIM/Camera
for _ in $(seq 40); do stav | grep -q IMG_20260601_080000 && break; sleep 5; done; stav | grep -q IMG_20260601_080000 || fail "Nová fotka se na pozadí nenahrála" "$(adb shell dumpsys jobscheduler | grep -A3 "$PKG" | head -20)"
crash "na pozadí"
exit $FAILED
