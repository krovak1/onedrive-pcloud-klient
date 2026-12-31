#!/usr/bin/env bash
# Lokální podpis hotových APK a publikace na GitHubu, bez přenosu klíče.
set -euo pipefail
umask 077
K=${1:-"$HOME/cloud-klient-klic"}
[[ -r "$K/podpis.jks" && -r "$K/heslo.txt" ]] || { echo "Chybí podpis.jks nebo heslo.txt v $K. Zadej cestu ke složce se zálohou jako první argument."; exit 1; }
K=$(realpath "$K")
for p in gh java curl unzip sha256sum; do command -v "$p" >/dev/null || { echo "Chybí $p. Na Fedoře použij sudo dnf install gh java-21-openjdk-devel curl unzip"; exit 1; }; done
gh auth status -h github.com >/dev/null 2>&1 || gh auth login -h github.com -w
D=$(mktemp -d)
trap 'rm -rf -- "$D"' EXIT
cd "$D"
curl -fsSL https://dl.google.com/dl/android/maven2/com/android/tools/build/apksig/8.9.1/apksig-8.9.1.jar -o apksig.jar
echo 'c070ed1394629d74641aa0906f60b2ffa1ee77e6366a1f93437f59717b1aeb89  apksig.jar' | sha256sum -c -
cat > Sign.java <<'JAVA'
import com.android.apksig.*;
import java.io.*;
import java.nio.file.*;
import java.security.*;
import java.security.cert.X509Certificate;
import java.util.*;

class Sign {
    static final String expected = "f7d596eee77657d3be4a611753c1d6f3adc951750224571b11169ef70ad4c71f";
    static String digest(X509Certificate c) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(c.getEncoded()));
    }
    public static void main(String[] args) throws Exception {
        char[] password = Files.readString(Path.of(args[0],"heslo.txt")).stripTrailing().toCharArray();
        KeyStore store = KeyStore.getInstance(new File(args[0],"podpis.jks"),password);
        for (String alias: Collections.list(store.aliases())) {
            if (!store.isKeyEntry(alias)) continue;
            X509Certificate cert = (X509Certificate)store.getCertificate(alias);
            if (!expected.equals(digest(cert))) continue;
            var key = (PrivateKey)store.getKey(alias,password);
            var config = new ApkSigner.SignerConfig.Builder("klient",key,List.of(cert)).build();
            for(String app : List.of("OneDrive","pCloud")) {
                String name = app+"-Klient-1.0.1-android.apk";
                File dest = new File(name);
                new ApkSigner.Builder(List.of(config)).setInputApk(new File("build",name))
                    .setOutputApk(dest).setOtherSignersSignaturesPreserved(false)
                    .setV4SigningEnabled(false).build().sign();
                var result = new ApkVerifier.Builder(dest).build().verify();
                if (!result.isVerified() || result.getSignerCertificates().size()!=1 ||
                    !expected.equals(digest(result.getSignerCertificates().get(0))))
                    throw new SecurityException("Neplatný podpis "+name);
                System.out.println(name+" – podpis odpovídá verzi 1.0.0");
            }
            return;
        }
        throw new SecurityException("Klíč neodpovídá verzi 1.0.0. Nic se nevydalo.");
    }
}
JAVA
gh api repos/krovak1/onedrive-pcloud-klient/actions/artifacts/18318005507/zip > apk.zip
echo '6afd0aa7c215d1ba3ec77329bce286faccf049cde4cb248019cacb9fb56575d4  apk.zip' | sha256sum -c -
unzip -q apk.zip 'OneDrive-Klient-1.0.1-android.apk' 'pCloud-Klient-1.0.1-android.apk' -d build
java -cp apksig.jar Sign.java "$K"
cat > notes.md <<'END'
- Oprava pádu při mazání a synchronizaci během načítání velké galerie nebo složky.
- Náhled se aktualizuje po úspěšném smazání. Po odstranění poslední fotky se zavře.
- Opakované potvrzení nespustí další mazání stejného souboru.

[Zdrojový kód verze 1.0.1](https://github.com/krovak1/onedrive-pcloud-klient/tree/6c434d2fc10093650a13a2a998c3f342e80d8397/android)
END
for app in OneDrive pCloud; do
    repo="krovak1/${app,,}-android"
    apk="$app-Klient-1.0.1-android.apk"
    if ! gh release view v1.0.1 -R "$repo" >/dev/null 2>&1; then
        gh release create v1.0.1 "$apk" -R "$repo" --target main --title "$app Klient pro Android 1.0.1" --notes-file notes.md
    fi
    gh release download v1.0.1 -R "$repo" -p "$apk" -D kontrola
    cmp "$apk" "kontrola/$apk"
    echo "Ověřeno https://github.com/$repo/releases/tag/v1.0.1"
done
