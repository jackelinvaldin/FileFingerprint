#!/bin/bash
# Builds the Android edition without Gradle: page, resources, Java, native libraries, signature.
#   ./build.sh          release for phones (arm64-v8a, armeabi-v7a)
#   ./build.sh test     debuggable build that also runs in the x86_64 emulator
#   SKIP_WEB=1          keep the page of the last build
set -e
cd "$(dirname "$0")"
MODE=${1:-release} VERSION=3.3.0 CODE=33000
SDK=${ANDROID_HOME:-$LOCALAPPDATA/Android/Sdk}; SDK=$(cygpath -u "$SDK")
TOOLS=$SDK/build-tools/35.0.0 JAR=$SDK/platforms/android-35/android.jar JAVA="/c/Program Files/Java/jdk-17/bin"
# The Windows build of aapt2 cannot open paths with Chinese characters, so the work happens in a plain folder.
T=${FP_BUILD:-$LOCALAPPDATA/Temp/fileprint-android}; T=$(cygpath -u "$T"); OUT=$T/$MODE
rm -rf "$OUT"; mkdir -p "$OUT"/{classes,dex,assets/web,res}
W() { cygpath -m "$1"; }

if [ -z "$SKIP_WEB" ] || [ ! -d web/dist ]; then (cd web && node node_modules/vite/bin/vite.js build --logLevel warn); fi
cp -r web/dist/. "$OUT/assets/web/"
cp assets/* "$OUT/assets/"
cp -r res/. "$OUT/res/"
cp AndroidManifest.xml "$OUT/"
[ "$MODE" = test ] && sed -i 's/<application /<application android:debuggable="true" /' "$OUT/AndroidManifest.xml"

"$TOOLS/aapt2.exe" compile --dir "$(W "$OUT/res")" -o "$(W "$OUT/res.zip")"
"$TOOLS/aapt2.exe" link -o "$(W "$OUT/base.apk")" -I "$(W "$JAR")" --manifest "$(W "$OUT/AndroidManifest.xml")" -A "$(W "$OUT/assets")" \
  --java "$(W "$OUT/gen")" --min-sdk-version 26 --target-sdk-version 34 --version-code $CODE --version-name $VERSION -0 onnx "$(W "$OUT/res.zip")"

[ -f "$T/ort/classes.jar" ] || { mkdir -p "$T/ort"; python -I -c "import sys,zipfile; z=zipfile.ZipFile(sys.argv[1]); [z.extract(n,sys.argv[2]) for n in z.namelist() if n=='classes.jar' or n.startswith('jni/')]" libs/ort/ort.aar "$(W "$T/ort")"; }
CP="$(W "$JAR");$(W "$T/ort/classes.jar")"
"$JAVA/javac" -encoding UTF-8 --release 17 -XDstringConcat=inline -Xlint:-options -nowarn -cp "$CP" -d "$(W "$OUT/classes")" \
  $(find java -name '*.java') "$(W "$OUT/gen/cn/fileprint/app/R.java")"
(cd "$OUT/classes" && "$JAVA/jar" cf ../app.jar .)
DEX=(--lib "$(W "$JAR")" --min-api 26 --output "$(W "$OUT/dex")"); [ "$MODE" = test ] && DEX+=(--debug) || DEX+=(--release)
"$JAVA/java" -cp "$(W "$TOOLS/lib/d8.jar")" com.android.tools.r8.D8 "${DEX[@]}" "$(W "$OUT/app.jar")" "$(W "$T/ort/classes.jar")"

ABIS="arm64-v8a armeabi-v7a"; [ "$MODE" = test ] && ABIS="x86_64 arm64-v8a"
python - "$(W "$OUT")" "$(W "$T/ort/jni")" $ABIS <<'P'
import sys, zipfile, os
out, jni, *abis = sys.argv[1:]
with zipfile.ZipFile(out + '/base.apk') as base, zipfile.ZipFile(out + '/raw.apk', 'w', zipfile.ZIP_DEFLATED, compresslevel=1 if out.endswith('test') else 9) as z:
    for i in base.infolist(): z.writestr(zipfile.ZipInfo(i.filename, (2024, 1, 1, 0, 0, 0)), base.read(i), i.compress_type)
    for f in sorted(os.listdir(out + '/dex')): z.write(f'{out}/dex/{f}', f)
    for a in abis:
        for f in ('libonnxruntime.so', 'libonnxruntime4j_jni.so'): z.write(f'{jni}/{a}/{f}', f'lib/{a}/{f}')
P
"$TOOLS/zipalign.exe" -f -p 4 "$(W "$OUT/raw.apk")" "$(W "$OUT/aligned.apk")"

# Updates only install over an app signed with the same key, so this file must be kept.
KEY=keys/release.p12 PASS=keys/password.txt
if [ ! -f $KEY ]; then
  mkdir -p keys; "$JAVA/java" -version 2>/dev/null; head -c 24 /dev/urandom | base64 | tr -d '/+=\n' > $PASS
  "$JAVA/keytool" -genkeypair -keystore $KEY -storetype PKCS12 -alias fileprint -keyalg RSA -keysize 3072 -sigalg SHA256withRSA -validity 18250 \
    -dname "CN=File Fingerprint" -storepass:file $PASS -keypass:file $PASS
fi
cp $KEY "$OUT/k.p12"; cp $PASS "$OUT/k.txt"
"$JAVA/java" -jar "$(W "$TOOLS/lib/apksigner.jar")" sign --ks "$(W "$OUT/k.p12")" --ks-pass "file:$(W "$OUT/k.txt")" --v1-signing-enabled false --v2-signing-enabled true --v3-signing-enabled true \
  --out "$(W "$OUT/fileprint.apk")" "$(W "$OUT/aligned.apk")"
rm -f "$OUT/k.p12" "$OUT/k.txt" "$OUT/raw.apk" "$OUT/aligned.apk" "$OUT/base.apk"
"$JAVA/java" -jar "$(W "$TOOLS/lib/apksigner.jar")" verify --print-certs "$(W "$OUT/fileprint.apk")" | head -2
ls -l "$OUT/fileprint.apk"
