# AYNRAMSCRIPT: start basic (cache control only). Run it from Settings, Handheld Settings, Run script as Root.
sh "$(ls /data/local/tmp/dropcache_ctl.sh 2>/dev/null || find /sdcard/ -path '*/Android' -prune -o -name dropcache_ctl.sh -exec ls -t {} + 2>/dev/null | head -n 1)" start lock > /dev/null 2>&1 &
