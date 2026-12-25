#!/system/bin/sh
# dropcache_body.sh - the part that stays running in the background.
#
# WHAT IT DOES
#   While a watched app (see APPS below) is open, it looks at the
#   memory every few seconds. When free memory is getting low and file cache has piled
#   up, it tells the kernel to throw that cache away:
#       echo 1 > /proc/sys/vm/drop_caches
#   Only clean copies of files that are still on storage are dropped, so nothing is lost.
#   Started with "plus", it also switches on RAM that the chipset keeps parked, as
#   memory the GPU can use, and gives that RAM back once the app is closed.
#   When the app opens, it makes room for it first: the memory of the apps in the background
#   is compressed (EARLY_ROOM). When the space for compressed memory gets short, it adds more
#   of it in RAM and takes it away after the game (MORE_ZRAM). When RAM is nearly used up, it has
#   the kernel keep the file cache for a while (HOLD_CACHE). With MGLRU=on it also switches the
#   kernel to its newer way of choosing what to take out of RAM, while the app is open.
#
# WHAT IT LEAVES ALONE
#   No setting of Android is changed and none of your files is touched. It writes a log and a lock
#   folder to /data/local/tmp, and a reboot undoes everything it did.
#
# HOW IT GETS STARTED
#   dropcache_ctl.sh copies it to /data/local/tmp and runs:  sh dropcache_body.sh [plus]
#
# WHERE THINGS ARE
#   The limits and timings:   dropcache_tuning.sh (next to this file)
#   Your own settings:        dropcache.conf      (optional)
#   In this file:  1 paths   2 helpers   3 reading the system   4 settings
#                  5 the decision   6 acting   7 only one copy   8 the notification
#                  9 room for the game before it asks   10 more compressed swap
#                  11 the kernel's newer page reclaim   12 holding the file cache
#                  13 the main loop

VERSION=9.5
umask 022                         # the log has to be readable over adb

# ---- 1. Paths -------------------------------------------------------------------------
DIR=/data/local/tmp
MEMINFO=/proc/meminfo
DROPF=/proc/sys/vm/drop_caches
COMPACTF=/proc/sys/vm/compact_memory
PROCD=/proc
PSIF=/proc/pressure/memory
IOPSIF=/proc/pressure/io
ZONEF=/proc/zoneinfo
MEMSYS=/sys/devices/system/memory
PERFCONF=/vendor/etc/perf/perfconfigstore.xml     # Qualcomm's settings for lmkd, read only
POOLF=/sys/kernel/dma_heap/total_pools_kb        # freed graphics memory kept for reuse
POOLF_ION=/sys/kernel/ion/total_pools_kb         # the same on older kernels (4.14, 4.19)

LOG=$DIR/dropcache_log.txt
STOP=$DIR/dropcache_stop          # creating this file stops the script
LOCKD=$DIR/dropcache.lock         # exists while the script runs and holds its pid
CONF=$DIR/dropcache.conf
TUNEF=$DIR/dropcache_tuning.sh
DEXF=$DIR/dropcache_picker.dex    # the window program; it also shows the notification
FOLDERF=$DIR/dropcache.folder     # the folder the script was started from (dropcache_ctl.sh)
SWAPSF=/proc/swaps
LOADF=/proc/loadavg
MEMCG=/dev/memcg                  # the kernel's memory groups (cgroup v1)
ZCTL=/sys/class/zram-control      # makes and removes compressed swap (zram)
ZBLOCK=/sys/block
ZDEV=/dev/block
BOOTIDF=/proc/sys/kernel/random/boot_id
LRUF=/sys/kernel/mm/lru_gen/enabled
SWAPPYF=/proc/sys/vm/swappiness
LMKDF=/system/bin/lmkd            # Android's low memory killer, only searched for a name
ASKEDF=$DIR/dropcache_asked       # what the low memory killer wrote when it got to the home screen
HOLDF=$DIR/dropcache_swappiness   # while the cache is held: the boot, and Android's own swappiness
ZRAMF=$DIR/dropcache_zram         # the zram this script made: the boot it belongs to, and its number

# Apps to watch. The process name of an Android app is its package name (some add a
# second process, see findapp_ps).
# The default is DroidDeck. More can be listed in dropcache.conf.
APPS=com.droiddeck.launcher
# Android keeps the process of an app nobody is using as "cached", and may start one
# that way right after a boot. Its oom_score_adj is this or higher (900 to 999); such a
# process does not count as an open app. A game being played is at 0, one shown on the
# other screen at 100, the app used just before at 700.
CACHED_ADJ=900

# plus = also switch parked RAM on. "ONLINE_MOVABLE=1" is how the start files before 8.0 ask for it.
PLUS=${ONLINE_MOVABLE:-0}
[ "$1" = plus ] && PLUS=1
# Where plus puts that RAM: normal = the zone the GPU can take memory from (8.2 and later),
# movable = the zone for app data and file cache only (up to 8.1). Set in dropcache.conf.
PLUS_ZONE=normal
# While an app is open the loop comes round every few seconds. A gap longer than this many
# seconds means the handheld was asleep; plus then runs once more (see the main loop).
WAKE_GAP=30
# Once the watched app is closed, plus gives that RAM back: the kernel lets go of what it
# can (file cache, slab and the GPU's page pools), then the blocks go back to the Movable
# zone, where the driver can park them again while the handheld sleeps. 0 in dropcache.conf
# keeps them in Normal until a reboot, as in 8.2.
PLUS_RESTORE=1
# Blocks the kernel would not give back are tried again every this many checks while no app
# is open (10 checks of 30 seconds = 5 minutes).
RESTORE_EVERY=10

# The notification while the script runs: on or off (NOTIFY in dropcache.conf). A tap on it
# opens the window, swiping it away stops the script. "Clear all" leaves it.
NOTIFY=on
NOTE_ID=7008

# A game asks for most of its memory at once, some seconds after it was opened (Breath of the Wild
# in Eden 4 GB within 5 seconds). Freeing RAM only then is what makes the handheld stall. So room is
# made as soon as the watched app opens, if less than EARLY_KB is available: the memory of the apps in
# the background goes to zram, and the file cache and the graphics pools are emptied. This closes no
# app, but Android closes some of them itself while the game loads (research/FINDINGS.md, 13).
# on or off (EARLY_ROOM in dropcache.conf).
EARLY_ROOM=on
EARLY_KB=6291456
BACKGROUND_ADJ=200                # apps from this oom_score_adj on. The game is at 0, the other screen at 100
# The game reads its files after that, and they pile up in the cache again until it asks for its
# memory. Free RAM then falls by ASK_FALL_KB within two seconds, and what has piled up since is
# dropped once more, one time per start, if it is ASK_NEW_KB or more. The script looks every
# second until then, for ASK_SECS at most.
ASK_FALL_KB=786432
ASK_NEW_KB=524288
ASK_SECS=600

# Android keeps what is not in use compressed in RAM (zram). On these handhelds that space is
# 4 GB, and once it is full Android closes the game, even if the rest could still be compressed.
# So when it is half full, this script adds a second one of the same size: on or off
# (MORE_ZRAM in dropcache.conf). It is only filled once Android's own is full, it is RAM as
# well and never touches the storage, and it goes away again after the game.
MORE_ZRAM=on

# Multi-gen LRU, a newer way for the kernel to find memory that is not in use. The kernel of the
# Thor and Odin 2 has it but leaves it off. on = switched on while a watched app is open (MGLRU in
# dropcache.conf, or Experimental in the menu).
MGLRU=off

# On the Thor, AYN's low memory killer also closes the home screen of the lower screen if less than
# 200 MB is available when it gets to it, and the game goes right after it, with RAM still to be had.
# It gets there once in a game, and leaves it alone from then on. So once less than HOLD_BELOW_KB is
# available, the kernel is told to compress memory rather than to drop file cache, which counts as
# available, until that moment has passed. If everything stands still for HOLD_STALL_MS within 10
# seconds meanwhile, it lets go until things are calm again. Only where the killer has that rule.
# on or off (HOLD_CACHE in dropcache.conf).
HOLD_CACHE=on
HOLD_BELOW_KB=327680
HOLD_STALL_MS=3000                # not less: the seconds before that moment always stall, and letting go then is what kills the game
HOLD_NEAR_KB=1048576              # with more than this available, a look every 2 seconds is enough

# Memory of closed graphics buffers stays in pools of the driver, ready for new ones. While RAM
# is short, that is RAM nobody uses. So a drop while free memory is below LOW_MB also empties
# the pools if they hold more than this (kB), at most once in POOL_GAP seconds.
POOL_DROP_KB=131072
KEEP_KB=409600          # file cache that is always left alone (KEEP_MB in dropcache.conf), see decide
POOL_GAP=60

# The graphics pools are emptied again (up to twice more) while they still hold more than
# this (kB) after the first step of giving the RAM back, and before each retry.
POOL_SHRINK_KB=65536

# ---- 2. Helpers -----------------------------------------------------------------------
# The lines marked HOOK are replaced by the tests, so that they can play time and memory
# to the script. Keep each of them on one line.
nap() { sleep "$1"; }                                         # HOOK:nap
dropnow() { echo "${1:-1}" > "$DROPF"; }                      # HOOK:drop
dropall() { sync; { echo 3 > "$DROPF"; echo 1 > "$COMPACTF"; } 2>/dev/null; sleep 1; }  # HOOK:dropall
shrink() { { echo 2 > "$DROPF"; echo 1 > "$COMPACTF"; } 2>/dev/null; sleep 1; }  # HOOK:shrink
stamp() { date '+%m-%d %T'; }                                 # HOOK:stamp
note_post() { CLASSPATH=$DEXF ${timeout_cmd:+$timeout_cmd 30} app_process /system/bin --nice-name=aynramscript_status Status post "$1" > /dev/null 2>&1; }  # HOOK:note_post
note_cancel() { CLASSPATH=$DEXF ${timeout_cmd:+$timeout_cmd 30} app_process /system/bin --nice-name=aynramscript_status Status cancel > /dev/null 2>&1; }  # HOOK:note_cancel
note_shown() { cmd notification list 2>/dev/null | grep -q "|android|$NOTE_ID|"; }  # HOOK:note_shown
detach() { ( exec < /dev/null > /dev/null 2>&1; if command -v setsid > /dev/null 2>&1; then exec setsid "$@"; else exec "$@"; fi ) & }   # on its own, outliving this script
note_events() { exec logcat -b events -T "$(date '+%m-%d %T.000')" -s notification_canceled 2>/dev/null; }  # HOOK:note_events
empty_group() { ${timeout_cmd:+$timeout_cmd 4} sh -c "echo 0 > '$1/memory.force_empty'" 2>/dev/null; }  # HOOK:empty_group
killer_log() { exec logcat -b main -T "$(date '+%m-%d %T.000')" --pid="$(pidof lmkd)" -m 1 -e 'taskname=com\.android\.launcher3' -v raw 2>/dev/null; }  # HOOK:killer_log
home_app() { pidof com.android.launcher3 2>/dev/null; }       # HOOK:home_app
hold_nap() { sleep "$1"; }                                    # HOOK:hold_nap
swap_on() { mkswap "$1" > /dev/null 2>&1 && swapon ${2:+-p "$2"} "$1" 2>/dev/null; }  # HOOK:swap_on
swap_off() { swapoff "$1" 2>/dev/null; }                     # HOOK:swap_off
findapp() { app_pid=; if [ "$ps_names" = 1 ]; then findapp_ps && return 0; else for app_name in $APPS; do for pid in $(pidof "$app_name" 2>/dev/null); do app_cached "$pid" || { app_pid=$pid; return 0; }; done; done; fi; app_name=; }  # HOOK:findapp

# Some apps run the game in a second process of their own, named after the package with a
# colon and a word (dev.nxnative.android.peanuts:game), while the process named like the
# package goes to the background. Both kinds count as the app. One ps lists them all, and
# grep keeps the ones of watched apps ($apps_re, made in main). An app earlier in APPS
# goes first. -> $app_pid, $app_name (the process name)
findapp_ps() {
  procs=$(ps -A -o PID,NAME 2>/dev/null | grep -E "$apps_re")
  [ -n "$procs" ] || return 1
  old_ifs=$IFS
  for want in $APPS; do
    IFS='
'
    for line in $procs; do
      IFS=' '
      set -- $line                  # the pid and the process name
      case $2 in
        "$want"|"$want":*) app_cached "$1" && continue ;;
        *) continue ;;
      esac
      # The one it is with already stays, so that the app does not count as started again
      # when it opens another process with a lower pid.
      if [ -z "$app_pid" ] || [ "$1" = "$seen_pid" ]; then app_pid=$1; app_name=$2; fi
    done
    IFS=$old_ifs
    [ -n "$app_pid" ] && return 0
  done
  return 1
}

# Is process $1 one that Android only keeps cached? If its oom_score_adj can't be read,
# it counts as open, as up to 8.3.
app_cached() {
  adj=
  [ -r "$PROCD/$1/oom_score_adj" ] && read -r adj < "$PROCD/$1/oom_score_adj"
  case $adj in ''|*[!0-9-]*|-) return 1 ;; esac
  [ "$adj" -ge "$CACHED_ADJ" ]
}

# Adds a line to the log. The size is counted here instead of asking "wc" every time.
log() {
  line="$(stamp) $*"
  echo "$line" >> "$LOG"
  log_bytes=$((log_bytes + ${#line} + 1))
  if [ $log_bytes -gt $LOGMAX ]; then
    tail -c $((LOGMAX / 2)) "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
    log_bytes=$((LOGMAX / 2))
  fi
}

# Is pid $1 a running copy of this script? A pid that now belongs to something else
# (after a reboot) does not count.
is_our_copy() {
  [ -r "/proc/$1/cmdline" ] && grep -q dropcache_body "/proc/$1/cmdline" 2>/dev/null
}

# ---- 3. Reading the system (shell builtins only, so a check starts no process) ---------
# -> $free_kb (MemFree) and $cache_kb (file cache: active + inactive file pages)
read_memory() {
  free_kb=; cache_kb=0; avail_kb=; swap_kb=0; swap_free_kb=0
  [ -r "$MEMINFO" ] || return 1
  while read -r key value rest; do
    case $key in
      MemFree:) free_kb=$value ;;
      MemAvailable:) avail_kb=$value ;;
      'Active(file):'|'Inactive(file):') cache_kb=$((cache_kb + value)) ;;
      SwapTotal:) swap_kb=$value ;;
      SwapFree:) swap_free_kb=$value; break ;;       # nothing after it is needed
    esac
  done < "$MEMINFO"
  case $free_kb in ''|*[!0-9]*) return 1 ;; esac
  return 0
}

# -> $ram_kb (MemTotal), 0 if it cannot be read
read_ram() {
  ram_kb=0
  [ -r "$MEMINFO" ] || return 0
  while read -r key value rest; do
    if [ "$key" = MemTotal: ]; then ram_kb=$value; break; fi
  done < "$MEMINFO"
  case $ram_kb in ''|*[!0-9]*) ram_kb=0 ;; esac
}

# Memory pressure (PSI) -> $psi_full10 (% of the last 10 s everything was stalled on
# memory) and $psi_total (stalled time since boot, in microseconds)
read_pressure() {
  psi_full10=-; psi_total=0
  [ -r "$PSIF" ] || return 1
  while read -r kind avg10 avg60 avg300 total; do
    case $kind in
      full) psi_full10=${avg10#avg10=}; psi_total=${total#total=} ;;
    esac
  done < "$PSIF"
  case $psi_total in ''|*[!0-9]*) psi_total=0 ;; esac
  return 0
}

# Storage pressure -> $io_some10 (% of the last 10 s some task waited for storage). After a
# drop the game reads files back in; if that hurts, it shows here.
read_io_pressure() {
  io_some10=-
  [ -r "$IOPSIF" ] || return 1
  while read -r kind avg10 rest; do
    [ "$kind" = some ] && io_some10=${avg10#avg10=}
  done < "$IOPSIF"
  return 0
}

# The kernel keeps memory in zones. Android's low memory killer (lmkd) compares the free
# pages of the zones it counts with a watermark: the largest "high" value plus the largest
# "protection" value, times a boost factor set by the vendor. Games ask for GPU memory,
# which cannot come from the Movable zone, so the free memory outside Movable is the
# number that matters. This only measures; no decision in this script depends on it yet.
# -> $normal_free_kb (free outside the Movable zone), $zone_high, $zone_prot (pages)
read_zones() {
  normal_free_kb=-; zone_high=0; zone_prot=0
  [ -r "$ZONEF" ] || return 1
  nonmovable=0; zone=; z_free=0; z_high=0; z_present=0
  while read -r a b c rest; do
    case $a in
      Node) zone=$rest ;;                               # "Node 0, zone Normal"
      pages) [ "$b" = free ] && z_free=$c ;;            # "pages free 1235826"
      high) z_high=$b ;;
      present)
        z_present=$b
        [ "$zone" != Movable ] && nonmovable=$((nonmovable + z_free)) ;;
      protection:)                                      # "protection: (0, 0, 8192)"
        if [ "$z_present" -gt 0 ]; then
          [ $z_high -gt $zone_high ] && zone_high=$z_high
          old_ifs=$IFS; IFS=' ,()'; set -- $b $c $rest; IFS=$old_ifs
          for pages in "$@"; do
            case $pages in ''|*[!0-9]*) continue ;; esac
            [ $pages -gt $zone_prot ] && zone_prot=$pages
          done
        fi ;;
    esac
  done < "$ZONEF"
  normal_free_kb=$((nonmovable * 4))                    # 4 kB pages
  return 0
}

# Writes lmkd's watermark for this device to the log. It moves when memory blocks are
# switched on, because "protection" grows with the size of the Movable zone.
log_lmkd_line() {
  if read_zones; then
    log "lmkd line $((lmkd_boost * (zone_high + zone_prot) * 4))kB = boost $lmkd_boost x (high $zone_high + protection $zone_prot pages), free outside Movable ${normal_free_kb}kB"
  else
    log "lmkd line unknown: cannot read $ZONEF"
  fi
}

# RAM is split into blocks (128 MB each on the Thor). Qualcomm's mem-offline driver keeps
# some of them switched off to save power. -> $offline_blocks
count_offline_blocks() {
  offline_blocks=0
  for block in "$MEMSYS"/memory*; do
    [ -r "$block/state" ] || continue
    read -r state < "$block/state"
    [ "$state" = offline ] && offline_blocks=$((offline_blocks + 1))
  done
}

# ---- 4. Settings ----------------------------------------------------------------------
is_number() { case $1 in ''|*[!0-9]*) return 1 ;; esac; [ ${#1} -le 5 ]; }

# Reads KEY=VALUE lines from dropcache.conf. The file is never run as a script: only the
# keys listed here are accepted, and only digits (package names for APPS, normal or movable
# for PLUS_ZONE, 0 or 1 for PLUS_RESTORE, on or off for AUTOSTART, WINDOW, NOTIFY,
# EARLY_ROOM, MORE_ZRAM, HOLD_CACHE and MGLRU, layer for MENU) as values.
read_config() {
  [ -r "$CONF" ] || return 0
  cr=$(printf '\r')
  line_no=0
  while IFS= read -r text || [ -n "$text" ]; do
    line_no=$((line_no + 1))
    text=${text%"$cr"}                               # file saved on Windows
    text=${text#"${text%%[! ]*}"}                    # spaces in front of a key or a comment
    case $text in ''|'#'*) continue ;; esac
    key=${text%%=*}; value=${text#*=}
    value=${value%%#*}                               # a comment may follow the value
    key=${key%"${key##*[! ]}"}                       # cut spaces around both
    value=${value#"${value%%[! ]*}"}; value=${value%"${value##*[! ]}"}
    ok=1
    case $key in
      APPS)
        case $value in
          ''|*[!A-Za-z0-9._,\ ]*) ok=0 ;;
          *) old_ifs=$IFS; IFS=' ,'; set -- $value; IFS=$old_ifs
             names=; for name in "$@"; do [ -n "$name" ] && names="$names $name"; done
             if [ -n "$names" ]; then APPS=${names# }; else ok=0; fi ;;   # commas only: no app is named
        esac ;;
      HIGH_MB)      if is_number "$value"; then HIGH_KB=$((value * 1024)); else ok=0; fi ;;
      CAP_MB)       if is_number "$value"; then CAP_KB=$((value * 1024)); else ok=0; fi ;;
      LOW_MB)       if is_number "$value"; then LOW_KB=$((value * 1024)); else ok=0; fi ;;
      LOW_NEW_MB)   if is_number "$value"; then LOW_NEW_KB=$((value * 1024)); else ok=0; fi ;;
      FLOOR_MB)     if is_number "$value"; then FLOOR_KB=$((value * 1024)); else ok=0; fi ;;
      FLOOR_NEW_MB) if is_number "$value"; then FLOOR_NEW_KB=$((value * 1024)); else ok=0; fi ;;
      KEEP_MB)      if is_number "$value"; then KEEP_KB=$((value * 1024)); else ok=0; fi ;;
      REREAD_MB)    if is_number "$value"; then REREAD_KB=$((value * 1024)); else ok=0; fi ;;
      FAST_POLL)    if is_number "$value" && [ "$value" -ge 1 ] && [ "$value" -le 60 ]; then FAST_POLL=$value; else ok=0; fi ;;
      PLUS_ZONE)    case $value in normal|movable) PLUS_ZONE=$value ;; *) ok=0 ;; esac ;;
      PLUS_RESTORE) case $value in 0|1) PLUS_RESTORE=$value ;; *) ok=0 ;; esac ;;
      AUTOSTART)    case $value in on|off) ;; *) ok=0 ;; esac ;;     # used by dropcache_ctl.sh
      EARLY_ROOM)   case $value in on|off) EARLY_ROOM=$value ;; *) ok=0 ;; esac ;;
      MORE_ZRAM)    case $value in on|off) MORE_ZRAM=$value ;; *) ok=0 ;; esac ;;
      HOLD_CACHE)   case $value in on|off) HOLD_CACHE=$value ;; *) ok=0 ;; esac ;;
      MGLRU)        case $value in on|off) MGLRU=$value ;; *) ok=0 ;; esac ;;
      NOTIFY)       case $value in on|off) NOTIFY=$value ;; *) ok=0 ;; esac ;;
      WINDOW)       case $value in on|off) ;; *) ok=0 ;; esac ;;     # used by dropcache_ctl.sh
      MENU)         case $value in layer) ;; *) ok=0 ;; esac ;;      # used by dropcache_ctl.sh
      *) ok=0 ;;
    esac
    [ $ok = 0 ] && log "dropcache.conf: line $line_no ignored"
  done < "$CONF"
  return 0
}

# ---- 5. The decision ------------------------------------------------------------------
# Should the cache be dropped now? Sets $why to floor, cache or low, or leaves it empty.
#
# A drop can only free what was cached since the last drop. What a drop leaves behind
# ($kept_kb) is program code that is in use; asking again does not free it. So every rule
# looks at $new_kb, the cache on top of that, and a drop that cannot help is skipped.
decide() {
  why=
  [ $cache_kb -lt $kept_kb ] && kept_kb=$cache_kb

  # Files that are read back in. If the last drop freed only a little and the cache has
  # since climbed back to where it was before that drop, the game read the same files
  # again. Dropping them once more would only make it read them a third time, so they
  # are counted as kept from here on.
  if [ $last_freed_kb -lt $REREAD_KB ] && [ $cache_kb -le $((cache_at_drop_kb + REREAD_KB / 4)) ]; then
    kept_kb=$cache_kb
  fi

  new_kb=$((cache_kb - kept_kb))
  quiet_for=$((now - last_drop))

  if [ $free_kb -lt $FLOOR_KB ] && { [ $new_kb -ge $FLOOR_NEW_KB ] || [ $quiet_for -ge $FALLBACK ]; }; then
    why=floor
  elif [ $free_kb -lt $HIGH_KB ] && [ $new_kb -gt $CAP_KB ]; then
    why=cache
  elif [ $free_kb -lt $LOW_KB ] && [ $new_kb -ge $LOW_NEW_KB ] && [ $quiet_for -ge $LOW_GAP ]; then
    why=low
  fi

  # The game has started to ask for its memory (see ASK_FALL_KB)
  if [ -n "$ask_until" ]; then
    [ $ask_free1 -gt $ask_free2 ] && ask_free2=$ask_free1
    if [ -n "$why" ] || [ $now -gt $ask_until ]; then
      ask_until=
    elif [ $((ask_free2 - free_kb)) -ge $ASK_FALL_KB ]; then
      ask_until=; [ $new_kb -ge $ASK_NEW_KB ] && why=start
    fi
    ask_free2=$ask_free1; ask_free1=$free_kb
  fi

  # What is left below KEEP_KB is mostly program code in use. Dropping that frees next to nothing
  # and it is read in again. In tests with the RAM of an 8 GB handheld Android closed the game
  # early far more often without this (research/FINDINGS.md, 13). Only the graphics pools are worth
  # emptying then.
  if [ -n "$why" ] && [ $cache_kb -lt $KEEP_KB ]; then
    why=; read_pools
    [ $free_kb -lt $LOW_KB ] && [ -n "$pools_kb" ] && [ "$pools_kb" -gt $POOL_DROP_KB ] && [ $((now - last_pools)) -ge $POOL_GAP ] && why=pools
  fi
  return 0
}

# ---- 6. Acting ------------------------------------------------------------------------
# Drops the cache and logs what that freed. Returns 1 if the kernel refused.
drop_cache() {
  before_kb=$free_kb; cache_before_kb=$cache_kb
  read_zones; normal_before_kb=$normal_free_kb
  read_pools      # a drop of the cache alone (1) does not empty the graphics pools
  what=1; also=
  if [ $before_kb -lt $LOW_KB ] && [ -n "$pools_kb" ] && [ "$pools_kb" -gt $POOL_DROP_KB ] &&
     [ $((now - last_pools)) -ge $POOL_GAP ]; then
    what=3; also=" (emptied)"; last_pools=$now
    [ "$why" = pools ] && what=2                            # the pools without the cache
  fi
  dropnow $what 2>/dev/null || return 1
  read_memory || free_kb=$before_kb
  kept_kb=$cache_kb; last_drop=$now; drops=$((drops + 1))
  cache_at_drop_kb=$cache_before_kb; last_freed_kb=$((cache_before_kb - cache_kb))
  read_pressure
  log "drop($why): free ${before_kb}kB -> ${free_kb}kB  filecache ${cache_before_kb}kB -> ${cache_kb}kB  psi_full10 ${psi_full10} pools ${pools_show}${also} normal_free ${normal_before_kb}kB"
  return 0
}

# plus: switches parked blocks on as soon as a watched app starts.
# With PLUS_ZONE=normal they go to the Normal zone, the only zone the GPU can take memory
# from. With PLUS_ZONE=movable they go to the Movable zone, as up to 8.1: only app data and
# file cache can use them there. In the Normal zone the kernel soon puts memory in them
# that it cannot move, and then the driver cannot park them while the handheld sleeps;
# restore_now gives them back to the Movable zone once the app is closed.
# A block that cannot go to the Normal zone goes to the Movable one.
# -> $onlined_normal, $onlined_movable
online_parked_blocks() {
  onlined_normal=0; onlined_movable=0
  for block in "$MEMSYS"/memory*; do
    [ -r "$block/state" ] || continue
    read -r state < "$block/state"
    [ "$state" = offline ] || continue
    zones=
    [ -r "$block/valid_zones" ] && read -r zones < "$block/valid_zones"
    case " $zones " in *" Normal "*) can_normal=1 ;; *) can_normal=0 ;; esac
    case " $zones " in *" Movable "*) can_movable=1 ;; *) can_movable=0 ;; esac
    if [ "$PLUS_ZONE" = normal ] && [ $can_normal = 1 ] && { echo online_kernel > "$block/state"; } 2>/dev/null; then
      onlined_normal=$((onlined_normal + 1))
    elif [ $can_movable = 1 ] && { echo online_movable > "$block/state"; } 2>/dev/null; then
      onlined_movable=$((onlined_movable + 1))
    fi
  done
}

# plus, second part (PLUS_ZONE=normal only): blocks that are already on in the Movable
# zone, as after a fresh boot or once the driver switched them on, are moved to Normal one
# at a time: switched off, which makes the kernel move their data elsewhere, and switched
# back on as Normal. Only the lowest block of the Movable zone stays as it is, so the way
# back still finds where the Movable zone starts, and gives the rest back as usual. A block
# the kernel refuses to switch off stays where it is. -> $moved_normal, $move_refused
move_movable_blocks() {
  moved_normal=0; move_refused=0
  [ "$PLUS_ZONE" = normal ] || return 0
  set -- $(for block in "$MEMSYS"/memory*; do
             [ -r "$block/valid_zones" ] || continue
             read -r state < "$block/state"; read -r zones < "$block/valid_zones"
             [ "$state" = online ] && [ "$zones" = Movable ] && echo "${block##*/memory}"
           done | sort -n)
  [ $# -gt 1 ] || return 0
  shift
  for n in "$@"; do
    if block_off "$n" online_movable; then
      if { echo online_kernel > "$MEMSYS/memory$n/state"; } 2>/dev/null; then
        moved_normal=$((moved_normal + 1))
      else
        { echo online_movable > "$MEMSYS/memory$n/state"; } 2>/dev/null   # back where it was
        move_refused=$((move_refused + 1))
      fi
    else
      move_refused=$((move_refused + 1))
    fi
    off_block=
  done
}

# Switches block $1 off, which makes the kernel move what is in it. Where "timeout" exists
# that gets 5 seconds at most, so a block the kernel cannot empty does not hold the script
# up. While a block is off, $off_block names it and $off_back says how it goes back on if
# the script is stopped at that very moment (see cleanup).
block_off() {
  off_block=$1; off_back=$2
  if [ -n "$timeout_cmd" ]; then
    $timeout_cmd 5 sh -c 'echo offline > "$1"' sh "$MEMSYS/memory$1/state" 2>/dev/null
  else
    { echo offline > "$MEMSYS/memory$1/state"; } 2>/dev/null
  fi
}

# plus, both parts, with one log line saying what happened. $1 says why it runs now.
plus_now() {
  way_back_due=1                  # the RAM is to go back once the app is closed (see restore_now)
  online_parked_blocks
  move_movable_blocks
  count_offline_blocks
  log "$1: onlined $onlined_normal blocks as Normal and $onlined_movable as Movable, moved $moved_normal from Movable to Normal ($move_refused refused), offline now $offline_blocks"
  [ $((onlined_normal + onlined_movable + moved_normal)) -gt 0 ] && log_lmkd_line
}

# The way back (PLUS_ZONE=normal and PLUS_RESTORE=1). After the app is closed, the blocks in
# the Normal zone go back to the Movable zone. Only blocks above the lowest one that is in
# the Movable zone or switched off count; below that lies the kernel's own RAM.
# -> $restore_list (block numbers)
find_restore_blocks() {
  restore_list=; low=
  for block in "$MEMSYS"/memory*; do
    [ -r "$block/state" ] && [ -r "$block/valid_zones" ] || continue
    read -r state < "$block/state"; read -r zones < "$block/valid_zones"
    n=${block##*/memory}
    if [ "$state" = offline ] || [ "$zones" = Movable ]; then
      if [ -z "$low" ] || [ "$n" -lt "$low" ]; then low=$n; fi
    fi
  done
  [ -n "$low" ] || return 0
  for block in "$MEMSYS"/memory*; do
    [ -r "$block/state" ] && [ -r "$block/valid_zones" ] || continue
    n=${block##*/memory}
    [ "$n" -gt "$low" ] || continue
    read -r state < "$block/state"; read -r zones < "$block/valid_zones"
    [ "$state" = online ] && [ "$zones" = Normal ] && restore_list="$restore_list $n"
  done
}

# One block at a time: switched off, which makes the kernel move what is in it, and
# switched on as Movable. A switch-off gets 5 seconds at most. A block the kernel refuses
# stays in Normal. -> $restored, $restore_left (blocks still in Normal)
restore_blocks() {
  restored=0; restore_left=0; restore_late=0
  for n in $restore_list; do
    # on the way out there is a time limit ($restore_until): blocks not tried by then stay
    if [ -n "$restore_until" ] && [ "${SECONDS:-$(date +%s)}" -ge "$restore_until" ]; then
      restore_left=$((restore_left + 1)); restore_late=$((restore_late + 1))
    elif ! block_off "$n" online_kernel; then
      restore_left=$((restore_left + 1))
    elif { echo online_movable > "$MEMSYS/memory$n/state"; } 2>/dev/null; then
      restored=$((restored + 1))
    else
      { echo online_kernel > "$MEMSYS/memory$n/state"; } 2>/dev/null   # back where it was
      restore_left=$((restore_left + 1))
    fi
    off_block=
  done
}

# Freed graphics memory the drivers keep in their pools for reuse -> $pools_kb, empty if the
# kernel does not show it, and $pools_show for the log ("unknown" then). /proc/meminfo counts
# all of them, the GPU driver's too, as KReclaimable that is not SReclaimable. Kernels without
# that line only show the pools for screen, camera and video buffers.
read_pools() {
  pools_kb=; k_all=; k_slab=
  while read -r key value rest; do
    case $key in KReclaimable:) k_all=$value ;; SReclaimable:) k_slab=$value; break ;; esac
  done 2>/dev/null < "$MEMINFO"
  if [ -n "$k_all" ] && [ -n "$k_slab" ]; then pools_kb=$((k_all - k_slab))
  elif [ -r "$POOLF" ]; then read -r pools_kb < "$POOLF"
  elif [ -r "$POOLF_ION" ]; then read -r pools_kb < "$POOLF_ION"; fi
  case $pools_kb in ''|*[!0-9]*) pools_kb= ;; esac
  pools_show=unknown; [ -n "$pools_kb" ] && pools_show=${pools_kb}kB
}

# Gives the RAM back, with one log line, and nothing logged if there is nothing to give
# back. The GPU's page pools hold on to memory after a game closes, which keeps most blocks
# from being switched off, so the kernel is first asked to let go of what it can (dropall).
# $1 says why it runs now. A retry only empties slab and the pools (shrink), and only while
# the pools hold more than POOL_SHRINK_KB; that still drops the cache of files whose entries
# go with the slab. One pass often leaves part of the pools behind (on a Thor 635 -> 369 MB
# once), a second one emptied them in every test, so up to two more passes follow while the
# pools are still over POOL_SHRINK_KB. A retry logs only when a block came back.
restore_now() {
  restore_retry_in=0
  [ "$PLUS" = 1 ] && [ "$PLUS_ZONE" = normal ] && [ "$PLUS_RESTORE" = 1 ] || return 0
  [ "$1" = retry ] || way_back_due=
  find_restore_blocks
  [ -n "$restore_list" ] || return 0
  read_pools; pools_before=$pools_kb
  if [ "$1" != retry ]; then
    dropall
  elif [ -n "$pools_kb" ] && [ "$pools_kb" -gt "$POOL_SHRINK_KB" ]; then
    shrink
  fi
  read_pools
  passes=0
  while [ -n "$pools_kb" ] && [ "$pools_kb" -gt "$POOL_SHRINK_KB" ] && [ $passes -lt 2 ]; do
    shrink; read_pools; passes=$((passes + 1))
  done
  pools_note=
  [ -n "$pools_before" ] && [ -n "$pools_kb" ] &&
    pools_note=", graphics pools $((pools_before / 1024)) -> $((pools_kb / 1024)) MB"
  restore_blocks
  if [ "$1" != retry ]; then
    if [ $restore_left -gt 0 ]; then
      log "$1: put $restored blocks back in Movable ($restore_left refused, they stay in Normal)$pools_note"
    else
      log "$1: put $restored blocks back in Movable (0 refused)$pools_note"
    fi
  elif [ $restored -gt 0 ]; then
    log "retry: put $restored more blocks back in Movable ($restore_left still in Normal)$pools_note"
  fi
  [ $restored -gt 0 ] && log_lmkd_line
  [ $restore_left -gt 0 ] && restore_retry_in=$RESTORE_EVERY
}

# One status line per minute while an app is open.
heartbeat() {
  [ $HEARTBEAT -gt 0 ] && [ $((now - last_beat)) -ge $HEARTBEAT ] || return 0
  read_pressure
  read_io_pressure
  read_zones
  count_offline_blocks
  read_pools
  stall_ms=$(( (psi_total - beat_total) / 1000 ))
  [ $beat_total -eq 0 ] && stall_ms=0
  log "hb free ${free_kb}kB filecache ${cache_kb}kB psi_full10 ${psi_full10} stall ${stall_ms}ms drops ${drops} offline_blocks ${offline_blocks} pools ${pools_show} normal_free ${normal_free_kb}kB io_some10 ${io_some10}"
  last_beat=$now; beat_total=$psi_total
}

# Waits IDLE_POLL seconds while no watched app is open. A game can fill several GB in the first
# seconds, so every 3 seconds this looks at the memory and at how many programs were started, which
# costs next to nothing. If IDLE_DROP kB went, or some programs were started, the wait is over.
IDLE_DROP=262144
read_last_pid() { last_pid=0; { read -r _ _ _ _ last_pid < "$LOADF"; } 2>/dev/null; case $last_pid in ''|*[!0-9]*) last_pid=0 ;; esac; }
idle_nap() {
  read_memory; was_kb=${avail_kb:-0}; waited=0
  read_last_pid; first_pid=$last_pid
  while [ $waited -lt $IDLE_POLL ]; do
    step=3; [ $((IDLE_POLL - waited)) -lt 3 ] && step=$((IDLE_POLL - waited))
    nap $step; waited=$((waited + step))
    [ -f "$STOP" ] && return
    read_memory || continue
    [ $((was_kb - ${avail_kb:-0})) -ge $IDLE_DROP ] && return
    read_last_pid; new_pids=$((last_pid - first_pid))         # each wait here starts one as well
    { [ $new_pids -lt 0 ] || [ $new_pids -gt $((waited / 3 + 5)) ]; } && return
    was_kb=${avail_kb:-0}
  done
}

# ---- 7. Only one copy -----------------------------------------------------------------
# Only one copy may run. The lock is a folder because creating a folder either works or
# fails as a whole. A lock left over from before a reboot is replaced.
take_lock() {
  if ! mkdir "$LOCKD" 2>/dev/null; then
    old_pid=
    [ -r "$LOCKD/pid" ] && read -r old_pid < "$LOCKD/pid"
    if [ -z "$old_pid" ]; then          # a copy that is just starting has made the folder
      sleep 1                           # and writes its pid next: it gets a moment for that
      [ -r "$LOCKD/pid" ] && read -r old_pid < "$LOCKD/pid"
    fi
    case $old_pid in ''|*[!0-9]*) old_pid=0 ;; esac
    if is_our_copy "$old_pid"; then
      log "already running (pid $old_pid), not starting again"
      return 1
    fi
    rm -rf "$LOCKD"
    mkdir "$LOCKD" 2>/dev/null || return 1
  fi
  echo $$ > "$LOCKD/pid"
  chmod 777 "$LOCKD" 2>/dev/null; chmod 666 "$LOCKD/pid" 2>/dev/null   # so adb can clean it up
  trap cleanup EXIT
  trap 'exit 0' INT TERM HUP
  return 0
}

# Does the lock name this copy? Two copies started in the same instant, or two that both
# replace a lock left from before a reboot, can each get past take_lock. The main loop asks
# this at every check, and the copy the lock does not name stops, so one is left.
own_lock() {
  lock_pid=
  [ -r "$LOCKD/pid" ] && read -r lock_pid < "$LOCKD/pid"
  [ "$lock_pid" = $$ ]
}

# On the way out, however the script ends: a block that was switched off on its way to the
# other zone goes back on, the RAM plus moved goes back if no game is open, the notification
# watcher and the notification go, and so does the lock if it is this copy's.
cleanup() {
  # a second stop must not cut the way out short. A handler, not '' (ignore): an ignored
  # signal would be ignored by the programs started from here too, and timeout could no
  # longer stop a block that hangs.
  trap : INT TERM HUP
  [ -n "$off_block" ] && { echo "$off_back" > "$MEMSYS/memory$off_block/state"; } 2>/dev/null
  off_block=
  leave_group
  if [ -n "$zram_id" ] && own_lock; then findapp; [ -n "$app_pid" ] || zram_away; fi
  lru_back
  hold_off
  restore_on_exit
  if [ -n "$watch_pid" ]; then
    pkill -P "$watch_pid" 2>/dev/null
    kill "$watch_pid" 2>/dev/null
  fi
  [ "$NOTIFY" = on ] && [ "$note_up" = 1 ] && note_cancel
  own_lock && rm -rf "$LOCKD"
}

# Stopped after plus moved RAM and before it gave it back (Stop in the menu, the notification
# swiped away, dropcache_stop.sh): it goes back now, the way it does once the app closes, so
# the power saving can park it again. With the game still open it stays where it is, and the next
# start gives it back. A copy that is replaced by a newer one leaves it to that one. After 20
# seconds no more blocks are tried (one that is being moved still gets its 5), so a stop
# doesn't hang; those that were not tried go back at the next start.
restore_on_exit() {
  [ "$PLUS" = 1 ] && [ "$PLUS_ZONE" = normal ] && [ "$PLUS_RESTORE" = 1 ] || return 0
  [ "$way_back_due" = 1 ] || return 0     # nothing moved, or it went back already
  lock_pid=
  [ -r "$LOCKD/pid" ] && read -r lock_pid < "$LOCKD/pid"
  [ -z "$lock_pid" ] || [ "$lock_pid" = $$ ] || return 0
  findapp
  if [ -n "$app_pid" ]; then
    find_restore_blocks
    [ -n "$restore_list" ] && log "stopped while $app_name is open: the RAM stays in Normal until the next start"
    return 0
  fi
  restore_until=$(( ${SECONDS:-$(date +%s)} + 20 ))
  restore_late=0
  restore_now stopped
  restore_until=
  [ "$restore_late" -gt 0 ] && log "stopped: $restore_late blocks were not tried in time, the next start gives them back"
  return 0
}

# ---- 8. The notification --------------------------------------------------------------
# It is shown by the window program as Android's own system user, because Android does not
# show one from root. Android writes every notification that goes away into its event log,
# with the reason: 1 is a tap, 2 is a swipe. The watcher below waits on that log, so it
# costs nothing while nobody touches the notification.

# Shows the notification. The loop calls this until it is up, at most 5 times: right after a
# boot Android may not be ready yet, and the user may have switched these notifications off.
show_note() {
  note_tries=$((note_tries + 1))
  post_note
  note_shown && note_up=1
}
post_note() { if [ "$PLUS" = 1 ]; then note_post plus; else note_post basic; fi; }

# Runs in the background. A tap opens the window (dropcache_ctl.sh menu, on its own so that
# it outlives this script if Start there restarts it). A swipe stops the script the way
# dropcache_ctl.sh stop does, and the status file in the folder says why. Both run the
# installed copy of dropcache_ctl.sh in $DIR, never a file on the storage, where any app
# can write.
watch_note() {
  ctl=$DIR/dropcache_ctl.sh
  note_events | while IFS= read -r line; do
    case $line in *"|android|$NOTE_ID|"*) ;; *) continue ;; esac
    reason=${line#*"|android|$NOTE_ID|"}; reason=${reason#*,}; reason=${reason%%,*}
    case $reason in
      1)
        if [ -n "$FOLDER" ] && [ -d "$FOLDER" ] && [ -r "$ctl" ]; then
          detach sh "$ctl" menu
        else
          post_note        # the folder is gone, so there is no menu: the tap took the
        fi                 # notification away, and it is shown again
        ;;
      2)
        echo "$(stamp) closed (notification swiped away)" >> "$LOG"
        [ -r "$ctl" ] && detach sh "$ctl" note "closed (notification swiped away)"
        kill -TERM $$ 2>/dev/null
        pkill -P $$ sleep 2>/dev/null
        break
        ;;
    esac
  done
}

# ---- 9. Room for the game before it asks (EARLY_ROOM) ------------------------------------
# The apps in the background are put into a memory group of their own, the kernel is told to
# empty that group, which moves what they hold to zram, and they go back to where they were.
# They stay open, and what they need is unpacked when they are opened again.
compress_background() {
  moved_apps=0; group=$MEMCG/aynramscript
  [ $((swap_free_kb * 4)) -gt "$swap_kb" ] && [ -w "$MEMCG/cgroup.procs" ] || return 1
  [ -d "$group" ] || mkdir "$group" 2>/dev/null || return 1
  { echo 3 > "$group/memory.move_charge_at_immigrate"; } 2>/dev/null || { rmdir "$group" 2>/dev/null; return 1; }
  own_groups=
  for p in "$PROCD"/[0-9]*; do
    adj=; { read -r adj < "$p/oom_score_adj"; } 2>/dev/null
    case $adj in ''|*[!0-9]*) continue ;; esac
    [ "$adj" -ge $BACKGROUND_ADJ ] && [ "${p##*/}" != "$app_pid" ] || continue
    name=; { read -r name < "$p/cmdline"; } 2>/dev/null
    case $name in ''|zygote*|webview_zygote*|"${app_name%%:*}"*) continue ;; esac
    where=; { while IFS=: read -r _ kind path; do [ "$kind" = memory ] && where=$path; done < "$p/cgroup"; } 2>/dev/null
    case $where in
      /) { echo "${p##*/}" > "$group/cgroup.procs"; } 2>/dev/null && moved_apps=$((moved_apps + 1)) ;;
      /*) case " $own_groups " in *" $where "*) ;; *) own_groups="$own_groups $where" ;; esac ;;   # it has a group already
    esac
  done
  [ $moved_apps -gt 0 ] && empty_group "$group"
  for where in $own_groups; do empty_group "$MEMCG$where"; moved_apps=$((moved_apps + 1)); done
  leave_group
}

leave_group() {
  [ -d "$MEMCG/aynramscript" ] || return 0
  while read -r pid; do echo "$pid" > "$MEMCG/cgroup.procs"; done < "$MEMCG/aynramscript/cgroup.procs" 2>/dev/null
  rmdir "$MEMCG/aynramscript" 2>/dev/null
}

early_room() {
  [ "$EARLY_ROOM" = on ] && read_memory && [ "${avail_kb:-$EARLY_KB}" -lt $EARLY_KB ] || return 0
  was_kb=$free_kb; was_cache_kb=$cache_kb; was_swap_kb=$swap_free_kb
  compress_background
  dropnow 3 2>/dev/null || return 0
  read_memory || return 0
  kept_kb=$cache_kb; cache_at_drop_kb=$was_cache_kb; last_freed_kb=$((was_cache_kb - cache_kb))
  now=${SECONDS:-$(date +%s)}                                   # HOOK:now
  ask_until=$((now + ASK_SECS)); ask_free1=$free_kb; ask_free2=$free_kb
  log "room for the game: free ${was_kb}kB -> ${free_kb}kB  filecache ${was_cache_kb}kB -> ${cache_kb}kB  $moved_apps background apps, $(((was_swap_kb - swap_free_kb) / 1024)) MB of them compressed"
}

# ---- 10. More compressed swap (MORE_ZRAM) ------------------------------------------------
# What /proc/swaps says -> $z_name and $z_prio (Android's own zram), $z_count (how many zrams
# are in use) and $z_used_kb (how much is in the one this script made)
read_swaps() {
  z_name=; z_prio=; z_count=0; z_used_kb=
  [ -r "$SWAPSF" ] || return 1
  while read -r dev kind size used prio; do
    case $dev in "$ZDEV"/zram*) ;; *) continue ;; esac
    z_count=$((z_count + 1))
    if [ "$dev" = "$ZDEV/zram$zram_id" ]; then z_used_kb=$used
    elif [ -z "$z_name" ]; then z_name=${dev##*/}; z_prio=$prio; fi
  done < "$SWAPSF"
}

# A zram left by a copy that was stopped with a game open: it is taken over. After a reboot it
# is gone, and the number in the file means nothing.
find_zram() {
  zram_id=; boot_id=
  [ -r "$BOOTIDF" ] && read -r boot_id < "$BOOTIDF"
  [ -r "$ZRAMF" ] || return 0
  was_boot=; was_id=
  read -r was_boot was_id < "$ZRAMF"
  case $was_id in ''|0|*[!0-9]*) was_id= ;; esac
  if [ -n "$was_id" ] && [ "$was_boot" = "$boot_id" ] && [ -e "$ZBLOCK/zram$was_id" ]; then
    zram_id=$was_id
  else
    rm -f "$ZRAMF"
  fi
}

more_zram() {
  [ "$MORE_ZRAM" = on ] && [ -z "$zram_id" ] || return 0
  [ "$swap_kb" -gt 0 ] && [ $((swap_free_kb * 2)) -lt "$swap_kb" ] || return 0
  MORE_ZRAM=off                         # whatever happens now, it is tried once per app start
  read_swaps
  [ $z_count = 1 ] || return 0          # Android has no zram, or more than one already
  [ -r "$ZCTL/hot_add" ] && size=$(cat "$ZBLOCK/$z_name/size" 2>/dev/null) || size=
  case $size in ''|0|*[!0-9]*) log "second zram: this kernel can't make one"; return 0 ;; esac
  new=$(cat "$ZCTL/hot_add" 2>/dev/null)
  case $new in ''|0|*[!0-9]*) log "second zram: the kernel refused"; return 0 ;; esac
  zram_id=$new; echo "$boot_id $zram_id" > "$ZRAMF"
  algo=$(cat "$ZBLOCK/$z_name/comp_algorithm" 2>/dev/null); algo=${algo#*"["}; algo=${algo%%"]"*}
  { echo "$algo" > "$ZBLOCK/zram$zram_id/comp_algorithm"; echo "$((size / 2))K" > "$ZBLOCK/zram$zram_id/disksize"; } 2>/dev/null
  tries=0                               # Android makes the file in /dev a moment later
  while [ ! -e "$ZDEV/zram$zram_id" ] && [ $tries -lt 10 ]; do nap 0.2; tries=$((tries + 1)); done
  # A lower priority than Android's own: the kernel fills that one first. Without a number the
  # kernel gives one below all others by itself.
  prio=; case $z_prio in ''|*[!0-9]*|0|1) ;; *) prio=$((z_prio - 1)) ;; esac
  if swap_on "$ZDEV/zram$zram_id" "$prio"; then
    log "second zram on: $((size / 2048)) MB ($algo), $((swap_free_kb / 1024)) of $((swap_kb / 1024)) MB were left in Android's own"
  else
    log "second zram: Android did not accept it"
    remove_zram
  fi
}

remove_zram() {
  { echo 1 > "$ZBLOCK/zram$zram_id/reset"; echo "$zram_id" > "$ZCTL/hot_remove"; } 2>/dev/null
  zram_id=; rm -f "$ZRAMF"
}

# What is still in it goes back to RAM unpacked, so it only goes away with room for that.
zram_away() {
  [ -n "$zram_id" ] || return 0
  read_swaps; read_memory
  if [ -n "$z_used_kb" ]; then
    [ $((z_used_kb + LOW_KB)) -lt "${avail_kb:-0}" ] || return 1
    swap_off "$ZDEV/zram$zram_id" || return 1
  fi
  remove_zram
  log "second zram off"
}

# ---- 11. The kernel's newer page reclaim (MGLRU=on) ---------------------------------------
lru_on() {
  [ "$MGLRU" = on ] && [ -z "$lru_was" ] || return 0
  { read -r lru_was < "$LRUF"; } 2>/dev/null
  case $lru_was in
    0|0x0000) ;;
    '') log "MGLRU: this kernel does not have it"; MGLRU=off; return 0 ;;
    *) log "MGLRU: Android has it on already"; MGLRU=off; lru_was=; return 0 ;;
  esac
  if { echo y > "$LRUF"; } 2>/dev/null; then
    log "MGLRU on"
  else
    log "MGLRU: the kernel refused"; MGLRU=off; lru_was=
  fi
}
lru_back() {
  [ -n "$lru_was" ] || return 0
  { echo "$lru_was" > "$LRUF"; } 2>/dev/null && log "MGLRU off"
  lru_was=
}

# ---- 12. Holding the file cache (HOLD_CACHE) ----------------------------------------------
# Runs next to the main loop while the app is open, because it has to look more often and must
# not wait for a drop.
hold_on() {
  [ "$HOLD_CACHE" = on ] && [ -z "$hold_pid" ] && [ -r "$PSIF" ] && [ -w "$SWAPPYF" ] || return 0
  grep -q com.android.launcher3 "$LMKDF" 2>/dev/null || return 0
  hold_cache < /dev/null > /dev/null 2>&1 &
  hold_pid=$!
}
hold_off() {
  [ -n "$hold_pid" ] || return 0
  kill "$hold_pid" 2>/dev/null; wait "$hold_pid" 2>/dev/null
  hold_pid=
}

hold_cache() {
  was=; held=0; calm=0; home_pid=; home_adj=
  trap - EXIT; trap 'let_go; hold_end; exit 0' INT TERM HUP
  listen
  read_pressure; psi_before=$psi_total
  while [ -d "$PROCD/$app_pid" ] && [ ! -f "$STOP" ] && kill -0 $$ 2>/dev/null; do
    asked=; [ -s "$ASKEDF" ] && asked=$(cat "$ASKEDF")     # a line about the buffer comes first
    if [ "$asked" != "${asked##*MemAvailable=}" ]; then      # the killer has been at the home screen
      let_go; asked=${asked##*MemAvailable=}
      case $asked in ''|*[!0-9]*) ;; *) echo "$(stamp) the low memory killer got to the home screen with $((asked / 256)) MB available" >> "$LOG" ;; esac
      : > "$ASKEDF"; home_pid=$(home_app); home_pid=${home_pid%% *}; home_pid=${home_pid:-0}
      home_state; home_adj=$adj
    fi
    if [ -n "$home_pid" ]; then                     # it won't come back to it before Android moves it
      home_state
      if [ "$adj" = "$home_adj" ]; then hold_nap 2; continue; fi
      home_pid=; calm=0; listen; read_pressure; psi_before=$psi_total
    fi
    if read_memory && read_pressure && [ -n "$avail_kb" ]; then
      if [ $((psi_total - psi_before)) -lt 60000 ]; then calm=$((calm + 1)); else calm=0; fi
      psi_before=$psi_total
      if [ -n "$was" ]; then
        steps=$((steps + 1))
        if [ $(((psi_total - psi_start) / 1000)) -ge $HOLD_STALL_MS ]; then let_go; calm=0
        elif [ $steps -ge 20 ]; then steps=0; psi_start=$psi_total; fi
      elif [ $avail_kb -lt $HOLD_BELOW_KB ] && [ $calm -ge 4 ]; then     # not while the game loads
        if home_beside; then hold || break; else calm=-20; fi            # asked again 12 seconds later
      fi
      if [ -z "$was" ] && [ $avail_kb -gt $HOLD_NEAR_KB ]; then calm=0; hold_nap 2; continue; fi
    fi
    hold_nap 0.5
  done
  let_go; hold_end
}

# The killer writes a line to Android's log when it gets to the home screen.
listen() {
  [ -n "$ear_pid" ] && kill "$ear_pid" 2>/dev/null
  : > "$ASKEDF"
  killer_log > "$ASKEDF" 2>/dev/null &
  ear_pid=$!
}
# Is the home screen on the other screen? Only then does the game go right after it. On a handheld
# with one screen it is in the background, and closing it does nothing to the game.
home_beside() {
  beside=$(home_app); beside=${beside%% *}
  adj=; { read -r adj < "$PROCD/${beside:-0}/oom_score_adj"; } 2>/dev/null
  case $adj in ''|*[!0-9]*) return 1 ;; esac
  [ "$adj" -le $BACKGROUND_ADJ ]
}
home_state() { adj=; { read -r adj < "$PROCD/$home_pid/oom_score_adj"; } 2>/dev/null; }

hold_end() {
  [ -n "$ear_pid" ] && kill "$ear_pid" 2>/dev/null
  rm -f "$ASKEDF"
  [ $held -lt 2 ] || echo "$(stamp) file cache held $held times in all" >> "$LOG"
}

hold() {
  was=$(cat "$SWAPPYF" 2>/dev/null)      # not with read: that asks for one letter at a time, and the kernel gives this file only once
  case $was in ''|*[!0-9]*) was=; return 1 ;; esac
  if [ "$was" -ge 200 ]; then was=; return 1; fi            # Android does it already
  echo "$boot_id $was" > "$HOLDF"
  if ! { echo 200 > "$SWAPPYF"; } 2>/dev/null; then         # kernels before 5.8 take 100 at most
    was=; rm -f "$HOLDF"
    echo "$(stamp) file cache: this kernel can't hold it" >> "$LOG"
    return 1
  fi
  held=$((held + 1)); steps=0; psi_start=$psi_total
  [ $held -gt 1 ] || echo "$(stamp) file cache held: available ${avail_kb}kB free ${free_kb}kB" >> "$LOG"
}
let_go() {
  [ -n "$was" ] || return 0
  [ "$(cat "$SWAPPYF" 2>/dev/null)" = 200 ] && { echo "$was" > "$SWAPPYF"; } 2>/dev/null
  was=; rm -f "$HOLDF"
}

# Left by a copy that was killed while it held the cache. After a reboot the kernel has Android's
# own number again, and the one in the file means nothing.
find_hold() {
  hold_pid=; ear_pid=
  [ -r "$HOLDF" ] || return 0
  was_boot=; was=
  read -r was_boot was < "$HOLDF"
  case $was in *[!0-9]*) was= ;; esac
  [ "$was_boot" = "$boot_id" ] || was=
  let_go
  rm -f "$HOLDF"
}

# ---- 13. The main loop ----------------------------------------------------------------
main() {
  if [ ! -r "$TUNEF" ]; then
    echo "$(stamp) cannot start: $TUNEF is missing. Copy the whole AYNRAMSCRIPT folder again." >> "$LOG"
    return 1
  fi
  . "$TUNEF"                       # the limits and timings
  log_bytes=0
  [ -r "$LOG" ] && log_bytes=$(wc -c < "$LOG")
  case $log_bytes in ''|*[!0-9]*) log_bytes=0 ;; esac

  take_lock || return 0
  rm -f "$STOP"
  FOLDER=; [ -r "$FOLDERF" ] && read -r FOLDER < "$FOLDERF"
  read_ram
  tune
  read_config
  count_offline_blocks
  log "start v$VERSION $TUNING plus=$PLUS zone=$PLUS_ZONE restore=$PLUS_RESTORE uid=$(id -u) pid=$$ sh=${KSH_VERSION:-unknown} offline_blocks=$offline_blocks"
  log "ram ${ram_kb}kB limits ${limits} high ${HIGH_KB} cap ${CAP_KB} low ${LOW_KB}/${LOW_NEW_KB} floor ${FLOOR_KB}/${FLOOR_NEW_KB} apps $APPS"
  [ -n "$tune_note" ] && log "note: $tune_note"
  lmkd_boost=$(sed -n 's/.*ro\.lmk\.nstrat_wmark_boost_factor" *Value="\([0-9][0-9]*\)".*/\1/p' "$PERFCONF" 2>/dev/null)
  case $lmkd_boost in ''|*[!0-9]*) lmkd_boost=1 ;; esac      # lmkd's own default
  log_lmkd_line
  find_zram; use_zram=$MORE_ZRAM
  find_hold
  last_pools=-100000; lru_was=
  timeout_cmd=
  command -v timeout > /dev/null 2>&1 && timeout_cmd=timeout
  note_up=0; note_tries=0; watch_pid=
  if [ "$NOTIFY" = on ]; then
    watch_note &
    watch_pid=$!
  fi

  # The processes of the watched apps, for grep: "  pid name", the name being a package
  # from APPS, or one with a colon and more after it. Package names hold only letters,
  # digits, dots and underscores (read_config), so only the dots need a backslash.
  apps_re="^ *[0-9]+ ($(echo "$APPS" | sed 's/\./\\./g; s/ /|/g'))(:[A-Za-z0-9_.:-]*)? *\$"
  ps_names=0; ps -A -o PID,NAME 2>/dev/null | grep -q -E '^ *1 +[^ ]' && ps_names=1   # HOOK:psnames
  [ "$ps_names" = 1 ] || log "ps gives no process names here: only the process named like each app is looked for"

  app_pid=; app_name=; seen_pid=; seen_name=; checks=0; last_pass=0; off_block=
  restore_in=1; restore_why="no app open at start"; restore_retry_in=0; restore_until=; way_back_due=
  kept_kb=0; last_drop=-100000; drops=0; failed=0
  cache_at_drop_kb=0; last_freed_kb=$REREAD_KB       # no drop yet, nothing to compare with
  last_beat=-100000; beat_total=0; ask_until=

  while :; do
    if [ -f "$STOP" ]; then
      log "stopped"
      break
    fi
    if ! own_lock; then               # the lock names another copy, or it is gone (uninstall)
      [ -n "$lock_pid" ] && log "another copy holds the lock (pid $lock_pid), this one stops"
      break
    fi
    [ "$NOTIFY" = on ] && [ "$note_up" != 1 ] && [ $note_tries -lt 5 ] && show_note

    # Is a watched app open? Its pid is looked up again now and then, in case it restarted.
    checks=$((checks + 1))
    [ $((checks % RECHECK)) -eq 0 ] && app_pid=
    if [ -z "$app_pid" ] || [ ! -d "$PROCD/$app_pid" ]; then
      findapp
    fi
    # The app went to the background and Android now only keeps it cached: that counts as
    # closed, unless another watched app is open.
    if [ -n "$app_pid" ] && app_cached "$app_pid"; then
      findapp
      if [ -n "$app_pid" ] && app_cached "$app_pid"; then app_pid=; fi
    fi
    if [ -z "$app_pid" ]; then
      if [ -n "$seen_pid" ]; then                   # the app was just closed
        restore_in=2; restore_why="$seen_name closed"
        lru_back
        hold_off
      elif [ -n "$zram_id" ]; then      # one check later, so that the app's own memory is gone
        zram_away
      fi
      seen_pid=; last_pass=0
      # plus gives the RAM back one check after the app closed, once the app's own memory
      # is freed, and tries refused blocks again now and then (see restore_now).
      if [ $restore_in -gt 0 ]; then
        restore_in=$((restore_in - 1))
        [ $restore_in -eq 0 ] && restore_now "$restore_why"
      elif [ $restore_retry_in -gt 0 ]; then
        restore_retry_in=$((restore_retry_in - 1))
        [ $restore_retry_in -eq 0 ] && restore_now retry
      fi
      idle_nap
      continue
    fi

    if [ "$seen_pid" != "$app_pid" ]; then          # the app was just (re)started
      seen_pid=$app_pid; seen_name=$app_name; last_pass=0
      restore_in=0; restore_retry_in=0
      beat_total=0                # the stall in the status lines is counted from this start
      if [ "$PLUS" = 1 ]; then
        plus_now "$app_name started (pid $app_pid)"
      else
        log "$app_name started (pid $app_pid)"
      fi
      MORE_ZRAM=$use_zram
      lru_on
      hold_off; hold_on
      ask_until=
      early_room
    fi

    wait=$POLL
    if read_memory; then
      now=${SECONDS:-$(date +%s)}                               # HOOK:now
      # Back from sleep: while the handheld slept, the driver parked RAM again, Normal RAM
      # included, and once memory gets short it switches it back on as Movable. So plus
      # runs once more, right away. $last_pass is when the pass before this one ended.
      if [ "$PLUS" = 1 ] && [ $last_pass -gt 0 ] && [ $((now - last_pass)) -gt $WAKE_GAP ]; then
        plus_now "back after $((now - last_pass)) s"
      fi
      more_zram
      decide
      heartbeat
      if [ -n "$why" ]; then
        if drop_cache; then
          failed=0
        else
          failed=$((failed + 1))
          log "drop failed ($failed)"
          if [ $failed -ge 3 ]; then
            log "giving up: cannot write $DROPF"
            break
          fi
          nap 60
        fi
      fi
      # optionally check sooner while free memory is short (FAST_POLL in the tuning file)
      [ $free_kb -lt $LOW_KB ] && wait=$FAST_POLL
      [ -n "$ask_until" ] && wait=1
    fi
    # The clock once more, as this pass ends: a gap is counted from here, so that time spent
    # in the pass itself (moving blocks, the minute after a failed drop) is not taken for sleep.
    now=${SECONDS:-$(date +%s)}                                 # HOOK:now
    last_pass=$now
    nap $wait
  done
}

# The shell reads this last line as a whole before it runs it. Replacing the file while
# the script runs (an update) therefore cannot make it read half of a new version.
main "$@"; exit $?
