#!/system/bin/sh
# Probe only. Locks the throwaway folder Download/aynram_fm_test/AYNRAMSCRIPT on the
# storage's own layer (/data/media/0): owner root, files 444, folder 555. unlock puts back
# the owners and modes saved before the first lock. show only lists them.
T=/data/media/0/Download/aynram_fm_test/AYNRAMSCRIPT
H=/data/media/0/Download/aynram_locktest
SAVE=$H/saved_modes.txt
echo "== $1 $(date '+%F %T') uid=$(id -u) context=$(tr -d '\000' < /proc/self/attr/current 2>/dev/null) selinux=$(getenforce 2>/dev/null)"
show() {
  ls -lnd "$T/.." "$T"
  ls -ln "$T"
  echo "-- the same folder as apps see it:"
  ls -lnd /sdcard/Download/aynram_fm_test/AYNRAMSCRIPT
  ls -ln /sdcard/Download/aynram_fm_test/AYNRAMSCRIPT | head -n 4
}
case $1 in
  lock)
    [ -d "$T" ] || { echo "no folder $T"; exit 1; }
    if [ ! -s "$SAVE" ]; then
      { stat -c '%u %g %a %n' "$T"; for f in "$T"/*; do stat -c '%u %g %a %n' "$f"; done; } > "$SAVE"
    fi
    echo "-- before"; show
    for f in "$T"/*; do
      [ -f "$f" ] || continue
      chown 0:0 "$f" || echo "chown failed: $f"
      chmod 444 "$f" || echo "chmod failed: $f"
    done
    chown 0:0 "$T" || echo "chown failed: $T"
    chmod 555 "$T" || echo "chmod failed: $T"
    echo "-- after"; show ;;
  unlock)
    [ -s "$SAVE" ] || { echo "nothing saved, nothing to put back"; exit 1; }
    while read -r u g a n; do
      chown "$u:$g" "$n" || echo "chown failed: $n"
      chmod "$a" "$n" || echo "chmod failed: $n"
    done < "$SAVE"
    echo "-- after unlock"; show ;;
  *)
    show ;;
esac
