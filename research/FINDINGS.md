# What the real logs showed

Everything here is counted from logs the script wrote on an AYN Thor Max (16 GB) while
the game UNBEATABLE was played. The numbers come from `analyze_logs.py`:

```
python3 research/analyze_logs.py research/data/real_v7plus_1107.txt research/data/real_v72_1201.txt
```

| Log | Script | Play time | Drops |
|---|---|---|---|
| `data/real_v7plus_1107.txt` (2026-11-28) | version 7, plus | 108 min | 127 (71 per hour) |
| `data/real_v72_1201.txt` (2026-12-01) | version 7.2, plus | 63 min over 5 app starts | 38 (36 per hour) |

Android closed the app for low memory in neither. On 12-01 the exit records show one
`LOW_MEMORY` at 19:11:59, before the script was started at 19:22:36, and only user force
stops after that.

## The sessions as charts

Drawn by `make_charts.py` straight from the three logs, with the minutes since the first
line of each log along the bottom. "In use" is everything that is neither free nor file
cache. The charts count a GB as 1000^3 bytes, so the device has 16.0.

The dashed line is not from a log. Without the script the game was closed when the RAM
display in AYN's own panel showed about 11 GB in use. That was read by eye on the device,
and the panel may not count "in use" exactly the way these charts do.

![28 November, version 7 with plus](charts/session_1128_v7.svg)

![1 December, version 7.2 with plus](charts/session_1201_v72.svg)

![1 December, version 8.0 with plus and both options on](charts/session_1201_v80.svg)

The gaps on 1 December are the times the app was closed. The 13 minute log of version 1
(`data/real_v1_0741.txt`) only has one line per drop and is not charted.

## 1. The 7.2 rules do on the device what the replay predicted

7.2 changed when the "low" and "floor" rules fire: only when enough new cache has built up
to be worth dropping. That had been checked by replaying the 11-28 log. The 12-01 log is
the first real session with those rules:

| | version 7 (11-28) | version 7.2 (12-01) |
|---|---|---|
| Drops per hour | 71 | 36 |
| Drops that freed under 128 MB | 87 of 127 (69 %) | 7 of 38 (18 %) |
| Share of all freed cache that came from those small drops | 7 % | 1 % |
| Highest memory pressure (PSI full, 10 s average) | 0.36 % | 0.55 % |
| Longest stall within one minute | 86 ms | 83 ms |

Half the drops, and what went away was the part that freed almost nothing. Pressure stayed
in the same range.

Two more things held in both logs: the script's estimate of "new cache" matched what a
drop then freed (median error 0 and 24 MB), and a drop always left 1.2 to 1.7 GB of cache
behind, which is program code in use.

## 2. The script sometimes reacted late

Drops that happened when free memory was already under the 384 MB floor although more than
256 MB of droppable cache was there:

- 11-28: 13 times in 108 min
- 12-01: 4 times in 63 min, at 19:26:46, 19:41:25, 19:46:06 and 19:46:24

The clearest one is 19:41:25. A minute earlier free memory was 673 MB with 122 MB of new
cache, just under the 128 MB the "low" rule asks for. When the script looked again, free
memory was at **70 MB** and 605 MB of new cache had appeared. All of that happened between
two checks, which were 3 seconds apart.

**Option in 8.0:** with `FAST_POLL=1` the script checks every second, instead of every 3,
while free memory is under the "low" limit. The rules themselves are the same; they are
just asked more often when it matters. It is off by default (section 6).

## 3. The same files were dropped again and again

12-01, 19:43:00 to 19:44:53, free memory around 350 MB:

| Time | Cache before | Cache after | Freed |
|---|---|---|---|
| 19:43:00 | 1411 MB | 1352 MB | 58 MB |
| 19:43:30 | 1420 MB | 1353 MB | 67 MB |
| 19:44:04 | 1419 MB | 1353 MB | 66 MB |
| 19:44:53 | 1419 MB | 1354 MB | 65 MB |

Each drop frees about 66 MB, and half a minute later the cache is back at exactly the same
level. Those are files the game is using: it reads them in again, the script drops them
again. Free memory gained nothing from it (382, 346, 345, 211 MB before the drops), and
every round cost a read from storage. In the 11-28 log, under the version 7 rules, this
pattern accounts for 63 of the 127 drops.

**Option in 8.0:** with `REREAD_MB=128`, when a drop freed less than 128 MB and the cache
then climbs back to where it was, those files are counted as kept and do not trigger
another drop. It is off by default (section 6). New
cache on top of them is dropped as before, and so is everything when the 2-minute fallback
of the "floor" rule comes up.

## 4. What was left alone

**The six limits.** There is nothing in the logs to tune them against. The script was never
running when Android closed the game, so no value can be shown to be safer than another;
only wasted drops and late reactions can be counted, and sections 2 and 3 deal with those.
Four of them have 171 minutes of play behind them and the two "new cache" amounts have
63. Replacing them with numbers that have none would not be an improvement.

**Dropping the old cache when the app starts.** The first drop after an app start is the
largest one, 1.7 to 5.2 GB, because it removes the cache from before the game. It comes in
the middle of loading. Pressure at that drop was 0.14 % once and 0.00 % five times, so the
logs do not show that this hurts. Not changed.

## 5. As shipped, 8.0 decides like 7.2

Both options are off in `dropcache_tuning.sh` (`FAST_POLL=3`, `REREAD_KB=0`).
`compare_72.py` runs simulated sessions through 7.2 (`data/dropcache_body_v7.2.sh`) and through 8.0 as
shipped: 8 of 8 sessions gave the same drops, line for line.

The simulation in this folder cannot judge the two options. Its sessions do not contain
the re-read pattern or bursts shorter than a check, so it shows no difference with them on.
What speaks for them is sections 2 and 3, and the behaviour tests that rebuild both
situations (`tests/test_dropcache.py`, tests F1, F2, R1, R2). Their only time on a device
is the session in section 6.

## 6. The first session with 8.0

`data/real_v80_1201.txt`: 2026-12-01, 23:00 to 23:15, the 16gb package with plus and with
both options on. 15 minutes
from a cold start of the game, 12 drops, no kill (the exit record is a user force stop).

- The session is too short and too loading-heavy to compare its drops per hour with the
  earlier logs.
- The re-read pattern of section 3 did not come up, so that option was not exercised.
- Twice a drop was followed by another one 4 to 5 seconds later (23:09:39 and 23:09:43,
  23:14:15 and 23:14:20). The second pair has the highest pressure of the session
  (0.36 % and 0.24 %). The 7.2 logs have the same pairs, 3 seconds apart.
- The highest stall, 94 ms in a minute, came at 23:02, before the first drop, with more
  than 3 GB free.

Stutter was noticeable in places and, rarely, small graphical glitches. The log
cannot say where they came from. What a cache drop can cause is stutter: files the game
still uses are thrown away with the rest and have to be read again, and between one
drop and the next in this session 80 to 500 MB of cache came back. A drop cannot corrupt what
is drawn; at most something shows up late. Whether 7.2 felt the same was not noted at the
time, so it is not known whether 8.0's faster checks changed anything here.

No second session could be played to compare, so the two options were taken out of the
defaults: what ships is what was played for 171 minutes. They stay available in
`dropcache.conf`, and the script now logs the storage pressure (`io_some10`) once a minute,
so that a later comparison has something to look at.

## 7. lmkd's own line, measured

Reading lmkd's source ([lmkd/ANALYSIS.md](lmkd/ANALYSIS.md)) shows that the kill seen on
the Thor needs two things at once: 70 ms of stall, and free memory under a line that the
vendor's settings and the kernel's watermarks define. On the Thor that line is 417 MB
([lmkd/device-thor-max.md](lmkd/device-thor-max.md)), and during loading it is compared
with the free memory outside the Movable zone, not with all free memory.

Against that, the logs say:

- The "floor" limit, 384 MB, is just under the line. The script's most eager rule starts
  when the watermark condition is already met.
- Free memory was under 417 MB for minutes at a time in every session (for example 23:11
  to 23:14 in the 8.0 session, 19:43 to 19:46 and 19:54 to 19:56 on 12-01) and nothing was
  killed. In those minutes the stall stayed at 33 ms per minute or less. With a small cache the
  second condition alone does not kill.

So the stall is what decides, and keeping the cache small is what keeps it short. That is
an argument for the script as it is, and not yet one for other limits.

The script never measured the free memory outside the Movable zone. The final 8.0 build
does, and its first two status lines on the device, with a game starting, read:

| Time | `MemFree` | Free outside Movable | lmkd's line with plus |
|---|---|---|---|
| 23:36:40 | 4.8 GB | 1.0 GB | 792 MB |
| 23:37:40 | 4.5 GB | 668 MB | 792 MB |

With 4.5 GB free the script does nothing, since none of its rules apply above 2.5 GB. Yet
the part of that memory lmkd counts during a GPU burst is already under its line. It fits
the one observation the cache did not explain: the highest stall of all logs, 94 ms in a
minute, at 23:02 with more than 3 GB free and before the first drop.

Two lines are not a basis for new limits, but they point at the next thing to try: apply
the rules to the free memory outside the Movable zone instead of `MemFree`. That would
make the script act earlier at the start of a session. It is not in 8.0 because it changes
when the script drops, and there was no session to try it in. The 12 and 8 GB packages
should be looked at when one report from such a device shows its line.

## 8. GPU memory and the Movable zone (8.2)

The first report from a 12 GB Thor Pro (not published here) showed the case section 7
pointed at. When Bloodborne was closed, the free memory outside the Movable zone was
40 to 90 MB while about 1 to 1.3 GB stood free in the Movable zone. On that device 4 GB
of the 11 GB is Movable. GPU memory cannot be placed there, so a third of the RAM was out
of reach for the GPU.

**How the RAM is laid out.** The kernel's boot line on the Thor Max has
`mem=12587761664B memhp_default_state=online movable_node`. The kernel starts with the
first 12004 MB; the mem-offline driver adds the last 4 GB (blocks 352 to 383, 128 MB each,
four 1 GB segments) afterwards, all switched on as Movable. With the screen off the
driver parks the segments 360-367, 368-375 and 376-383 (`data/zone_check_1206.txt` has
the layout with every block on). A parked block lists `Movable Normal` in `valid_zones`
(`data/normal_block_1206.txt`), so the kernel lets it come back as Normal.

**One block as Normal** (`ramload/normal_try.sh`, `data/normal_block_1206.txt`).
`echo online_kernel` to a parked block worked and the Normal zone grew by its 128 MB. The
driver then powered the whole 1 GB segment (its message names the segment's address) and
parked the others as usual when the screen went off, with no error. After a reboot the
block was Movable again.

**A load that takes memory like the GPU** (`ramload/`, `data/ramload_*_1206.txt`).
`ramload` takes memory from the dma-buf system heap in 64 MB steps, which, like GPU
memory, can only come from the Normal zone: in the check run Normal free fell by 64 MB a
step after the heap's own pool of about 128 MB, and Movable free did not move. Both runs
below started after a reboot with the same 2 GB parked and stop at 200 MB free in Normal:

| Parked 2 GB switched on as | Normal free at the start | Taken before stopping | Movable free meanwhile | Stall | Closed by Android |
|---|---|---|---|---|---|
| Movable (8.1) | 4694 MB | 4544 MB, stopped at the floor | about 3300 MB, untouched | 16 ms | 3 idle Play Store processes |
| Normal (8.2) | 6813 MB | 6016 MB, target reached, 880 MB left | about 1340 MB | 0 ms | none |

Switched on as Normal, the parked RAM added its full 2 GB to what GPU-like memory can use.
Switched on as Movable, it added nothing to it.

**In the model** (`plus_zone.py`, `results_plus_zone.txt`) the two make no difference with
the game the model is fitted to: its app data and file cache fill the Movable zone anyway,
so Normal is relieved either way. Normal comes out the same or slightly better, never
worse. The gain shows when the Movable zone stands partly empty while GPU memory runs
out, as in the 12 GB report and in the `ramload` runs.

So 8.2 switches parked blocks on as Normal and keeps `PLUS_ZONE=movable` for the old way.
On the Thor Max (`data/real_v82_1206.txt`), with the three segments parked and DroidDeck
then opened, it logged `onlined 24 blocks as Normal`: the Normal zone grew by 3072 MB,
the free memory outside Movable went from 4.8 to 7.9 GB, and lmkd's line fell from
805 MB to 503 MB, because with only 1 GB left in the Movable zone the protection term is
a quarter of what it was. Switched on as Movable, the same blocks had raised the line.
The report shows no error.
**Moving RAM that is already on** (`ramload/convert_try.sh`, `data/convert_segment_1206.txt`).
After a fresh boot all 4 GB are on as Movable, as in the 12 GB report, and switching parked
blocks on does nothing. Switching a block off makes the kernel move what is in it, after
which it can come back as Normal. Done for the segment 376-383 block by block, right after a
boot with nothing open: all 8 blocks moved, none refused, 0.01 to 0.04 s to switch each off,
0.49 s for the whole GB, and the Normal zone grew by 1024 MB. 8.2 does this at an app start
for every Movable block but the lowest 8, so both cases end the same way: 3 GB more in Normal,
1 GB left in Movable. In the model (`plus_zone.py ... on`) this cut closed games under the
heaviest loads from 5 to 0 of 40 and from 12 to 7 of 40; plus in the Movable zone does
nothing in that case.

**The driver parks Normal RAM too.** After that test the screen was locked for a minute. The
driver parked all three segments, the one just moved to Normal included, and later switched
one back on as Movable (same file). So right after the move, with nothing in it in use,
RAM in Normal is parked during sleep like the rest. Once it has been used that no longer
holds (section 9). A game that stays open through a real sleep could get that RAM back as Movable,
so 8.2 runs plus once more when it sees a gap in its own checks (the handheld was asleep):
the log line then starts with `back after`.

**With a game open** (`data/real_v82_locked_1206.txt`). After a fresh boot, plus moved
24 blocks from Movable to Normal, none refused, in the second DroidDeck started, and lmkd's
line fell from 805 to 503 MB. With DroidDeck still open the screen was then locked for two
minutes. The script's checks kept coming once a minute, so the handheld did not go to sleep,
and no block was parked: `offline_blocks 0` in every line, about 7.6 GB free in Normal the
whole time. The `back after` run therefore has nothing to do in this case. A 12 GB user's
report later showed it on a device: `back after 100 s` after the screen was locked, with
nothing parked to switch on.

**A first session in a game** (`data/real_v82_game_1206.txt`). UNBEATABLE through DroidDeck,
about 8 minutes from its first start after the move. While it loaded, the file cache reached
6.9 GB and the script dropped it three times. Once, free memory was down to 53 MB (52 MB in
Normal) before the drop came: more than 2.5 GB was taken between two checks 3 s apart, or a
check came late; the log can't tell which. The stall after it was 112 ms. Once loaded, about
2 GB stayed free, all of it in Normal, with no stall, and the 1 GB left in Movable was full.
At the end 11.4 GB of the 13.9 GB Normal zone was in use, more than the 10.9 GB it would
hold without the move. Nothing was closed. How much of that the GPU took, the report does
not show.

![6 December, 8.2 in a game: the Normal zone](charts/normal_zone_v82.svg)

To build `ramload` (from this folder):

```
pip install ziglang
python3 -m ziglang cc -target aarch64-linux-musl -static -O2 -s -o ramload/ramload ramload/ramload.c
```

## 9. Giving the RAM back (8.3)

Up to 8.2, the RAM plus moved to Normal stayed there until a reboot, and while it was there
Qualcomm's driver could not park it.

**What keeps it in Normal** (`ramload/revert_try.sh`, `data/revert_1207.txt`). The test
switches every Normal block above the Movable zone off and back on as Movable, at most 5 s
per block. The morning after the RAM had been moved (DroidDeck closed, the handheld asleep
overnight), 3 of the 24 blocks went back and 21 were refused within 0.03 s each, which is
the kernel finding memory in them it can't move. After 12 minutes of UNBEATABLE, with
everything closed and the screen locked for 12 minutes, it was again 3 of 24
(`data/real_v82_revert_1207.txt`). During that lock the driver parked nothing; earlier the
same morning, with all 4 GB in Movable, a 10 minute lock had it park all 24 blocks. So once
RAM in Normal has been used, it stays on during sleep.

**What lets it go.** Before the next try the kernel was asked to let go of what it can:
`echo 3 > drop_caches` (file cache and slab; it also runs every shrinker) and
`echo 1 > compact_memory`. That emptied the dma-buf page pools from 616 MB to 18 MB: the
game had handed its GPU memory back, but the pools kept it for reuse. Then 19 of the 21
blocks went back, 0.03 to 0.37 s each, so 22 of the 24 were in Movable again. The last 2
were refused on a second round as well. The freeing took 4.8 s. Of the pageblocks that left
the Normal zone with those 19 blocks, 440 of 608 were marked unmovable: when the kernel
runs out of room for memory it can't move, it takes the largest free stretch it finds, and
blocks that were just added are exactly that.

**In 8.3** plus does this by itself. One check (30 s) after the watched app closes, it frees,
compacts and puts the blocks back in Movable; while no app is open, refused blocks are tried
again every 5 minutes. The next app start moves them to Normal again. `PLUS_RESTORE=0` keeps
the 8.2 behaviour.

**On the device** (`data/real_v83_1207.txt`). After the test above had put 22 blocks back,
the driver switched 15 of them off within about 10 minutes (`offline_blocks` 10, then 15),
with DroidDeck open: the power saving works on them again. 8.3 was then started with
DroidDeck open and moved those 22 to Normal. DroidDeck was closed at 11:10:47; at 11:11:21
the script logged `put 22 blocks back in Movable (2 refused, they stay in Normal)`, the 2
being the ones that had stayed in Normal all morning, and lmkd's line went from 503 back to
785 MB. When DroidDeck was opened again, plus moved the 22 to Normal again. The driver only
cuts a segment's power once all 8 of its blocks are off; whether it does anything for a
segment with one block still on is not known, and the battery itself has not been
measured.

![7 December, 8.3: the blocks going back to Movable](charts/restore_v83.svg)

**Cached processes (8.4).** u/Proud-Signal-4600 tested 8.3 on a 12 GB Thor Pro with Eden as the watched
app: 24 of 24 blocks moved to Normal and 22 of 24 went back. But right after a reboot, with
nothing launched, Android had started a cached Eden process (`oom_score_adj` 999). 8.3 found
apps with `pidof` only, so it counted that process as open, moved 3 GB to Normal and never
gave it back; after Eden was force-stopped the RAM went back as it should. 8.4 skips any
process whose `oom_score_adj` is 900 or higher, Android's range for cached processes, both
when it looks for an app and every check while one is watched. A game left in the
background long enough to be cached counts as closed, and the RAM goes back.

## 10. What keeps a block in Normal (9.2)

`ramload/pfnowner.c` reads every page of the blocks it is given from `/proc/kpageflags` and
`/proc/kpagecgroup` and counts the pages that are neither free nor on the LRU lists. Those
are the pages a switch-off can't move. It also lists the processes that map them, device
mappings included, and the graphics buffers every process holds. It is built like `ramload`.

**After a game that used up the RAM** (`data/pfnowner_unbeatable_1216.txt`,
`data/report_unbeatable_v91_1216.txt`). UNBEATABLE through DroidDeck with 9.1, free memory in
Normal down to 285 MB. When DroidDeck closed, 1 block went back and 23 stayed, and none came
back in the next 15 minutes. In those 23 blocks 48,695 pages (190 MB) were the kernel's own,
none of them charged to a memory cgroup. 42,524 were parts of larger allocations (compound
pages), the rest slab (495), page tables (24), pages mapped by processes (2,589) and other
kernel memory (3,063). The system UI, Odin Settings and the file manager mapped GPU memory
(`/dev/kgsl-3d0`) in block 382. The graphics pools were empty by then.

**After a Proton update** (`data/pfnowner_proton_1216.txt`, `data/report_proton_v92_1216.txt`).
Firmware V1.0.0.492 with 9.2. DroidDeck downloaded and unpacked its Proton files, no game ran,
and free memory in Normal never went below 2.4 GB. When it closed, 26 of 31 blocks went back
and 5 stayed (362 and 364 to 367), all in the same 1 GB segment. Together they held 1,956
kernel pages (7.6 MB). Block 367 was held by a single slab page.

So a block doesn't need full RAM to get stuck. One page the kernel can't move is enough, and
the kernel puts such pages wherever Normal has free room. The longer the blocks stay in
Normal and the more the system does meanwhile, the more of them stay. Waiting doesn't help,
a reboot does.

**9.2 keeps only the lowest Movable block.** 8.2 to 9.1 left the lowest 8 blocks in Movable.
The way back only needs the lowest one, to know where the Movable zone starts, so 9.2 moves
the other 31. On the Thor Max (V1.0.0.492) all 31 moved with none refused, and lmkd's line
went from 847 to 413 MB, because with one block left in Movable the protection term fell
from 32,768 to 1,024 pages. The 7 extra blocks (353 to 359) went back every time.

**The driver and sleep** (`data/battest_movable_1216.txt`). In a 30 minute sleep with all
blocks given back, the driver kept the 1 GB it had parked earlier and parked nothing more.
It also switched the segment 352-359 off and on again within 7 seconds, so it does touch
the lowest segment too. The battery counter is too coarse to show what a stuck segment
costs. It started near full and changed once in those 30 minutes. In my own check with
blocks stuck, the battery went down at most about 1% more during sleep, which may as well
have been Wi-Fi or a background app.

To build `pfnowner` (from this folder):

```
python3 -m ziglang cc -target aarch64-linux-musl -static -O2 -s -o ramload/pfnowner ramload/pfnowner.c
```

## 11. The menu on Android 15 and later (9.3)

On the Odin 3 (Android 15) and the Retroid Pocket Duo (Android 16) Android refuses every
window type the menu tries, with `IllegalStateException: Unknown pid=... uid=0`
(`data/report_odin3_v86_1209.txt`). The window manager opens a session for each process that
adds a window, and there it looks the process up among the ones the activity manager started.
A process started with app_process is not among them, root or not. On the Thor (Android 13)
the window still works.

SurfaceFlinger itself lets a privileged caller put a layer of its own on a display. Root has
the permission it asks for. A probe on the Thor Max drew a box that way, above everything,
and read the controller and both touch screens from `/dev/input`, grabbed so the app behind
got none of it. 9.3 draws the menu's views on such a layer when no window type works. The
controller is read from `/dev/input` and named by its own key layout file
(`Vendor_2020_Product_0111.kl` on the Thor), and the left stick counts as the d-pad past half
way, as Android makes of it for an app. Touches come through a gesture monitor of the input
manager, the way the system UI watches for its gestures, and are taken from the app below as
they start. Views in no window keep what they post (a click after a touch, the frames of a
tick box) in a queue of their own, so the layer hands those queues to the main thread after
every input and frame. Android's keyboard needs a window, so the search bar gets a small
keyboard of the menu's own.

On the Retroid Pocket Duo (Android 16, `data/report_rpduo_v93_1218.txt`) the test build of
9.3 was refused all ten window types as before and then drew the menu on the layer. It named
the Retroid Pocket Controller by its own key layout file (25 buttons), read the stick,
grabbed the controller and got touches through the gesture monitor. The owner ticked his
apps in it and pressed Start, and the script started with them.

On the Thor, Run script as Root runs in the SELinux domain `pservice`, and the binder calls
between it and SurfaceFlinger are logged as denials with `permissive=1`. The Thor boots
permissive while Force SELinux in its settings is off, which is the default. The Duo report
shows the same: permissive, and the script in `pservice`. Whether the layer works with Force
SELinux on, or on firmware that enforces SELinux, is not known yet. From 9.3 the report
shows the SELinux mode and the domain the script runs in.

## 12. Who can change the script's files (9.4)

Run script as Root runs a file from the storage as root, and up to 9.3 the start files ran
the newest `dropcache_ctl.sh` they found there, which then switched to any copy with a
higher version. So whoever can put a file there, or change one, decides what runs as root.
On the Thor Max (firmware .492, Android 13) a test app that asked for no permission at all
(`storage/Main.java`) found out how much that is. The whole log is in `data/storage_1220.txt`.

- It put `.sh` files into a new folder in Download, through MediaStore and with a plain file
  write, and the names were kept (only `text/plain` got a `.txt` added). The search of the
  start files lists them.
- It set the date of its own file ten years ahead, so "the newest file" can be any file.
- It changed a file in a folder unpacked with Solid Explorer, and opened the start files of a
  folder pushed with adb for writing. A file adb made it could overwrite, replace and delete.

Why the firmware allows this (whether files made by Solid Explorer and by adb count as no
app's, for example) was not looked into. For the script it is enough that the files it runs
from are not safe from other apps.

The storage apps see (`/sdcard`) is served by Android's media service from
`/data/media/0`. Root can change owner and mode there, and the media service keeps to them.
With `research/storage/locktest.sh` the files of a test folder were given to root, 444, and
the folder 555. Then the test app could no longer write, add, delete or rename anything in
it, Solid Explorer's editor could not save a start file, and reading and running from the
folder still worked, Run script as Root included. It held after a reboot, and putting the
saved owners and modes back undid it.

9.4 is built on that:

- A start copies `dropcache_ctl.sh` to `/data/local/tmp` too, where apps cannot write, and
  the start files run that copy. They only search the storage while nothing is installed.
- The installed copy notes the sha256 of what it installed. It takes files from the storage
  again only if they are the official release. The release zip of that version is downloaded
  from GitHub and checked like an update, and every file of the copy has to be in it, byte for
  byte. Then the files from the zip are installed. Without a way to check, a copy is only
  taken when it is the only one left and its folder was the one deleted, as in an update by
  hand. Run by its path (another app, adb), it uses that folder and never switches.
- A start from the start files locks the folder as above. `dropcache.conf` stays open for
  the user. The script only reads values from it, so no setting in it can unlock the folder.
  The status, report and app list files are written by root through `/data/media/0`.
- A tap on the notification runs the installed copy, not the file in the folder.

On the Thor the 9.4 test build locked its folder, kept `dropcache.conf` editable, refused
the test app, and did not take a copy with a version that was never released, even with a
date in 2036. Uninstall put the folder back as it was.

Two things stay open. Before anything is installed, the start files still pick the newest copy
on the storage. And a folder that is not locked (after uninstall, on an SD card, started by
another app without `lock`) can be changed. The lock was only tried on the Thor.

A day later the same test app, still with no permission, asked the firmware's root service
(`PServerBinder`, which other apps on the Thor use to run commands as root) to run
`id`. It answered `uid=0(root) gid=0(root) groups=0(root) context=u:r:pservice:s0`. So on the
Thor any app can run any command as root without asking, and does not need this script's
files for it. The lock and the installed copy still keep the script's own files from being
changed through the storage, but on the Thor they are not a wall against an app that means
harm. No script can be.
