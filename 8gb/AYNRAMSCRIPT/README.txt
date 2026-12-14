AYNRAMSCRIPT

1. Put this folder in Download, so that you have Download/AYNRAMSCRIPT. Anywhere
   else on the internal storage works too, except inside Android.
2. Open Settings > Handheld Settings > Run script as Root (called Odin Settings or
   Thor Settings on some firmware, and under Advanced on Retroid).
3. Pick dropcache_run_plus.sh in this folder. This is the Start (menu) file: a small
   menu opens with the apps on your handheld.
4. Tick the apps you play with (DroidDeck is ticked already), switch Autostart on if
   it should start by itself after every reboot, and press Start. That's it, go and
   play.

While it runs you'll see a notification. Tap it to open the menu, or swipe it away to
close the script completely. "Clear all" won't touch it. If you press Stop in the menu,
the notification stays and says the script is off, so one tap starts it again.

To change your apps or autostart, or to see if it's running, tap the notification or
pick dropcache_run_plus.sh again. The dot next to the search bar shows On or Off.
Update saves your changes, Stop stops the script, and Cancel leaves everything as it
was.

Without autostart, pick dropcache_run_plus.sh again after a reboot.

To update, turn Wi-Fi on and pick dropcache_update.sh. It gets the newest version
from GitHub, checks it, keeps your settings and starts it again if the script was
running. dropcache_status.txt says how it went.

Which file does what:
  dropcache_run_plus.sh       Start (menu): also to change the apps or autostart, or
                              to check that it is running
  dropcache_run_basic.sh      Start (menu), with the switch set to Basic (the parked
                              RAM stays off)
  dropcache_stop.sh           Stop
  dropcache_report.sh         Get a report to attach to an issue (dropcache_report.txt)
  dropcache_update.sh         Update to the newest version (needs Wi-Fi)
  dropcache_uninstall.sh      Remove it, then delete this folder

dropcache_body.sh, dropcache_ctl.sh, dropcache_tuning.sh and dropcache_picker.dex
are the script itself. Do not pick those. dropcache_files.txt lists the files with
their checksums, for the update.

Full instructions: https://github.com/asa07-salihg/AynRamScript
