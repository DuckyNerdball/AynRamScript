# AYNRAMSCRIPT: start plus (cache control and parked RAM switched on). Recommended.
sh "$(ls /data/local/tmp/dropcache_ctl.sh 2>/dev/null || find /sdcard/ -path '*/Android' -prune -o -name dropcache_ctl.sh -exec ls -t {} + 2>/dev/null | head -n 1)" start plus lock > /dev/null 2>&1 &
