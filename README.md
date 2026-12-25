<p align="center">
  <img alt="AynRamScript" src="artwork/banner.svg" width="100%">
</p>

Heavy games on AYN & Retroid handhelds can get closed in the middle of a loading screen while several GB of RAM still show as available. AynRamScript is a small background script written to stop that. It is started from the handheld's own **Run script as Root** setting, so it needs no rooting, no bootloader unlock and no computer.

It does not change any Android or kernel setting. After a reboot it is just not running any more, unless autostart was turned on.

<p align="center">
  <a href="https://github.com/asa07-salihg/AynRamScript/releases/latest/download/AynRamScript-16gb.zip"><img src="https://img.shields.io/badge/Download-16%20GB-2f6fed?style=for-the-badge" alt="Download the package for 16 GB devices"></a>
  <a href="https://github.com/asa07-salihg/AynRamScript/releases/latest/download/AynRamScript-12gb.zip"><img src="https://img.shields.io/badge/Download-12%20GB-2f6fed?style=for-the-badge" alt="Download the package for 12 GB devices"></a>
  <a href="https://github.com/asa07-salihg/AynRamScript/releases/latest/download/AynRamScript-8gb.zip"><img src="https://img.shields.io/badge/Download-8%20GB-2f6fed?style=for-the-badge" alt="Download the package for 8 GB devices"></a>
  <a href="https://github.com/asa07-salihg/AynRamScript/releases/latest/download/AynRamScript-auto.zip"><img src="https://img.shields.io/badge/Download-Auto-5b6b82?style=for-the-badge" alt="Download the package that picks the limits itself"></a>
</p>

<p align="center">
  <a href="https://github.com/asa07-salihg/AynRamScript/releases"><img src="https://img.shields.io/github/downloads/asa07-salihg/AynRamScript/total?style=for-the-badge&label=Total%20downloads&color=2f6fed" alt="Total downloads"></a>
</p>

> Unofficial. Not affiliated with AYN or Retroid. Only download it from this repository's [Releases](https://github.com/asa07-salihg/AynRamScript/releases).

https://github.com/user-attachments/assets/51b5849a-8bd1-4035-8086-2ff0bc8cccf0

## Which package

| Package | For | Limits | Tested |
|---|---|---|---|
| **16gb** | 16 GB of RAM, such as the Thor Max | as measured on a Thor Max | yes |
| **12gb** | 12 GB, such as the Thor Pro | the 16 GB limits times 3/4 | yes |
| **8gb** | 8 GB, such as the Thor Base | the 16 GB limits times 1/2 | yes |
| **auto** | any of the above | reads the RAM at start and uses the matching set | on a Thor Max |

All four are the same script, only the numbers in `dropcache_tuning.sh` differ. The limits were measured on a 16 GB Thor Max. The 12 and 8 GB numbers are those scaled down. Take the package for your RAM, or auto if you are not sure. On the Thor Base all of the RAM is on from the start, so plus has nothing to switch on there and works the same as basic.

## Install

1. On the handheld, download the zip for your RAM and unpack it into `Download`. You should end up with a folder `Download/AYNRAMSCRIPT`. Anywhere else on the internal storage works too, except inside `Android`.
2. Open **Settings → Handheld Settings → Run script as Root** (called Odin Settings or Thor Settings on some firmware, and under **Advanced** on Retroid).
3. Pick **`dropcache_run_plus.sh`** in that folder. This is the **Start (menu)** file: a small menu opens with the apps on your handheld.
4. Tick the apps you play with (DroidDeck is ticked already), switch **Autostart** on if it should start by itself after every reboot, and press **Start**. That's it, go and play.

While it runs you'll see a notification. **Tap it to open the menu**, or **swipe it away to close the script completely**. "Clear all" won't touch it. If you press **Stop** in the menu, the notification stays and says the script is off, so one tap starts it again.

<p align="center">
  <img src="artwork/notification_on.png" alt="The notification while the script runs: AynRamScript is on (plus). Tap for the menu. Swipe to close completely." width="49%">
  <img src="artwork/notification_off.png" alt="After Stop in the menu: AynRamScript is off. Tap to start. Swipe to close completely." width="49%">
</p>

**To change your apps or autostart, or to see if it's running,** tap the notification or pick `dropcache_run_plus.sh` again. The dot next to the search bar shows **On** or **Off**. **Update** saves your changes, **Stop** stops the script, and **Cancel** leaves everything as it was.

<p align="center">
  <img src="artwork/menu_light.png" alt="The menu: a search bar, the Off dot, the version with Check for updates, the apps with tick boxes, the Basic / Plus and Autostart switches, Experimental, and Cancel and Start" width="49%">
  <img src="artwork/menu_dark.png" alt="The same menu in dark mode" width="49%">
</p>

<p align="center">
  <img src="artwork/experimental_light.png" alt="Experimental in the menu: Make room when the game opens, More compressed memory and Hold the file cache are ticked, Multi-gen LRU is further down and not ticked" width="49%">
  <img src="artwork/experimental_dark.png" alt="Experimental in dark mode" width="49%">
</p>

Without autostart, pick `dropcache_run_plus.sh` again after a reboot.

With a computer it is one command from the unpacked zip, then step 2:

```
adb push AYNRAMSCRIPT /sdcard/Download/
```

Once the script has run, its folder is locked (see below), and adb can't write into it either. Pick `dropcache_uninstall.sh` before you push a new copy.

To update, pick `dropcache_update.sh` with Wi-Fi on (9.1 and later). It downloads the zip of your package from the newest release, the same zip as on the release page, and checks every file in it before it replaces anything. Your `dropcache.conf` stays as it is, and if the script was running, the new version starts right away. The result is in `dropcache_status.txt`. The update runs code from this repo as root that you haven't read first, the same as unpacking a new zip yourself. If you'd rather read it before, update by hand.

To update by hand, pick `dropcache_uninstall.sh` first. From 9.4 that is what unlocks the folder. Then delete the old `AYNRAMSCRIPT` folder (copy your `dropcache.conf` somewhere first if you want to keep your settings), unpack the new one and pick `dropcache_run_plus.sh` again. Copying the new folder over the old one works too, but leaves files from older versions behind. If you unpack a newer version somewhere else and keep the installed one, the start files switch to the newer one only if every file of it is the official release, which the script checks on GitHub.

To hear about new versions, [Obtainium](https://github.com/ImranR98/Obtainium) can track the releases. It only tells you when one is out. Then pick `dropcache_update.sh`.

<p align="center">
  <a href="https://apps.obtainium.imranr.dev/redirect?r=obtainium://app/%7B%22id%22%3A%221475578462%22%2C%22url%22%3A%22https%3A%2F%2Fgithub.com%2Fasa07-salihg%2FAynRamScript%22%2C%22author%22%3A%22asa07-salihg%22%2C%22name%22%3A%22AynRamScript%22%2C%22preferredApkIndex%22%3A0%2C%22additionalSettings%22%3A%22%7B%5C%22includePrereleases%5C%22%3Afalse%2C%5C%22fallbackToOlderReleases%5C%22%3Atrue%2C%5C%22filterReleaseTitlesByRegEx%5C%22%3A%5C%22%5C%22%2C%5C%22filterReleaseNotesByRegEx%5C%22%3A%5C%22%5C%22%2C%5C%22verifyLatestTag%5C%22%3Afalse%2C%5C%22sortMethodChoice%5C%22%3A%5C%22date%5C%22%2C%5C%22useLatestAssetDateAsReleaseDate%5C%22%3Afalse%2C%5C%22releaseTitleAsVersion%5C%22%3Afalse%2C%5C%22github-creds%5C%22%3A%5C%22%5C%22%2C%5C%22GHReqPrefix%5C%22%3A%5C%22%5C%22%2C%5C%22trackOnly%5C%22%3Atrue%2C%5C%22versionExtractionRegEx%5C%22%3A%5C%22%5C%22%2C%5C%22matchGroupToUse%5C%22%3A%5C%22%5C%22%2C%5C%22versionDetection%5C%22%3Atrue%2C%5C%22releaseDateAsVersion%5C%22%3Afalse%2C%5C%22useVersionCodeAsOSVersion%5C%22%3Afalse%2C%5C%22apkFilterRegEx%5C%22%3A%5C%22%5C%22%2C%5C%22invertAPKFilter%5C%22%3Afalse%2C%5C%22autoApkFilterByArch%5C%22%3Atrue%2C%5C%22appName%5C%22%3A%5C%22AynRamScript%5C%22%2C%5C%22appAuthor%5C%22%3A%5C%22%5C%22%2C%5C%22shizukuPretendToBeGooglePlay%5C%22%3Afalse%2C%5C%22allowInsecure%5C%22%3Afalse%2C%5C%22exemptFromBackgroundUpdates%5C%22%3Afalse%2C%5C%22skipUpdateNotifications%5C%22%3Afalse%2C%5C%22about%5C%22%3A%5C%22RAM%20script%20for%20AYN%20and%20Retroid%20handhelds%2C%20run%20with%20Run%20script%20as%20Root%5C%22%2C%5C%22refreshBeforeDownload%5C%22%3Afalse%2C%5C%22includeZips%5C%22%3Afalse%2C%5C%22zippedApkFilterRegEx%5C%22%3A%5C%22%5C%22%7D%22%2C%22categories%22%3A%5B%22Track%20Only%22%5D%2C%22allowIdChange%22%3Afalse%2C%22overrideSource%22%3A%22GitHub%22%7D"><img alt="Track it with Obtainium" height="80" src="https://github.com/user-attachments/assets/713d71c5-3dec-4ec4-a3f2-8d28d025a9c6"/></a>
</p>

<details>
<summary><b>Which file does what</b></summary>

Everything works the same way: open **Run script as Root**, pick one file from `Download/AYNRAMSCRIPT`, done. Each file does one thing and writes the result to `dropcache_status.txt` in the same folder.

| You want to | Pick this file |
|---|---|
| **Start (menu)**: also to change the apps or autostart, or to check that it is running | `dropcache_run_plus.sh` |
| **Start (menu)**, with the switch set to Basic (the parked RAM stays off) | `dropcache_run_basic.sh` |
| Stop | `dropcache_stop.sh` |
| Get a report to attach to an issue | `dropcache_report.sh` |
| Update to the newest version (needs Wi-Fi) | `dropcache_update.sh` |
| Remove it | `dropcache_uninstall.sh`, then delete the folder |

- You will probably only ever need the first one. What plus adds is explained under [What it does](#what-it-does).
- Both start files open the menu, and so does tapping the notification. **Start** (**Update** while it runs) saves your choice to `dropcache.conf` and starts or restarts the script. **Stop** stops it, and the notification stays so you can start it again. **Cancel** (or B) changes nothing and only notes in `dropcache_status.txt` whether the script is running. The **Basic / Plus** switch sets how it runs, and **Autostart** next to it whether it starts after a reboot. At the top, next to the version, **Check for updates** does what `dropcache_update.sh` does and then opens the menu again with the result. The menu remembers what you picked last time. After you tick an app you searched for, the whole list comes back, with the ticked apps on top (9.3). Nothing gets installed for it and no permission is asked.
- **Experimental**, next to Autostart, shows the newer parts of the script instead of the apps, each with a tick to switch it on or off (9.5). The ticked ones are on by default. **Apps** (or B) goes back, and Start or Update saves. The first two are `EARLY_ROOM` and `MORE_ZRAM`. The third is `HOLD_CACHE`, only shown if your handheld's low memory killer has the rule it is for. The last is Multi-gen LRU (`MGLRU`), off by default and only shown if your handheld's kernel has it and leaves it off.
- On a controller, **Start** is already selected when the menu opens, so just press A. The Start button does the same, B cancels, Y switches Basic / Plus and X switches Autostart. Pressing up at the top jumps to the buttons, and down at the bottom jumps back to the first app. The menu follows the system's dark mode.
- The notification doesn't need an app either. The menu program posts it as Android's own system user, and the script checks Android's event log to tell a tap from a swipe. It uses no CPU while it waits. If you don't want it, put `NOTIFY=off` in `dropcache.conf` (8.8).
- To skip the menu, put `WINDOW=off` in `dropcache.conf` (8.8). The start files then start right away with the apps and autostart you already saved. An app that starts the script itself can run `dropcache_ctl.sh start plus nowindow` in the folder it wants. Started by its path like that, the script uses that folder and never switches to another copy (9.4), so `AYNRAM_NEWEST=1` in front isn't needed any more, though it does no harm. Such a start leaves the folder unlocked unless `lock` is added, and `dropcache_ctl.sh unlock`, run as root, unlocks it.
- On firmware where Android refuses the menu its window, as on Android 15 and later (the Odin 3 and the Retroid Pocket Duo, for example), the menu is drawn on a layer of its own instead (9.3). It looks and works the same with the controller, the left stick and by touch, and the search bar gets a small keyboard of its own, because Android's keyboard needs a window. While it is open it reads the controller directly, so the game or app behind it doesn't get the presses. I tested it on my Thor Max with `MENU=layer` in `dropcache.conf`, which draws the menu that way where the window works too, and a Retroid Pocket Duo owner's report (Android 16) shows it working there ([report](research/data/report_rpduo_v93_1218.txt)). The Odin 3 refuses the window the same way, on the same platform as the Duo and with the older Android 15, so it should work there too. No Odin 3 report with 9.3 has come in yet. If the layer doesn't work either, the script starts without the menu and you get `dropcache_apps.txt` with the package names, for setting `APPS` by hand.
- Autostart follows the way you last started, with or without plus. After a reboot it starts right away, without the menu.
- The report is written to `dropcache_report.txt`: state, device, settings, why Android last closed the app, and the full log.
- From 9.4, a start from these files locks the folder. Its files and the folder then belong to root and can only be read, so no app can change, add or delete anything in it through the storage. `dropcache.conf` stays open for you to edit. `dropcache_uninstall.sh` unlocks the folder again. Why, and what the lock can't cover, is under Risks and limits below.
- `dropcache_body.sh`, `dropcache_ctl.sh`, `dropcache_tuning.sh` and `dropcache_picker.dex` are the script itself. Do not pick those.

</details>

<details>
<summary><a name="what-it-does"></a><b>What it does</b></summary>

This is what happens when a heavy game gets closed while loading, as far as the logs and the source of Android's low memory killer show (the notes are in [`research/`](research/)):

- Android keeps most spare RAM as file cache. That memory counts as "available", but it is not free.
- When a scene loads, the GPU wants a lot of memory within a few seconds. The kernel can't empty the cache that fast and stalls.
- The low memory killer (lmkd) takes the stall for "out of memory" and closes apps, the game included.
- The GPU can only take memory from one part of the RAM, the Normal zone. Qualcomm's power saving keeps 2 to 3 GB parked and, once memory is short, switches it back on in the Movable zone, where the GPU can't use it.

<p align="center"><img src="research/charts/loading_screen.svg" alt="At a loading screen 6.7 GB showed as available, 6.3 GB of it was file cache and 0.2 GB was free" width="100%"></p>

The script leaves the low memory killer alone on purpose, and I don't recommend changing it ([why](research/FINDINGS.md#why-the-low-memory-killer-is-left-alone)).

It can't make the kernel empty the cache any faster either, so it works on the first and the last of the four points above. It watches for the apps you tell it to (DroidDeck by default), and while one of them is open (a process Android only keeps cached in the background doesn't count):

- As soon as the app opens, it makes room for it, if less than 6 GB is available (9.5). The apps in the background are compressed and the file cache is dropped, before the game asks for its memory. The script closes nothing, but Android closes some of those apps itself while the game loads. Breath of the Wild in Eden, for example, takes 4 GB within a few seconds, about 15 seconds after it was started. If the kernel only starts to look for room then, everything stands still. The files the game reads before that pile up in the cache again, so once it starts to ask for its memory, the cache is dropped once more, one time per start.
- Every 3 seconds it looks at the free memory and the size of the file cache. If free memory is low and enough new cache has piled up to be worth it, it writes `1` to `/proc/sys/vm/drop_caches`. That only drops clean cache, meaning copies of files that are still on storage, so nothing is lost. While the game runs, the last 400 MB of cache stay, because dropping them frees next to nothing, and in my tests Android closed the game sooner without this (9.5). When free memory is really low it also empties the pools in which the drivers keep freed graphics memory, if they hold more than 128 MB, once a minute at most (9.5).
- Android compresses memory that is not in use, in a part of the RAM called zram. On the Thor that has space for 4 GB, and once it is full Android closes the game. When it is half full, the script adds a second one of the same size (9.5). It is only filled once Android's own is full. It is RAM as well, nothing is written to the storage, and it is taken away again after the game.
- On my Thor a game can be closed with RAM still left, if less than 200 MB is available when AYN's low memory killer gets to the home screen of the lower screen ([details](research/FINDINGS.md#the-200-mb-rule-on-the-thor)). So when less than 320 MB is available, the script has the kernel compress memory rather than drop file cache, which counts as available, until that moment has passed (9.5). In my tests the game was closed early less often with it, but I can't promise that it never happens. On a handheld without that rule the script leaves this alone ([details](research/FINDINGS.md#13-fitting-a-game-into-8-gb-95)).
- If it was started with plus, it gives that RAM to the GPU as soon as the app starts: parked RAM is switched on in the Normal zone, and RAM already on in the Movable zone is moved there, all but its lowest 128 MB block. In a test that takes memory the way the GPU does, the 2 GB that were parked added 2 GB to what it could take; switched on the old way, as Movable, they added nothing ([details](research/FINDINGS.md#8-gpu-memory-and-the-movable-zone-82)). If that RAM gets parked while the app stays open, plus runs once more after the handheld wakes up.
- Once the app is closed, plus gives the RAM back. In the Normal zone the kernel soon puts memory in it that can't be moved, and then Qualcomm's power saving can no longer park it during sleep. So within a minute after the app closes, the script asks the kernel to let go of what it can, mostly memory the GPU keeps in its own pools after a game, and puts the RAM back in the Movable zone. If the pools still hold more than 64 MB after that, they are emptied up to twice more, because one pass can leave a large part behind (8.7). Blocks the kernel won't give back yet are tried again every 5 minutes, with the pools emptied the same way first. If the script is stopped before that, after the app was closed, it gives the RAM back on its way out (9.0). If the app is still open, the RAM stays in the Normal zone until the script is started again.

The rest of the time it sleeps. Every 3 seconds it looks at two numbers of the kernel, and only if something was started, or after 30 seconds, it looks for your apps (9.5).

<p align="center"><img src="research/charts/gain_v95.svg" alt="With 9.5 everything stood still for half as long in Breath of the Wild, and about 600 MB more RAM could be used before Android closed the game" width="100%"></p>

I measured 9.5 on my Thor Max with its RAM cut down to that of a Thor Base, always with the same save of Breath of the Wild in Eden and with Link standing still. From the start of the game until one minute after loading, the whole device stood still for memory for 3.8 to 4.1 seconds without the script, 2.4 to 3.8 with 9.4 and 1.8 to 2.3 with 9.5, in 8, 8 and 9 runs. Then I took RAM away until Android closed the game. That took 2.2 to 2.3 GB without the script, 1.7 to 2.3 with 9.4 and 2.7 to 3.0 with 9.5. The frame rate was the same. My CPU was capped at 1.0 to 1.1 GHz in all of this, about a third of what the Thor can do. At normal speed the stalls should be shorter, but I have not measured that ([details](research/FINDINGS.md#13-fitting-a-game-into-8-gb-95)).

</details>

<details>
<summary><b>What has been tested</b></summary>

For 9.5 I ran 231 tests that count, on three days. 200 of them were Breath of the Wild in Eden with the RAM of a Thor Base, and 31 were UNBEATABLE in DroidDeck with the RAM of a 12 GB Thor. Some ran without the script, some with 9.4, and the rest with more than 30 different settings, to see what helps and what doesn't. In this chart every dot is one run.

<p align="center"><img src="research/charts/runs_v95.svg" alt="Breath of the Wild on 8 GB, 8 or 9 runs each without the script, with 9.4 and with 9.5: 4.0, 2.8 and 2.0 seconds of stall" width="100%"></p>

Every run that counts is listed, the ones that ended badly too ([day one](research/data/botw_8gb_1223.txt), [day two](research/data/botw_8gb_1224.txt), [day three](research/data/botw_8gb_1225.txt), [UNBEATABLE](research/data/unbeatable_12gb.txt)). How it was measured, what did not work and the other charts are in [research/FINDINGS.md](research/FINDINGS.md#13-fitting-a-game-into-8-gb-95).

I test every version on my own AYN Thor Max (16 GB, Android 13, firmware `Thor_V1.0.0.492` since 9.2, `Thor_V1.0.0.377` before). I logged 171 minutes of UNBEATABLE through DroidDeck there on two days, with plus on (in the Movable zone, as up to 8.1), and Android did not close it once. Without the script the same game kept getting closed on loading screens. Installing, restarting, stopping, the report, autostart across a reboot, the menu and the notification were checked on that device too. So were the lock, the installed copy and the check of other copies in 9.4, with a test app that asks for no permission.

<p align="center"><img src="research/charts/session_1128_v7.svg" alt="A 108 minute session: memory in use climbs to 14.5 of 16 GB while the script keeps the file cache small, nothing is closed" width="100%"></p>

This is the longest of those sessions, 108 minutes. The game and the system climb to 14.5 of the 16 GB while the script keeps cutting the file cache back, and nothing gets closed. The dashed line is where the same game used to get closed without the script: at about 11 GB in use, as read off the RAM display in AYN's own panel. More sessions are charted in [research/FINDINGS.md](research/FINDINGS.md).

Many people have downloaded and used it since the first release, and their reports shaped most of the versions. A 12 GB Thor Pro owner tested it with Eden and found the bug that 8.4 fixes, and another user reported a 12 GB model working with 8.2 and 8.3. A Thor Max owner's report after heavy Switch emulation led to the fix in 8.7. The first reports from a Thor Base (8 GB) came in with 9.0 ([first](research/data/report_base_v90_1212.txt), [after a reboot](research/data/report_base_v90_1212b.txt)). All 64 blocks of its RAM were on in the Normal zone, before and after a reboot, and there was no Movable zone at all, so the Base has no parked RAM and plus has nothing to switch on. With Eden, Super Mario Bros. Wonder kept going, but Mario Kart 8 was closed every time. Eden used about 4.2 GB there, on a device with about 7 GB for everything, and near the end each drop found only about 100 MB of cache left to free. The Base also kept about 550 MB of freed graphics memory in the GPU's pools, about 7% of its RAM. Its limits are still the scaled-down numbers. A second Thor Base owner played with Peanuts Native on 9.2 ([report](research/data/report_base_v92_1218.txt)). The script found its game process, cleared the cache six times in an 11 minute session as free memory went down to 78 MB, and nothing was closed for low memory. On an Odin 3 (16 GB, Android 15) users' reports show the script running and dropping the cache, but Android refuses the start window there, so 8.6 starts without it. 9.3 draws the menu on a layer there instead, as on the Retroid Pocket Duo, where it works. Right after a reboot it showed no parked RAM and no Movable zone either, so plus had nothing to switch on. Whether that stays so after it sleeps has not been checked yet. Whether the limits fit the Odin 3 is not known yet. A report from an Odin 2 Portal (8 GB) with 9.0 shows the script dropping the cache while Dolphin was open ([report](research/data/report_odin2portal_v90_1214.txt)). All of its RAM was on in the Normal zone too, so plus had nothing to switch on. No reports from other AYN models have come in yet. Plus in the Normal zone (new in 8.2) has been checked on the Thor Max, where it switched 3 GB on for the GPU, measured with a synthetic GPU-like load, and played in one short session of UNBEATABLE (about 8 minutes, the first start included). Nothing was closed, and the RAM moved to Normal was in use. Giving it back (new in 8.3) was checked on the Thor Max too. About 30 seconds after DroidDeck was closed, 22 of the 24 blocks went back to Movable. A test script run after a game got the same 22, against 3 without freeing memory first. One user's Thor Max got only 2 of 24 back after heavy Switch emulation. There about 560 MB sat in the GPU's pools and another 340 MB of graphics memory was still held by something. On my Thor Max the pools filled up just as much without any game (635 MB, and 1.1 GB after a few minutes of normal use). One pass of emptying them once left 369 MB behind, and a second pass emptied them, which is why 8.7 repeats it. The graphics memory still in use there, about 260 to 290 MB, was held by the screen services, the launcher and the system UI. That part can't be freed while the screen is on. With plus on and the 3 GB in the Normal zone, the same Thor Max still went to sleep normally with the lid closed (8.7 test, not charging). While it charges, its fan keeps running anyway.

<p align="center"><img src="research/charts/normal_zone_v82.svg" alt="In a game the Normal zone, the RAM the GPU can use, is 13.9 GB with plus instead of 10.9 GB, and more than 10.9 GB of it was in use" width="100%"></p>

<p align="center"><img src="research/charts/restore_v83.svg" alt="After DroidDeck was closed 22 of the 24 blocks went back to Movable, where the driver can park them again; with 8.2 only 1.38 GB was in Movable" width="100%"></p>

Retroid handhelds have the same Run script as Root option (Settings → Handheld Settings → Advanced), for example the Pocket 5, Pocket Flip 2 and Pocket 6. The only report so far is from a Pocket Duo (8 GB) with 9.3 ([report](research/data/report_rpduo_v93_1218.txt)). The menu worked there and the script started, but no game was played in it. All of its RAM was on in the Normal zone, so plus has nothing to switch on there. The script should start on the other models too, but nobody has sent a report from one yet. Parked RAM (plus) and autostart may not exist on that firmware, and whether the limits fit is something only a report from such a device can tell. If you try it, please run `dropcache_report.sh` and attach `dropcache_report.txt` to an [issue](https://github.com/asa07-salihg/AynRamScript/issues), even if everything works.

</details>

<details>
<summary><b>Status and log</b></summary>

`dropcache_status.txt` is rewritten every time you run one of the files above: one line with the state, then the last 25 log lines. `dropcache_report.txt` has the whole log.

| Log line | Meaning |
|---|---|
| `start v8.7 16gb plus=1 zone=normal restore=1 uid=0 ...` | Started, as root, with plus, putting parked RAM in the Normal zone and giving it back after the app closes. The second word is the package. |
| `ram ... limits 16gb high ... apps ...` | RAM found, the limits in use (kB) and the apps watched. |
| `note: ...` | Something to act on, such as a package that does not match the device's RAM. |
| `lmkd line ...` | The free-memory level under which the low memory killer may close apps on this device. Measured only. |
| `<app> started (pid N): onlined N blocks as Normal ..., moved K from Movable to Normal ...` | What plus did, 128 MB per block: parked RAM switched on, and RAM moved from Movable to Normal. `<app>` is the process name, so a game in a second process shows up as `package:game` (9.1). The same line starting with `back after N s` is plus running again after sleep. |
| `closed (notification swiped away)` | The notification was swiped away, so the script closed (8.8). |
| `update: 9.1 -> 9.2 (16gb package)` | `dropcache_update.sh` put the new version in the folder (9.1). When it can't, `update failed: ...` says why, and nothing was changed. |
| `another copy holds the lock (pid N), this one stops` | Two copies were started at the same moment. Only the one named in the lock keeps running (8.9). |
| `<app> closed: put N blocks back in Movable (K refused), graphics pools A -> B MB` | The RAM given back after the app closed, and how much freed GPU memory the kernel held in its pools before and after it was asked to let go. `retry: put N more ...` means refused blocks came back later. The same line starting with `stopped:` is the RAM given back because the script was stopped first (9.0). |
| `stopped while <app> is open: the RAM stays in Normal until the next start` | The script was stopped during a game, so the RAM plus moved was left where the game uses it (9.0). |
| `hb free ... filecache ... psi_full10 ...` | Once a minute: free memory, file cache, memory pressure, the freed graphics memory kept in the GPU's pools, and two more measurements. |
| `drop(cache)`, `drop(low)`, `drop(floor)`, `drop(start)` | The cache was dropped, by which rule, and what that freed. `drop(start)` is the one when the game starts to ask for its memory (9.5). `pools` is the freed graphics memory in the drivers' pools at that moment. Since 9.5 it counts the pools of the GPU driver too, so the number can be higher than before. `(emptied)` behind it means that this drop emptied them too, and `drop(pools)` that only they were emptied (9.5). |
| `room for the game: free A -> B ... N background apps` | What was done when the app opened, and how much RAM is free after it (9.5). |
| `MGLRU on`, `MGLRU off` | The kernel uses Multi-gen LRU while the app is open, and its own setting again after that (9.5). |
| `file cache held: available A free B`, `file cache held N times in all` | Little RAM was available, so the kernel was told to keep the file cache and compress memory instead (9.5). |
| `the low memory killer got to the home screen with N MB available` | AYN's low memory killer looked at the home screen of the lower screen. With more than 200 MB it leaves it alone (9.5). |
| `second zram on: N MB`, `second zram off` | More room for compressed memory was added, and taken away after the game (9.5). |

</details>

<details>
<summary><b>Settings</b></summary>

`dropcache.conf` in the same folder holds the settings. The first start makes it, as a copy of `dropcache.conf.example`. If it isn't there, copy that file yourself. Remove the `#` in front of the line you want and start again with `dropcache_run_plus.sh` or `dropcache_run_basic.sh`. Put the `#` back, or take the line out, to go back to the default. It is the one file in the locked folder that stays open for you (9.4).

- `APPS` lists the apps to watch by package name, separated by commas. The default is DroidDeck (`com.droiddeck.launcher`). Users run it with emulators such as Eden and with other frontends too. Any app that runs your games goes here the same way, and the menu writes this line for you. Some apps run the game in a second process, like `dev.nxnative.android.peanuts:game` for Peanuts Native. The script finds those by itself, so the package name is enough (9.1).
- `AUTOSTART=on` or `off`: start by itself after every reboot. The menu writes this line too.
- `HIGH_MB`, `CAP_MB`, `LOW_MB`, `LOW_NEW_MB`, `FLOOR_MB`, `FLOOR_NEW_MB` override single limits.
- `FAST_POLL=1` and `REREAD_MB=128` switch on two optional refinements that have only had one short session on a device.
- `EARLY_ROOM=off` leaves out making room when the app opens, `MORE_ZRAM=off` the second zram, and `HOLD_CACHE=off` holding the file cache. `MGLRU=on` switches the kernel to Multi-gen LRU while a watched app is open. All four are under Experimental in the menu too (9.5).
- `KEEP_MB` is how much file cache stays while the game runs, 400 unless you change it (9.5).
- `PLUS_ZONE=movable` makes plus work as up to 8.1: parked RAM is switched on in the Movable zone, which the GPU can't use, and nothing is moved.
- `PLUS_RESTORE=0` keeps the RAM in the Normal zone after the app closes, until a reboot, as in 8.2.

The file is read as plain `KEY=VALUE` lines and is never run as a script. A line the script does not understand is skipped and named in the log. Apps can change it like any file on the storage, which is why no setting in it can unlock the folder.

</details>

<details>
<summary><b>Troubleshooting</b></summary>

| Problem | What to do |
|---|---|
| No `dropcache_status.txt` appears | The folder is on the SD card or inside `Android` (put it at `Download/AYNRAMSCRIPT`), or one of the files that are the script itself was picked. |
| Status says `start failed: could not copy the script` | The folder is incomplete. Unpack the zip again. |
| You can't change, add or delete files in the folder, or `adb push` can't write into it | The script locked it (9.4). Pick `dropcache_uninstall.sh` to unlock it. `dropcache.conf` stays open anyway. |
| Log says `not using the copy in ...` | Another copy of the script on the storage isn't the official release, or couldn't be checked because there was no Wi-Fi or GitHub gave an error. The line says which. The installed version keeps running, and a copy that couldn't be checked is looked at again at the next start. Delete it if you don't know where it came from. |
| Log says `folder not locked: its files are not the installed ones` | Something in the script's folder was changed or didn't unpack right (9.5). The installed version keeps running. Unpack the zip there again and start once more. |
| Log says `note: these limits are for ...` | The package does not match the device's RAM. Take the one it names, or auto. |
| Stutter | After a drop the game reads some files again, which can be felt. Compare with a session after `dropcache_stop.sh`. |
| The game still closed | Run `dropcache_report.sh` right after and attach `dropcache_report.txt` to an issue. Since 8.7 the report shows who closed it (Android's kill log), so do it before the next game. |
| A script file was edited on Windows and no longer runs | It was saved with Windows line endings. Unpack the zip again. `dropcache.conf` is fine either way. |

</details>

<details>
<summary><b>Risks and limits</b></summary>

- This is experimental. In more than 200 test runs for 9.5 my Thor never crashed or restarted during a game, and the script does not change Android's low memory killer or its settings. My own long tests were on a Thor Max with DroidDeck and UNBEATABLE. Users run it on other Thor models and with other apps, but every device and game can behave a little differently.
- While a big game loads, Android may close apps you left in the background, more of them than without the script (9.5). In my tests the apps you can see on either screen stayed open. I have not tried it with music or a voice chat in the background.
- You may notice small stutters. After a drop the game has to read some files from storage again. A few were felt in one test session.
- Plus moves RAM between zones with the same kernel operations Qualcomm's driver uses, 128 MB at a time. It caused no problems in testing. How the kernel reacts if the hardware ever fails to switch RAM on is not known.
- Moving RAM that is in use makes the kernel copy what is in it first. At an app start that took half a second per GB in testing. A block the kernel refuses to move stays where it is.
- RAM that can't be given back after the app closes stays in the Normal zone, and while it is there the power saving can't park it during sleep. A reboot puts everything back. One page the kernel keeps for itself is enough to hold a whole 128 MB block there, and the kernel puts such pages in any free RAM of the Normal zone. In my tests on the Thor Max, 23 of 24 blocks stayed after a game that really used up the RAM (UNBEATABLE through DroidDeck), and 5 of 31 after DroidDeck updated its Proton files. After a lighter game and after a 7 GB test load everything went back. With the blocks stuck, the battery went down at most about 1% more during sleep, and that may as well have been Wi-Fi or a background app.
- Giving the RAM back empties the whole file cache once, not only the part the game used, so the next app may load a little slower the first time.
- A game that needs more memory than the device has will still be closed.
- Autostart adds one line to `/data/boot_start.sh`, a file AYN's firmware runs at boot. That was confirmed on Thor firmware `Thor_V1.0.0.377` and `Thor_V1.0.0.492`, and it still started the script after the update from one to the other. Other firmware, Retroid's included, may not have that hook.
- Run script as Root runs whatever file you pick with full rights, so only run files from this repository's Releases.
- On my Thor Max (firmware `Thor_V1.0.0.492`), a test app that asked for no permission could change files in a folder of this script and put new files with any date into Download ([the tests](research/FINDINGS.md#12-who-can-change-the-scripts-files-94)). Run script as Root runs the start files as root. That's why 9.4 runs its own copy from `/data/local/tmp`, where apps can't write, uses another copy from the storage only if it matches the official release, and locks its folder. With the folder locked, the test app couldn't change anything in it through the storage. But the same app, still without any permission, could also have the firmware's root service run a command as root for it. So on the Thor an app doesn't need this script's files to do anything as root, and no script can change that. Only install apps you trust. Before the first start, and in a folder that isn't locked, the files can still be changed. The lock was only tested on the Thor. Where it can't be set, the log says so and the script runs as before.

</details>

<details>
<summary><b>For developers</b></summary>

```
16gb/ 12gb/ 8gb/ auto/    the packages, each with an AYNRAMSCRIPT folder ready to copy to the device
tests/                    behaviour tests for all packages
research/                 real logs, charts and what they showed, a reading of lmkd's source, a memory model, a virtual machine test
tools/                    sync_packages.sh, make_release.sh, build_picker.sh with picker/ (the source of the menu and the notification)
.github/                  the release workflow, the notes of every release, and the issue forms
```

| File in a package | Role |
|---|---|
| `dropcache_body.sh` | The background script: reads memory, decides, drops. Start reading here. |
| `dropcache_tuning.sh` | Every number the script decides with. The one file that differs between the packages. |
| `dropcache_ctl.sh` | Install, start, stop, report, app list, autostart, the lock, uninstall, update. Never touches memory. |
| `dropcache_picker.dex` | The menu, the notification and the unzip of an update, built from `tools/picker/Picker.kt`, `Layer.kt`, `Status.kt` and `Unzip.kt` (Kotlin). `dropcache_ctl.sh` runs it as root with `app_process`, so it is not installed as an app. |
| the other `dropcache_*.sh` | The files the user picks: one command line each, calling `dropcache_ctl.sh`. |

Run script as Root sends a file to AYN's root service one line at a time. Variables and the working directory do not carry over to the next line, and lines of 256 characters or more did not run correctly in testing. That is why each of those files is a single short line. From 9.4 that line runs the installed copy in `/data/local/tmp` and only looks for the folder when nothing is installed, which makes it up to 199 characters long. That ran fine on the Thor. While the folder is locked, `adb push` can't write into it, so pick `dropcache_uninstall.sh` before pushing a new copy.

The tests run the real scripts under mksh, the shell Android uses, and play time and memory to them. They need Python 3 and mksh:

```
python3 tests/test_dropcache.py
```

Edit shared files in `16gb/`, run `sh tools/sync_packages.sh`, then the tests. `sh tools/make_release.sh` builds the four zips and puts `dropcache_files.txt` in each, the sha256 of every file, which the update checks. To release, add the notes as `.github/release-notes/<version>.md`, commit, and push a tag with the version (for example `git tag 8.9` and `git push origin 8.9`). The Release workflow then runs the tests, builds the zips and publishes the release with those notes. A later change to a notes file updates the text of that release on GitHub. After a change to the menu or the notification, `ANDROID_HOME=/path/to/sdk KOTLIN_HOME=/path/to/kotlinc sh tools/build_picker.sh` builds `dropcache_picker.dex` again. It needs a JDK, the Kotlin compiler, and the Android SDK's build-tools and a platform.

</details>

## Support

If the script saved you a few loading screens, you can buy me a coffee.

<a href="https://buymeacoffee.com/asa07salihg"><img src="https://img.shields.io/badge/Buy%20me%20a%20coffee-ffdd00?style=for-the-badge&logo=buymeacoffee&logoColor=black" alt="Buy me a coffee"></a>

## Credits and licence

Copyright (C) 2026 asa07-salihg and contributors. AynRamScript is licensed under [GPL-3.0](LICENSE), without warranty. Versions up to 9.0 were released under MIT. The lmkd source in `research/lmkd/source` is AOSP code and keeps its own Apache 2.0 licence. AYN, Thor, Odin, Retroid, Qualcomm and Snapdragon belong to their owners.

- [@reddraggone9](https://github.com/reddraggone9) found that AYN's root service runs `/data/boot_start.sh` at boot, which autostart uses.
- [u/Proud-Signal-4600](https://www.reddit.com/user/Proud-Signal-4600/) tested 8.3 on a 12 GB Thor Pro and found that cached app processes counted as open, which 8.4 fixes.
- [@Juanmote](https://github.com/Juanmote) sent the first reports from a Thor Base (8 GB), which showed that the Base has no parked RAM.
- [@fleshandb0nes](https://github.com/fleshandb0nes) sent the first report from an Odin 2 Portal, which showed that games running in a second process, as in Peanuts Native, were not seen. 9.1 fixes this.
- [u/ocxtitan](https://www.reddit.com/user/ocxtitan/) and [u/ThaBalla79](https://www.reddit.com/user/ThaBalla79/) gave the idea for the start menu in 8.5.
- Memory offlining on Qualcomm devices is described in Sudarshan Rajagopalan's talk [Dynamic DDR Memory Offlining](https://lpc.events/event/17/contributions/1433/) at the Linux Plumbers Conference 2023.
- `drop_caches` is documented in the [Linux kernel documentation](https://docs.kernel.org/admin-guide/sysctl/vm.html#drop-caches), lmkd in the [Android documentation](https://source.android.com/docs/core/perf/lmkd).
- The lmkd source under `research/lmkd/source` is the Android Open Source Project's daemon with Qualcomm's changes (Apache-2.0), taken from the [AOSPA mirror](https://github.com/AOSPA/android_system_memory_lmkd).
- The tests use [mksh](http://www.mirbsd.org/mksh.htm), the shell Android ships as `sh`.
