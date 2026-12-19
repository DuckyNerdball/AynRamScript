#!/bin/sh
# Builds dropcache_picker.dex (the window that opens when the script is started, the
# notification while it runs, and the unzip of an update) from tools/picker/Picker.kt,
# Layer.kt, Status.kt and Unzip.kt and puts it into the packages. Needs a JDK, the Kotlin compiler and the Android SDK (build-tools for R8, and a
# platform for android.jar):
#   ANDROID_HOME=/path/to/android/sdk KOTLIN_HOME=/path/to/kotlinc sh tools/build_picker.sh
# The dex in the packages was built with Kotlin 2.1.0 and R8 8.10.9.
cd "$(dirname "$0")/.." || exit 1
sdk=${ANDROID_HOME:-$ANDROID_SDK_ROOT}
[ -d "$sdk" ] || { echo "set ANDROID_HOME to the folder of the Android SDK"; exit 1; }
kotlin=${KOTLIN_HOME:-$(dirname "$(dirname "$(command -v kotlinc 2>/dev/null || echo /none/bin/kotlinc)")")}
[ -x "$kotlin/bin/kotlinc" ] && [ -r "$kotlin/lib/kotlin-stdlib.jar" ] || { echo "set KOTLIN_HOME to the folder of the Kotlin compiler"; exit 1; }
jar=$(ls "$sdk"/platforms/android-*/android.jar 2>/dev/null | sort -V | tail -n 1)
r8=$(ls "$sdk"/build-tools/*/lib/d8.jar 2>/dev/null | sort -V | tail -n 1)
[ -n "$jar" ] && [ -n "$r8" ] || { echo "no android.jar or d8.jar found under $sdk"; exit 1; }
tmp=$(mktemp -d)
# stand-ins for two hidden classes the layer menu uses, for compiling only; the real ones are
# on the device, so they are not put into the dex
mkdir -p "$tmp/stub"
javac -source 8 -target 8 -cp "$jar" -d "$tmp/stub" tools/picker/stub/android/view/*.java || exit 1
(cd "$tmp/stub" && jar cf ../stub.jar .) || exit 1
# no null checks on arguments: they would only pull more of the standard library in
"$kotlin/bin/kotlinc" tools/picker/Picker.kt tools/picker/Layer.kt tools/picker/Status.kt tools/picker/Unzip.kt -cp "$jar:$tmp/stub.jar" -d "$tmp/picker.jar" -jvm-target 1.8 -no-reflect \
  -Xno-param-assertions -Xno-call-assertions -Xno-receiver-assertions || exit 1
java -cp "$r8" com.android.tools.r8.R8 --release --min-api 30 --lib "$jar" --lib "$tmp/stub.jar" --output "$tmp" \
  --pg-conf tools/picker/rules.pro "$tmp/picker.jar" "$kotlin/lib/kotlin-stdlib.jar" || exit 1
cp "$tmp/classes.dex" 16gb/AYNRAMSCRIPT/dropcache_picker.dex
rm -rf "$tmp"
echo "built with $("$kotlin/bin/kotlinc" -version 2>&1 | grep -o 'kotlinc-jvm [0-9.]*'), $(basename "$(dirname "$jar")"), build-tools $(basename "$(dirname "$(dirname "$r8")")")"
sh tools/sync_packages.sh
