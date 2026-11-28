#!/usr/bin/env bash
# Společné funkce pro sestavení balíčků obou aplikací (OneDrive Klient, pCloud Klient).
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VER="$(tr -d '[:space:]' < "$ROOT/VERSION")"

load_brand() {            # load_brand onedrive|pcloud
  [ -f "$ROOT/packaging/brands/$1.env" ] || { echo "Neznámá aplikace: $1 (onedrive | pcloud)" >&2; exit 1; }
  # shellcheck disable=SC1090
  source "$ROOT/packaging/brands/$1.env"
}

render() {                # render vstup výstup  – dosadí @PROMĚNNÉ@
  sed -e "s|@VERSION@|$VER|g; s|@APPNAME@|$APPNAME|g; s|@SERVICE@|$SERVICE|g; s|@CMD@|$CMD|g; s|@LAUNCHER@|$LAUNCHER|g" \
      -e "s|@PLUGIN@|$PLUGIN|g; s|@DOLPHIN_DIR@|$DOLPHIN_DIR|g; s|@SUMMARY@|$SUMMARY|g; s|@DESC@|$DESC|g" \
      -e "s|@DOLPHIN_SUMMARY@|$DOLPHIN_SUMMARY|g; s|@BRAND@|$BRAND|g" "$1" > "$2"
}

stage_app() {             # stage_app CÍL  – souborový strom balíčku aplikace (usr/...)
  local D="$1"
  install -d "$D/usr/bin" "$D/usr/share/$CMD/dolphin" "$D/usr/share/applications" "$D/usr/share/kio/servicemenus" \
    "$D/usr/share/icons/hicolor/scalable/apps" "$D/usr/share/icons/hicolor/512x512/apps"
  render "$ROOT/packaging/linux/launcher.in" "$D/usr/bin/$CMD"; chmod 755 "$D/usr/bin/$CMD"
  install -m644 "$ROOT"/src/*.py "$D/usr/share/$CMD/"
  install -m755 "$ROOT/src/install-dolphin-plugin.sh" "$D/usr/share/$CMD/"
  install -m644 "$ROOT/$DOLPHIN_DIR"/CMakeLists.txt "$ROOT/$DOLPHIN_DIR/$PLUGIN.cpp" "$ROOT/$DOLPHIN_DIR/$PLUGIN.json" \
    "$D/usr/share/$CMD/dolphin/"
  render "$ROOT/packaging/linux/app.desktop.in" "$D/usr/share/applications/$CMD.desktop"; chmod 644 "$D/usr/share/applications/$CMD.desktop"
  install -m755 "$ROOT/$DOLPHIN_DIR/$SERVICEMENU" "$D/usr/share/kio/servicemenus/$CMD.desktop"
  install -m644 "$ROOT/assets/$CMD.svg" "$D/usr/share/icons/hicolor/scalable/apps/"
  install -m644 "$ROOT/assets/$CMD.png" "$D/usr/share/icons/hicolor/512x512/apps/"
}

dolphin_sources() {       # dolphin_sources CÍL  – zdrojáky pluginu (CMakeLists, cpp, json)
  install -d "$1"
  install -m644 "$ROOT/$DOLPHIN_DIR"/CMakeLists.txt "$ROOT/$DOLPHIN_DIR/$PLUGIN.cpp" "$ROOT/$DOLPHIN_DIR/$PLUGIN.json" "$1/"
}
