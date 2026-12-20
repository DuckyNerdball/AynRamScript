# AYNRAMSCRIPT: update to the newest version from GitHub (needs Wi-Fi). The result is written to dropcache_status.txt in this folder.
sh "$(ls /data/local/tmp/dropcache_ctl.sh 2>/dev/null || find /sdcard/ -path '*/Android' -prune -o -name dropcache_ctl.sh -exec ls -t {} + 2>/dev/null | head -n 1)" update > /dev/null 2>&1 &
