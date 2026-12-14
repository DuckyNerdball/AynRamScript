#!/bin/sh
# Builds the zip files for a GitHub release into dist/. Each zip unpacks to a folder
# named AYNRAMSCRIPT, which is the name the launchers expect inside Download.
# The version, read from the script, only goes into each zip's comment; the file names carry
# none, because the README links to releases/latest.
out=$PWD/dist                     # or the folder given as $1 (the tests use one of their own)
[ -n "$1" ] && { out=$(cd "$1" && pwd) || exit 1; }
cd "$(dirname "$0")/.." || exit 1
version=$(sed -n 's/^VERSION=//p' 16gb/AYNRAMSCRIPT/dropcache_body.sh)
mkdir -p "$out"
for package in 16gb 12gb 8gb auto; do
  zip_file=$out/AynRamScript-$package.zip           # no version in the name: README links to releases/latest
  rm -f "$zip_file"
  # Each zip also gets dropcache_files.txt: its files with their sha256, which an update
  # (dropcache_update.sh) checks after unpacking. It is made here, in a copy, not in the repo.
  tmp=$(mktemp -d) || exit 1
  cp -R "$package/AYNRAMSCRIPT" "$tmp/" || exit 1
  (
    cd "$tmp/AYNRAMSCRIPT" || exit 1
    {
      echo "# AynRamScript files, package $package, version $version"
      for f in *; do
        [ -f "$f" ] && printf '%s  %s\n' "$(sha256sum < "$f" | cut -d ' ' -f 1)" "$f"
      done
    } > ../files.txt && mv ../files.txt dropcache_files.txt
  ) || exit 1
  (cd "$tmp" && zip -q -r -X "$zip_file" AYNRAMSCRIPT) || exit 1
  rm -rf "$tmp"
  echo "AynRamScript $version ($package) by asa07-salihg" | zip -q -z "$zip_file"   # the zip's comment
  echo "$zip_file"
done
