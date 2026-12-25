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

I tried it in the model for 9.5, 40 sessions each. With plus it changes next to nothing, because nearly all of the RAM is in Normal then. Without plus the
script dropped the cache about twice as often (19 times a session instead of 9, with spikes half as big again), and the game was closed 7 times instead of 5.
With spikes twice as big it was 23 instead of 22. So the rules still go by `MemFree`. What helps in the model is plus itself, with 0 instead of 5 and 4 instead of 22.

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

## 13. Fitting a game into 8 GB (9.5)

Measured on my Thor Max on 2026-12-23, 24 and 25.

### How it was measured

A program took 8064 MB away, so that 7191 MB were left, as much as a Thor Base has. The Movable
zone was empty and the watermarks were those of a Base. Eight apps were opened first and left in the background. Then Breath
of the Wild was started in Eden Nightly, always with the same save as the only one in its folder.
Nobody moved Link. Pictures after loading and one minute later show him on the same spot in
every run that counts. After that minute the RAM was taken away, 32 MB a second, until Android closed the game.

"Stall" is how long every task that wanted to run was waiting for memory (PSI `full`), from the start
of the game to the end of that minute. The CPU limit, the temperature, the swap and the save were
checked before every run, and the runs with and without the script took turns.

The CPU was capped at 1.0 to 1.1 GHz and the GPU at 680 MHz in all of it, the way I play. The Thor's fastest core can go to about three times that.
At normal speed the stalls should be shorter, but I have not measured that. On the third day the Thor lay on a table the whole time.

Every run that counts is in `data/botw_8gb_1223.txt`, `botw_8gb_1224.txt` and `botw_8gb_1225.txt`, the ones that ended badly too. The files also
say which runs are left out, and why. These are from the night to 25 December, one version after the other in turns.

| | Runs | Stall | RAM that could still be taken away | Closed early |
|---|---|---|---|---|
| No script | 8 | 3.8 to 4.1 s, 4.0 on average | 2304 to 2336 MB | none |
| 9.4 | 8 | 2.4 to 3.8 s, 2.8 on average | 2208 to 2368 MB | 3, after 2272, 1728 and 1920 MB |
| 9.5 | 9 | 1.8 to 2.3 s, 2.0 on average | 2752 to 3072 MB | none |

![Breath of the Wild on 8 GB, every run](charts/runs_v95.svg)

One dot is one run, and the line is the average. The frame rate was the same, 56, 56 and 57 frames a second (Eden shows each of its 30 frames twice). Up to the end of the minute
9.4 dropped the cache 18 times on average, and 9.5 10 times.

In more than 200 runs the Thor itself never crashed or restarted during a game. The script does not change Android's low memory
killer or its settings.

What the new parts do on their own is from the first day, when there was no `HOLD_CACHE` yet.

| 9.5 without `HOLD_CACHE` | Runs | Stall | RAM that could still be taken away | Closed early |
|---|---|---|---|---|
| as it is | 9 | 1.6 to 2.5 s, 2.1 on average | 2592 to 2944 MB | 2, after 1536 and 1440 MB |
| `EARLY_ROOM` and `MORE_ZRAM` off | 4 | 2.4 to 2.8 s, 2.6 on average | 2272 to 2304 MB | none |
| only `EARLY_ROOM` | 3 | 2.0 to 2.7 s, 2.3 on average | 2144 to 2304 MB | none |
| only `MORE_ZRAM` | 4 | 2.4 to 3.3 s, 2.8 on average | 2784 to 2912 MB | none |

So the 600 MB more come from the second zram. Making room early only clearly shortens the stall when the second zram
is there too.

In most runs the picture stands still once for 0.3 to 0.5 seconds, a minute or so after loading. That is Android
counting the game's memory (`am_pss` in the event log), which takes 370 to 430 ms with a game of 5.5 GB.
It does so with and without the script.

It is one game on one handheld. Two more runs with a second zram and without the script ended in Eden itself,
once in a crash while loading and once with a black screen. The second zram held nothing yet at that point, and it did not
happen again in the other runs with it, so I can't say that it has to do with it, or rule it out. Eden also stopped on a
black screen once with 9.4, which has no second zram.

### The moment that matters

About three quarters of the stall come from one moment. Eden asks for about 4 GB within 5 seconds, about 15 seconds after the
game was started in it. Before that nothing much happens. So the script now uses that time.
It puts the apps in the background (`oom_score_adj` 200 and more) into a memory group of their
own (`/dev/memcg`, cgroup v1), has the kernel empty that group, puts them back and drops
the cache and the pools. That took 5 to 6 seconds. 21 apps went from 1.2 GB to under 0.1 GB, and free memory from 1.8 to
4.2 GB. The stall at that moment went from about 3.0 to 1.5 seconds.

![Free memory and stall while the game starts](charts/moment_v95.svg)

One run each from the same night, the one closest to the average (`data/botw_moment_1225.txt`). Eden itself was open for half a minute
before the game was started in it, so the moment is at about 45 seconds here. With 9.5 more memory is free then.

The files the game reads while it starts pile up in the cache again, about 650 MB until it asks. So the script looks at the memory every
second after it made room, for ten minutes at most. Once free memory falls by 768 MB within two seconds, it drops the cache once more, if 512 MB
or more came since. That happens one time per start, about 3 seconds before the 4 GB are gone. In every run about 2.5 GB were free right before
that then, and 1.9 GB without it. The stall was 1.8 seconds on average in 4 runs with it and 1.9 in 7 runs without it, all on the second day (XP_1 to XP_4, XW_1 to XW_7). Two equal runs
differ by more than that, so I can't say that it shortens the stall. It did not cost anything either, with 3032 MB against 2967 MB that could be
taken away, and 9 drops against 10.

Would even more free memory help? I compared how much was free right before that moment with the stall that followed, in 76 runs of all versions.

| Free before the game asks | Runs | Stall while it asks |
|---|---|---|
| under 1.6 GB | 13 | 2.4 s |
| 1.6 to 2.0 GB | 11 | 1.7 s |
| 2.0 to 2.3 GB | 26 | 1.4 s |
| 2.3 to 2.7 GB | 18 | 1.2 s |
| over 2.7 GB | 8 | 1.2 s |

From about 2.3 GB on it gets no shorter, and 9.5 has about 2.5 GB. So clearing even more, or more often, is not worth it.

### Would looking more often help?

The script looks at the memory every 3 seconds while a game is open. I let the model of section 7 search for better numbers, for the time between two looks
and for all the limits together, with about 245000 sessions in all (`data/poll_model.txt`). Other limits alone gained little. The time between two looks was
the one that mattered. With heavy loads the game was closed in 27.8 % of 4049 new sessions with a look every 3 seconds, in 21.6 % with one every 2 seconds
and in 20.3 % with one every second. With loads as big as on my Thor the game was rarely closed with plus either way, 14 times in 7672 sessions with 3 seconds and
never with 2.

So I tried 2 seconds on the Thor. Before I looked at any result I wrote down what it had to reach, and it missed one of those numbers by a little, the room with
Breath of the Wild (2750 MB).

| Third day | Runs | Stall, on average | RAM that could still be taken away, on average | Drops |
|---|---|---|---|---|
| Breath of the Wild, every 3 seconds (9.5) | 9 | 2.00 s | 2912 MB | 10 |
| Breath of the Wild, every 2 seconds | 4 | 2.12 s | 2736 MB | 10 |
| UNBEATABLE, every 3 seconds (9.5) | 7 | 1.65 s | 3721 MB | |
| UNBEATABLE, every 2 seconds | 4 | 1.55 s | 3760 MB | |

The frame rate was the same, and no game was closed early. The differences are small enough to be chance. So 2 seconds is not worse as far as I can tell, but it
showed no gain either. What it is good for in the model, games that would be closed, did not happen in any of these runs. I stayed with 3 seconds, the setting
that all the other runs were made with.

Up to 9.4 the script also needed up to 30 seconds to notice that an app was opened. Now it looks
at the last process number in `/proc/loadavg` every 3 seconds and only then for the app.

### A second zram

In the runs without the script Android's killer gave the full swap as its reason ("device is low
on swap (0kB < 419428kB) and thrashing"). A second zram of the same size with a lower priority moved
that point to 3008, 3040 and 3072 MB in three runs, with the same stall as before. The game's memory packs well. The
first zram held 4 GB in about 1 GB.

Other ways to pack instead of lzo-rle, one run each. lz4 made no difference (3.9 s, 2368 MB). zstd stalled
nearly twice as long (7.1 s, 2592 MB with 4 GB, and 7.8 s, 3232 MB with 8 GB, against 4.1 s and 3008 MB for 8 GB of lzo-rle).

### The last of the cache

A first version of 9.5 stalled as little as this one, but in 5 of 6 runs Android closed the game early,
after 1344 to 1952 MB. That version had brought the file cache down to about 90 to 160 MB by then. Without the script about
400 MB were left at the same point. So 9.5 leaves cache alone once there is less than 400 MB of it (`KEEP_MB`).

That made it rarer. The reason only became clear on the second day.

### The 200 MB rule on the Thor

A game can be closed on the Thor although there is RAM left. AYN changed the low memory killer, and the home screen of the lower screen is part of it.

1. RAM gets tight, and the killer closes the apps in the background one by one.
2. Once in a game it gets to the home screen of the lower screen.
3. If more than 200 MB is available at that moment, it leaves the home screen alone and nothing happens.
4. With 200 MB or less it closes it. The home screen starts again at once, Android takes it for the app in front, and the game is closed right after.

I found this in the logs. The next section shows how, and what 9.5 does about it.

### Why the game was closed early

The log shows the same thing each time. During one long stall the killer closes an app every 45 milliseconds. Once the
ones in the background are gone, it takes the launcher of the lower screen. That starts again at once, Android counts it
as the app in front, and the game goes from `oom_score_adj` 0 to 50 and is next.

But it does not always take the launcher. AYN changed the killer on the Thor. The names `com.android.launcher3`,
`com.android.settings` and `com.papegames.infinitynikki` are in its binary, and before it closes the launcher it writes a
line to the log with the memory that is available. If that is more than 200 MB (51200 pages), it leaves the launcher alone.

That is exactly what the logs show. In 240 test runs it got to the launcher. It closed it 19 times, with 51165 pages available
at most, and left it alone 221 times, with 51517 pages or more. The game was closed early in those 19 runs. It happened with
every version I tried, and once without the script (N100_1).

It also gets there only once in a game. The line is there exactly once in each of the 240 logs, and the launcher was not
looked at again for the rest of the game, up to 163 seconds. So the game only has to get past that one moment with more than 200 MB available.

`HOLD_CACHE` is for that. While less than 320 MB is available, the script sets the kernel's `swappiness` to 200. The kernel
then compresses memory of the apps and the game rather than dropping file cache, and file cache counts as available. It listens
for the killer's line in the log, and once that has come it puts Android's own number back. While the game loads it does nothing, and
if everything stands still for three seconds within ten, it lets go until things are calm again. At first that was one second. The
memory always stalls a little before that moment, so it let go right then, and the game was closed at 197 MB once (Y_2).

In the 20 runs with it as it is in 9.5 the launcher's turn came with 255 to 395 MB available, and the game was not closed early. With the
other ways to hold it below that makes 41 runs without an early close. In the 20 runs without it, with the rest of 9.5 the same, it was
closed early three times. That is not proof. The turn came as low as 201 MB, not far from 200, so I expect that it can still happen, only
less often.

![RAM available at that moment, run by run](charts/turn_v95.svg)

One dot is one run of Breath of the Wild, the orange ones were closed early. This is only about the early close, which is rare without the script too. What
the script is for is in the table and the chart at the top, half the stall and about 600 MB more room.

What I tried before it got there, in the same runs.

| | Runs | Launcher's turn at | Closed early |
|---|---|---|---|
| closing the apps in the background below 260 MB | 1 | 165 MB | 1 |
| `EARLY_ROOM` off | 9 | 160 to 496 MB | 1 |
| no cache dropped when the app opens, `swappiness` 140 | 11 | 170 to 416 MB | 1 |
| cache held for 15 seconds at a time | 15 | 201 to 407 MB | none |
| cache held until the turn is over, lets go after 1 second of stall | 6 | 225 to 345 MB | none |
| the same, lets go after 3 seconds (in 9.5) | 20 | 255 to 395 MB | none |

With `swappiness` at 200 all the time, from the start of the game, everything stood still for 47 to 65 seconds when RAM ran out.

### What Android closes while the game loads

The script itself closes nothing. But in the same runs I counted what Android closed between the start of the game and the
end of that minute, before any RAM was taken away. This is from the first day.

| | Runs | Processes closed |
|---|---|---|
| No script | 7 | 0 or 1 |
| 9.4 | 4 | 5 to 8 |
| 9.5 | 12 | 2 to 22, 11 on average |
| 9.5, both parts off | 4 | 4 to 7 |
| 9.5, only `EARLY_ROOM` | 4 | 13 to 19 |
| 9.5, only `MORE_ZRAM` | 4 | 1 to 12 |

Nearly always the first one goes when Eden asks for its 4 GB. So with the script the game
waits less at that moment, but apps in the background get closed.

### Multi-gen LRU

The kernel of the Thor (5.15) has a second way to find memory that is not in use, Multi-gen LRU, and leaves it off.
On the first day six runs with it switched on (`MGLRU=on`, `/sys/kernel/mm/lru_gen/enabled`) stalled for 1.2 to 1.8 seconds, 1.5 on
average, against 2.1 without it. 2784 to 3008 MB could be taken away. In M_5 Android closed the game early, after 2016 MB, in the way
described above. That run is not counted, because I was reading files from the Thor during it.

It had done that once in six earlier runs too, after 1056 MB, while 5.8 GB of swap were still free. The system log of
that run (G101_1) shows it step by step. The launcher of the lower screen was closed at 15:23:11.717, started again on
top at 15:23:11.962, and the game was closed with 50 at 15:23:12.088.

[A paper from HONOR](https://doi.org/10.1145/3828523.3857058) describes that Multi-gen LRU can take file cache before app
memory nobody used for longer, and starts its aging earlier to avoid that. I tried the same from outside, by asking the
kernel for new generations through `/sys/kernel/debug/lru_gen`. Three runs stalled for 1.1 to 1.9 seconds, and one of them
ended early after 1728 MB. That is no better than without, so it is not in the script.

On the second day I ran it together with an earlier `HOLD_CACHE`, in turns with runs without it. The stall was 0.9 to 1.6 seconds, 1.3 on
average, against 2.2 without it, and the frame rate was the same. But Android closed the game early in 2 of 6 runs, after
2112 and 992 MB, both times with 185 MB available at the launcher's turn. Without it that did not happen in the six runs in between.
With the hold as it is in 9.5 three more runs stalled for 1.4 to 1.7 seconds and were not closed early, but in one of them the launcher's turn
came with 205 MB available. That is too close, so it is off by default.

### UNBEATABLE on 12 GB

The same with 4032 MB taken away, as much as a 12 GB model has less, and with the 12 GB package. UNBEATABLE was started
in DroidDeck, then the first song in the arcade menu four times in a row, with nobody playing. The stall counts from the
start of the game to the end of the fourth round. Every run is in `data/unbeatable_12gb.txt`.

| | Runs | Stall | RAM that could still be taken away |
|---|---|---|---|
| No script | 7 | 2.0 to 3.0 s, 2.3 on average | 3232 to 3392 MB |
| 9.5 | 7 | 1.6 to 1.8 s, 1.7 on average | 3616 to 3808 MB |
| 9.5 without `HOLD_CACHE` | 5 | 1.4 to 2.1 s, 1.7 on average | 3520 to 3744 MB |
| the same with `MGLRU=on` | 4 | 1.0 to 1.3 s, 1.1 on average | 3488 to 3680 MB |

![UNBEATABLE on 12 GB, every run](charts/unbeatable_v95.svg)

None of these was closed early. More memory for the game does not make it draw faster.

With 8064 MB taken away, as on a Base, the game was closed in all four runs, two with 9.5 and two without the script. Its
graphics take about 3 GB that can't be compressed. The script can't make it fit there.

### Other handhelds

I only have a Thor Max. This is what the reports I got say about the others.

| | Android | RAM the kernel sees | Android's zram | The killer's line | Screens |
|---|---|---|---|---|---|
| Thor Base (3 reports) | 13 | 7.0 GB | 4 GB (8 GB in one) | 388000 kB | 2 |
| Odin 2 Portal | 13 | 7.0 GB | 4 GB | 388000 kB | 1 |
| Odin 3 | 15 | 14.8 GB | 6 GB | 92184 kB | 1 |
| Retroid Pocket Duo | 16 | 7.2 GB | 6 GB | 110072 kB | 2 |

The Base and the Portal have the chip, the Android version and the killer settings of my Thor, so making room early and the second zram
should do the same there. On the Odin 3 and the Duo the killer waits until much less memory is free. Nothing in 9.5 was tried on those two.

On a handheld with one screen the home screen is in the background during a game, and closing it does nothing to the game. So
`HOLD_CACHE` only acts while the home screen is on the other screen, and only if the killer has the rule. The script looks for its name in
`/system/bin/lmkd`.

One report from a Base (`data/report_base_v90_1212.txt`) shows Eden closed three times within two minutes, once with `oom_score_adj` 50, the
number a game has after the home screen came back. The killer's own lines are not in it, so I can't tell whether it was the same thing.

The Duo's report shows 1.7 GB of freed graphics memory in the driver's pools. From 9.5 a drop empties those too when free memory is low.

Those reports don't say which kernel it is, how it is set and what the killer wrote about its last kills. From 9.5 they do.

### AYN's panel on the lower screen

On the second day all runs were slower, without the script too, about 51 frames a second instead of 56 (Eden shows each of
its 30 frames twice). The lower screen showed AYN's panel with the clocks and the frame rate, which had come up with a reboot. It draws all the time.
With the CPU limits I play with (1.0 to 1.1 GHz) that costs the game frames. In one game I paused the panel's process and let it run
again, four times in a row. It was 48.7, 51.9, 52.0 and 53.2 frames with the panel and 53.3, 52.5, 55.1 and 55.3 without it.

So the runs with the panel (05:59 to 13:24 on 2026-12-24) are only compared with each other. The ones after that ran without it, at about
53 frames. The other three went to the audio service, see below.

### The audio service that got stuck

In the evening of the second day Steam's startup animation in DroidDeck played in slow motion, without the script too. The reason was the audio
service of the Thor (`android.hardware.audio.service_64`). It had not survived a long standstill in the morning.

That was at 06:56, in S_1r, a run with swappiness 200 all the time. While RAM ran out, everything stood still for 65 seconds within two minutes. When the
game's sound came back, the audio processor took too long to answer (`Failed to open the graph with error -110`), and after that the service never got the
speaker open again. It tried once more for every piece of sound, 16000 times in one run, and took about half a core for it at my CPU limits.
Steam's home screen needed 40 to 44 seconds instead of 25. I restarted the service at 20:55, and everything was as before. A restart of the Thor does the same.
The part that fails is Qualcomm's audio driver, going by the names in the log. I don't have its source, so I can't say why it does not recover.

9.5 does not work like that test. It only sets swappiness to 200 for a short time, and lets go if everything stands still for three seconds within ten. In the
9 runs on the third day, with the service healthy, `HOLD_CACHE` was at work and the service stayed healthy.

So all runs from 06:56 to 20:55 on 24 December had this against them, with and without the script. They can be compared with each other, not with those of the
other two days. That is why I ran the comparison at the top once more. The frame rate was back at 56 without the script and 57 with 9.5.

If videos and animations with sound play too slowly on your handheld, restart it.

### Why the low memory killer is left alone

It would be possible to change the killer, so that it closes less or nothing at all. The script does not do that, and I don't recommend it.

- It is there for the moment when RAM really runs out. Something has to go then. If the killer may not close anything, the memory is still missing, and
  everything stands still while the kernel looks for more. The killer is what ends such a standstill.
- A long standstill breaks things, and that costs real frames. On my Thor everything stood still for 65 seconds in one run. The audio service did not survive
  it, and Breath of the Wild ran about 3 frames a second slower until I restarted that service 14 hours later.
- The trigger was another setting that time ([how it happened](#the-audio-service-that-got-stuck)), but the risk is the same. The audio service broke because everything
  stood still, and it makes no difference to it why. A killer that is held back takes away what keeps such a standstill short.
- The game is not safe that way either. If nothing else helps, the kernel ends a process by itself, and that can be the game or a part of Android.
- What is right for one handheld is wrong for the next. The killer steps in at 388000 kB on the Thor, the Base and the Portal, at 92184 kB on an Odin 3 and at
  110072 kB on a Pocket Duo (see above). Raising the kernel's memory limits, which the killer goes by, can even make it close more ([REPORT.md](REPORT.md)).
- A setting of Android can stay after a restart. What this script does is gone after one.

So the script works on the reason instead. It makes room before the game asks for it and lets the RAM hold more, so the killer has less to do.
It is made for the killer as it comes with the handheld, and I only tested it that way.

### The graphics pools

A Base owner's report (`data/report_base_v92_1218.txt`) has 156 drops in it, 137 of them with less than 512 MB of free memory. Half of
those freed less than 122 MB. At the same moments the driver held a median of 196 MB, at most 455
MB, of freed graphics memory in its pools. Nobody uses that memory. The kernel takes it back by
itself only when it is already looking for memory everywhere.

So from 9.5 a drop writes `3` instead of `1` while free memory is below `LOW_MB` and the pools hold
more than 128 MB, once a minute at most. `3` also empties the pools, as section 9 measured after a
game. With more free memory than that they are left alone, because new graphics buffers are
quicker to get from them.

Up to 9.4 the script only saw the pools for screen, camera and video buffers. The GPU driver has
its own (`kgsl_pool.c`). Both are counted in `/proc/meminfo`, as `KReclaimable` that is not
`SReclaimable`, in the kernel sources for the Snapdragon 8 Gen 2 and the 865. So the script uses
that number now, and the old ones where that line is missing. How much it helps in a game has not
been measured yet.

### What did not make it in

Tried on the Thor, in the same runs or with UNBEATABLE through DroidDeck the day before.

![Stall and room of what was tried](charts/tried_v95.svg)

Each point is the average of one setting, and a ring is a single run. The runs are from all three days. A single run can be off by a few hundred MB or half a second.

- **Compressing the game's own memory ahead of time**, with `process_madvise`. It can't reach most of the
  memory of Eden, which is mapped twice, and only packed about 5 MB of it. With UNBEATABLE the game was closed with 7671 MB
  left for the whole device, and with 7959 MB without it. One run each, and two equal runs can differ by that much.
- **Taking the memory from the game through its memory group.** That does reach memory that is mapped
  twice, 65 MB in 0.1 to 0.3 seconds. With the group's swappiness at 200 and a second zram everything stood still for two minutes.
- **A swap file on the storage** behind an lz4 zram, with the settings of a Magisk module that does this. 3168 MB could be taken away,
  but tasks stood still for 3.7 seconds, against 2.1 with 9.5. One run.
- **DAMON**, the kernel's own way to find memory nobody touches. It took 21 MB in a whole run.
- **Closing the apps in the background**, at the start of the game or when RAM gets short. See above.
