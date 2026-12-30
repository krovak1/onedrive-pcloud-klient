#!/usr/bin/env bash
# Sestaví APK NewsForge na Linuxu (Fedora / Ubuntu / Arch).
#   scripts/build-apk.sh           → dist/NewsForge-<verze>-debug.apk
#   scripts/build-apk.sh release   → dist/NewsForge-<verze>.apk (podepsáno debug klíčem)
# Potřeba: curl, unzip. JDK 21 a Android SDK si skript případně stáhne sám.
set -e
cd "$(dirname "$0")/.."
TYPE="${1:-debug}"
VER=$(grep -m1 'versionName' app/build.gradle.kts | sed -E 's/.*"(.+)".*/\1/')

# --- Java 17–23 (Gradle 8.10)
java_ok() {
    command -v java >/dev/null || return 1
    v=$(java -version 2>&1 | head -1 | sed -E 's/.*version "([0-9]+).*/\1/')
    [ "$v" -ge 17 ] 2>/dev/null && [ "$v" -le 23 ]
}
if ! java_ok; then
    JDK="$HOME/.local/jdk-21"
    if [ ! -x "$JDK/bin/java" ]; then
        echo "→ Stahuji JDK 21 (Temurin) do $JDK…"
        arch=$(uname -m); [ "$arch" = "aarch64" ] && arch=aarch64 || arch=x64
        tmp=$(mktemp -d)
        curl -fL -o "$tmp/jdk.tar.gz" "https://api.adoptium.net/v3/binary/latest/21/ga/linux/$arch/jdk/hotspot/normal/eclipse"
        mkdir -p "$JDK"
        tar -xzf "$tmp/jdk.tar.gz" -C "$JDK" --strip-components=1
        rm -rf "$tmp"
    fi
    export JAVA_HOME="$JDK"
    export PATH="$JDK/bin:$PATH"
fi
echo "→ Java: $(java -version 2>&1 | head -1)"

# --- Android SDK
SDK="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}"
if [ ! -d "$SDK/platforms/android-35" ] || [ ! -d "$SDK/build-tools/35.0.0" ]; then
    ANDROID_HOME="$SDK" bash scripts/setup-sdk.sh
fi
export ANDROID_HOME="$SDK"
echo "sdk.dir=$SDK" > local.properties

# --- sestavení
chmod +x gradlew
if [ "$TYPE" = "release" ]; then
    ./gradlew --no-daemon assembleRelease
    SRC=app/build/outputs/apk/release/app-release.apk
    OUT="dist/NewsForge-$VER.apk"
else
    ./gradlew --no-daemon assembleDebug
    SRC=app/build/outputs/apk/debug/app-debug.apk
    OUT="dist/NewsForge-$VER-debug.apk"
fi
mkdir -p dist
cp "$SRC" "$OUT"
echo
echo "✓ Hotovo: $OUT"
ls -la dist/
echo "  Instalace přes USB ladění: adb install -r \"$OUT\"  (nebo zkopírujte APK do telefonu)"
