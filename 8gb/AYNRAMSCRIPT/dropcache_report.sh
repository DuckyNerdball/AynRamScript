# AYNRAMSCRIPT: write dropcache_report.txt (state, device, settings, full log) into this folder.
sh "$(ls /data/local/tmp/dropcache_ctl.sh 2>/dev/null || find /sdcard/ -path '*/Android' -prune -o -name dropcache_ctl.sh -exec ls -t {} + 2>/dev/null | head -n 1)" report > /dev/null 2>&1 &
