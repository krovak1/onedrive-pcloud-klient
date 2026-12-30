#!/usr/bin/env bash
# Stáhne Android SDK (cmdline-tools, platform-tools, platforma 35, build-tools) do ~/Android/Sdk
set -e
SDK="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}"
TOOLS_ZIP="commandlinetools-linux-11076708_latest.zip"
mkdir -p "$SDK/cmdline-tools"
if [ ! -x "$SDK/cmdline-tools/latest/bin/sdkmanager" ]; then
    echo "→ Stahuji Android command-line tools…"
    tmp=$(mktemp -d)
    curl -fL -o "$tmp/tools.zip" "https://dl.google.com/android/repository/$TOOLS_ZIP"
    unzip -q "$tmp/tools.zip" -d "$tmp"
    rm -rf "$SDK/cmdline-tools/latest"
    mv "$tmp/cmdline-tools" "$SDK/cmdline-tools/latest"
    rm -rf "$tmp"
fi
SM="$SDK/cmdline-tools/latest/bin/sdkmanager"
echo "→ Licence a balíčky SDK (cca 1 GB)…"
yes | "$SM" --sdk_root="$SDK" --licenses >/dev/null || true
"$SM" --sdk_root="$SDK" "platform-tools" "platforms;android-35" "build-tools;35.0.0"
echo "✓ Android SDK: $SDK"
