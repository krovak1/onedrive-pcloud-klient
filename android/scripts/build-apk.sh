#!/usr/bin/env bash
# Sestaví APK OneDrive Klient a pCloud Klient na Linuxu (Fedora / Ubuntu / Arch).
#   scripts/build-apk.sh           → dist/*-debug.apk
#   scripts/build-apk.sh release   → dist/*.apk (podepsáno ladicím klíčem, k vydání slouží vse.sh)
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
if [ ! -d "$SDK/platforms/android-36" ] || [ ! -d "$SDK/build-tools/35.0.0" ]; then
    ANDROID_HOME="$SDK" bash scripts/setup-sdk.sh
fi
export ANDROID_HOME="$SDK"
echo "sdk.dir=$SDK" > local.properties

# --- sestavení obou aplikací
chmod +x gradlew
[ "$TYPE" = "release" ] || TYPE=debug
./gradlew --no-daemon "assemble${TYPE^}"
mkdir -p dist
[ "$TYPE" = "release" ] && S="" || S="-debug"
cp "app/build/outputs/apk/onedrive/$TYPE/app-onedrive-$TYPE.apk" "dist/OneDrive-Klient-$VER$S.apk"
cp "app/build/outputs/apk/pcloud/$TYPE/app-pcloud-$TYPE.apk" "dist/pCloud-Klient-$VER$S.apk"
echo; echo "✓ Hotovo:"; ls -la dist/
echo "  Instalace přes USB ladění: adb install -r dist/OneDrive-Klient-$VER$S.apk"
