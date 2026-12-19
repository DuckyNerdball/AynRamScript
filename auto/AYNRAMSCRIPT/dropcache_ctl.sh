#!/system/bin/sh
# dropcache_ctl.sh - installs, starts, stops and reports. The files the user picks call this file.
#
#   start [plus] [nowindow]
#                      show the window (apps to watch, autostart), then copy the script to
#                      /data/local/tmp and (re)start it. With nowindow, or WINDOW=off in
#                      dropcache.conf, it starts straight away with the apps already set there
#   stop               stop it
#   report             write dropcache_report.txt into this folder
#   apps               write dropcache_apps.txt: package names of the apps on this device
#   autostart on|off   start it at every boot, or stop doing that
#   uninstall          stop it and remove everything outside this folder
#   update             download the newest release of this package into this folder
#   menu               the window, after a tap on the notification (the script runs this)
#   note TEXT          write TEXT into the status file (the script runs this)
#   standby            after Stop in the window: a "stopped, tap to start" notification and
#                      nothing else, until it is tapped (window) or swiped away (gone)
#
# Every command writes its result to dropcache_status.txt in this folder, so it can be
# read on the device itself with any file manager.
#
# The script that does the actual work is dropcache_body.sh. This file never touches
# memory; it only copies files, starts and stops that script, and collects information.

MEDIA=/data/media/0               # the internal storage itself, faster to search as root
SDCARD=/sdcard                    # the same storage as apps see it
case $0 in */*) HERE=${0%/*} ;; *) HERE=. ;; esac     # the folder this file is in
case $HERE in "$MEDIA"/*) HERE=$SDCARD/${HERE#"$MEDIA"/} ;; esac   # written to as apps see it
[ "$1" = update ] && [ -n "$AYNRAM_HERE" ] && HERE=$AYNRAM_HERE    # the copy an update runs from
DIR=/data/local/tmp               # the running copy lives here
BOOTF=/data/boot_start.sh         # AYN's firmware runs this file at boot, if it exists

BODY=$DIR/dropcache_body.sh
LOG=$DIR/dropcache_log.txt
STOP=$DIR/dropcache_stop
LOCKD=$DIR/dropcache.lock
CONF=$DIR/dropcache.conf
MODEF=$DIR/dropcache.mode         # remembers "plus" or "basic" from the last start
STATUS=$HERE/dropcache_status.txt
REPORT=$HERE/dropcache_report.txt
APPSF=$HERE/dropcache_apps.txt
PICKER=dropcache_picker.dex       # the app window, a small Kotlin program run with app_process
PICKER_WAIT=1800                  # seconds after which a window that hangs is stopped. The window
                                  # itself closes, as Cancel, 3 minutes after the last touch or key.
FOLDERF=$DIR/dropcache.folder     # tells the running copy where this folder is
STANDBYF=$DIR/dropcache.standby   # pid of the standby (see cmd_standby)
WINDOWF=$DIR/dropcache_window.txt # what the window said the last time, with timings
NEWERF=$DIR/dropcache.newer       # a newer copy, found while the window opens
PKGDIR=/data/data                 # one folder per installed app, if 'pm' cannot be used
REPO_URL=https://github.com/asa07-salihg/AynRamScript    # releases/latest points to the newest release
FILESF=dropcache_files.txt        # in a release zip: its files with their sha256 (tools/make_release.sh)
UPDDIR=$DIR/dropcache_update      # an update is downloaded and checked here first
UPDCTL=$DIR/dropcache_update_ctl.sh   # the copy of this file an update runs from

log() { echo "$(date '+%m-%d %T') $*" >> "$LOG"; }

# A clock in ms for timings (the last 100000 s, so it fits the shell's numbers).
now_ms() {
  t=${EPOCHREALTIME:-}
  if [ -n "$t" ]; then
    f=${t#*.}000; f=${f%"${f#???}"}
    echo $(( (${t%.*} % 100000) * 1000 + 1$f - 1000 ))
  else
    echo $(( $(date +%s) % 100000 * 1000 ))
  fi
}

# Rewrites the status file. $1 is the one line that says what just happened.
say() {
  {
    echo "AYNRAMSCRIPT"
    echo "$(date '+%Y-%m-%d %H:%M:%S')  $1"
    echo "autostart: $(autostart_state)"
    echo
    echo "This file is rewritten every time one of the files in this folder is run. After a"
    echo "reboot the script is not running, unless autostart is on."
    echo
    echo "Last lines of the log:"
    tail -n 25 "$LOG" 2>/dev/null
  } > "$STATUS" 2>/dev/null
  return 0
}

# Is the script running? -> $pid. The pid in the lock only counts if that process really
# is a copy of the script (not something else that got the same pid after a reboot).
running() {
  pid=
  [ -r "$LOCKD/pid" ] && read -r pid < "$LOCKD/pid"
  case $pid in ''|*[!0-9]*) pid=; return 1 ;; esac
  [ -r "/proc/$pid/cmdline" ] && grep -q dropcache_body "/proc/$pid/cmdline" 2>/dev/null
}

# Stops the running copy and waits until it is gone. Fine if nothing is running.
stop_running() {
  running || return 0
  old_pid=$pid
  : > "$STOP"                               # the script checks for this file
  kill -TERM "$old_pid" 2>/dev/null
  pkill -P "$old_pid" sleep 2>/dev/null     # end its current sleep so it reacts now
  waited=0
  while running && [ "$pid" = "$old_pid" ] && [ $waited -lt 40 ]; do
    sleep 1
    waited=$((waited + 1))
  done
  if running && [ "$pid" = "$old_pid" ]; then return 1; fi
  rm -f "$STOP"
  log "stopped (pid $old_pid)"
  return 0
}

# Copies the script and its tuning file to $DIR, and dropcache.conf if there is one.
install_files() {
  for file in dropcache_body.sh dropcache_tuning.sh; do
    [ -r "$HERE/$file" ] || return 1
    cp "$HERE/$file" "$DIR/$file.new" 2>/dev/null || return 1
    mv -f "$DIR/$file.new" "$DIR/$file" 2>/dev/null || return 1
    chmod 666 "$DIR/$file" 2>/dev/null      # so "adb push" can still replace it
  done
  if [ -r "$HERE/$PICKER" ]; then                # the window program also shows the notification
    cp "$HERE/$PICKER" "$DIR/$PICKER.new" 2>/dev/null && mv -f "$DIR/$PICKER.new" "$DIR/$PICKER" 2>/dev/null &&
      chmod 644 "$DIR/$PICKER" 2>/dev/null
  fi
  echo "$HERE" > "$FOLDERF" 2>/dev/null && chmod 666 "$FOLDERF" 2>/dev/null
  if [ -r "$HERE/dropcache.conf" ]; then
    cp "$HERE/dropcache.conf" "$CONF" 2>/dev/null && chmod 666 "$CONF" 2>/dev/null
  else
    rm -f "$CONF"                           # no config in the folder = defaults
  fi
  return 0
}

# How the script was last started -> $last_mode (plus or basic). Before the first start that
# is plus, which is what autostart then starts it with, so the menu and the notification of
# a copy started that way say the same.
read_last_mode() {
  last_mode=plus
  [ -r "$MODEF" ] && read -r last_mode < "$MODEF"
  [ "$last_mode" = basic ] || last_mode=plus
}

saved_mode() { read_last_mode; mode=$last_mode; }

# ---- autostart ----
# The boot file may be shared with other tools, so only our own line is ever added,
# replaced or removed.
autostart_state() {
  if grep -q dropcache_body "$BOOTF" 2>/dev/null; then echo on; else echo off; fi
}

remove_boot_line() {
  [ -f "$BOOTF" ] || return 0
  tmp=$DIR/dropcache_boot.tmp
  rm -rf "$tmp" 2>/dev/null                 # whatever an earlier run left in the way
  { grep -v dropcache_body "$BOOTF" > "$tmp"; } 2>/dev/null
  # grep could not read the boot file, or its working copy could not be written: the boot
  # file stays exactly as it is. Without the second test a copy that was never written
  # looked like "ours was the only line", and the whole file went.
  if [ $? -gt 1 ] || [ ! -f "$tmp" ]; then
    rm -f "$tmp"
    return 1
  fi
  if [ -s "$tmp" ]; then
    { cat "$tmp" > "$BOOTF"; } 2>/dev/null || { rm -f "$tmp"; return 1; }
  else
    rm -f "$BOOTF"                          # ours was the only line
  fi
  rm -f "$tmp"
  return 0
}

add_boot_line() {
  saved_mode
  remove_boot_line || return 1
  if [ "$mode" = plus ]; then
    echo "sh $BODY plus > /dev/null 2>&1 &" >> "$BOOTF" 2>/dev/null
  else
    echo "sh $BODY > /dev/null 2>&1 &" >> "$BOOTF" 2>/dev/null
  fi
}

# ---- the commands ----
hand_over() {
  say "started the newer copy in $newest_dir (version $newest_version)"
  AYNRAM_NEWEST=1 exec sh "$newest_dir/dropcache_ctl.sh" start "$@"
}

cmd_start() {
  mode=basic; nowindow=; menu=
  for arg in "$@"; do
    case $arg in plus) mode=plus ;; nowindow) nowindow=1 ;; menu) menu=1 ;; esac
  done
  if [ -z "$menu" ] && { [ -n "$nowindow" ] || [ "$(conf_value WINDOW)" = off ]; }; then
    want_window=
  else
    want_window=1
  fi
  # A newer copy on the storage takes over. Searching takes about half a second, so with a
  # window it runs alongside it: when it finds one, that window is closed and the newer
  # copy opens its own (only after an update with the old copy still there).
  t_find=$(now_ms); search=
  if [ -z "$AYNRAM_NEWEST" ]; then
    if [ -z "$want_window" ]; then
      newest_copy && hand_over "$@"
    else
      rm -f "$NEWERF"
      (
        if newest_copy; then
          echo "$newest_dir" > "$NEWERF"
          echo "$newest_version" >> "$NEWERF"
          for p in $(pidof aynramscript_picker 2>/dev/null); do kill "$p" 2>/dev/null; done
        fi
      ) &
      search=$!
    fi
  fi
  t_find=$(( $(now_ms) - t_find ))
  if [ -z "$want_window" ]; then
    window=0                       # as if Start was pressed with the apps already set
  else
    show_window
    window=$?
  fi
  if [ -n "$search" ]; then
    wait "$search"
    if [ -s "$NEWERF" ]; then
      { read -r newest_dir; read -r newest_version; } < "$NEWERF"
      rm -f "$NEWERF"
      hand_over "$@"
    fi
  fi
  if [ $window = 4 ]; then         # Check for updates: the update runs, then the window opens again
    sh "$HERE/dropcache_ctl.sh" update     # with what it said at the top (the new version's
    msg=$(sed -n '2s/^[^ ]* [^ ]*  //p' "$STATUS" 2>/dev/null)   # window, if it updated)
    export AYNRAM_NEWEST=1 AYNRAM_MSG="$msg"
    exec sh "$HERE/dropcache_ctl.sh" start "$@"
  fi
  if [ $window = 3 ]; then         # Stop in the window: stopped, with a way back in the notification
    cmd_stop || return 1
    if start_standby; then
      say "stopped. Tap the notification to start again."
    fi
    return 0
  fi
  if [ -n "$menu" ] && [ $window = 2 ]; then
    window=1; why_not="the menu could not open, nothing changed"
  fi
  if [ $window = 1 ]; then
    if [ -n "$why_not" ]; then
      say "$why_not"
    elif running; then
      read_last_mode
      say "menu closed, nothing changed. Still running (pid $pid), $last_mode. Watching $(echo "$watched" | tr ',' ' '), autostart $(autostart_state)"
    else
      say "menu closed, nothing changed. Not running: press Start to start it."
    fi
    [ -n "$menu" ] && note_back
    return 0
  fi
  [ $window = 2 ] && list_apps_file quiet
  # A folder that is not complete cannot start anything. That is said before the copy that
  # runs is stopped for it, so that copy keeps running.
  if [ ! -r "$HERE/dropcache_body.sh" ] || [ ! -r "$HERE/dropcache_tuning.sh" ]; then
    say "start failed: could not copy the script from $HERE to $DIR"
    return 1
  fi
  stop_standby
  if ! stop_running; then
    say "start failed: the running copy (pid $old_pid) did not stop. Reboot and try again."
    return 1
  fi
  if ! install_files; then
    say "start failed: could not copy the script from $HERE to $DIR"
    return 1
  fi
  echo "$mode" > "$MODEF"; chmod 666 "$MODEF" 2>/dev/null
  case $(conf_value AUTOSTART) in                     # boot follows dropcache.conf and the last start
    on) add_boot_line ;;
    off) remove_boot_line ;;
    *) [ "$(autostart_state)" = on ] && add_boot_line ;;
  esac

  if [ "$mode" = plus ]; then
    sh "$BODY" plus > /dev/null 2>&1 &
  else
    sh "$BODY" > /dev/null 2>&1 &
  fi
  waited=0
  until running || [ $waited -ge 10 ]; do
    sleep 1
    waited=$((waited + 1))
  done
  if running; then
    if [ $window = 0 ]; then
      watched_apps
      say "running (pid $pid), $mode. Watching $(echo "$watched" | tr ',' ' '), autostart $(autostart_state)"
    else
      say "running (pid $pid), $mode"
    fi
  else
    say "start failed: the script did not come up. The log lines below may say why."
    return 1
  fi
}

# A tap on the notification: the window, for the mode the script runs in now.
cmd_menu() {
  cmd statusbar collapse > /dev/null 2>&1     # the panel slides away before the window comes
  read_last_mode
  AYNRAM_NEWEST=1
  # A start that failed leaves whatever ran before running, without its notification (the
  # tap took it): it is shown again.
  cmd_start "$last_mode" menu || { note_back; return 1; }
}

# The tap took the notification away: it is shown again while the script still runs.
note_back() {
  [ "$(conf_value NOTIFY)" = off ] && return 0
  if running; then
    read_last_mode
    note_post "$last_mode"
  elif standby_pid; then
    note_post stopped
  fi
}
note_post() { t=; command -v timeout > /dev/null 2>&1 && t="timeout 30"; CLASSPATH="$DIR/$PICKER" $t app_process /system/bin --nice-name=aynramscript_status Status post "$1" > /dev/null 2>&1; }  # HOOK:note_post

# ---- the standby: after Stop in the window, the notification stays as "stopped, tap to
# start". This small loop waits on Android's event log for it (no CPU while nobody touches
# it): a tap opens the window, a swipe ends the standby too. Starting stops the standby.
note_cancel() { t=; command -v timeout > /dev/null 2>&1 && t="timeout 30"; CLASSPATH="$DIR/$PICKER" $t app_process /system/bin --nice-name=aynramscript_status Status cancel > /dev/null 2>&1; }  # HOOK:note_cancel
note_events() { exec logcat -b events -T "$(date '+%m-%d %T.000')" -s notification_canceled 2>/dev/null; }  # HOOK:note_events
detach() { ( exec < /dev/null > /dev/null 2>&1; if command -v setsid > /dev/null 2>&1; then exec setsid "$@"; else exec "$@"; fi ) & }

standby_pid() {
  spid=
  [ -r "$STANDBYF" ] && read -r spid < "$STANDBYF"
  case $spid in ''|*[!0-9]*) spid=; return 1 ;; esac
  [ -r "/proc/$spid/cmdline" ] && grep -q standby "/proc/$spid/cmdline" 2>/dev/null
}

start_standby() {
  [ "$(conf_value NOTIFY)" = off ] && return 1
  [ -r "$DIR/$PICKER" ] && [ -r "$HERE/dropcache_ctl.sh" ] || return 1
  detach sh "$HERE/dropcache_ctl.sh" standby
  return 0
}

stop_standby() {
  standby_pid || { rm -f "$STANDBYF"; return 0; }
  kill -TERM "$spid" 2>/dev/null
  waited=0
  while standby_pid && [ $waited -lt 10 ]; do
    sleep 1
    waited=$((waited + 1))
  done
  rm -f "$STANDBYF"
}

cmd_standby() {
  standby_pid && return 0                    # one is enough
  echo $$ > "$STANDBYF"; chmod 666 "$STANDBYF" 2>/dev/null
  swatch=
  trap standby_end EXIT
  trap 'exit 0' INT TERM HUP
  note_post stopped
  standby_watch &
  swatch=$!
  wait "$swatch"
}

standby_end() {
  if [ -n "$swatch" ]; then
    pkill -P "$swatch" 2>/dev/null
    kill "$swatch" 2>/dev/null
  fi
  note_cancel
  rm -f "$STANDBYF"
}

standby_watch() {
  note_events | while IFS= read -r line; do
    case $line in *"|android|7008|"*) ;; *) continue ;; esac
    reason=${line#*"|android|7008|"}; reason=${reason#*,}; reason=${reason%%,*}
    case $reason in
      1) detach sh "$HERE/dropcache_ctl.sh" menu ;;
      2) kill -TERM $$ 2>/dev/null; break ;;
    esac
  done
}

cmd_stop() {
  had_standby=
  if standby_pid; then stop_standby; had_standby=1; fi
  if ! running; then
    if [ -n "$had_standby" ]; then say "stopped"; else say "not running"; fi
  elif stop_running; then
    say "stopped"
  else
    say "stop failed: pid $old_pid is still there. A reboot stops it for sure."
    return 1
  fi
}

cmd_report() {
  apps=$(apps_of "$CONF" | tr ',' ' ')        # the apps the installed copy watches
  [ -n "$apps" ] || apps=com.droiddeck.launcher
  {
    echo "AYNRAMSCRIPT report, $(date '+%Y-%m-%d %H:%M:%S')"
    echo
    echo "== state"
    if running; then echo "running (pid $pid)"; else echo "not running"; fi
    saved_mode
    echo "last start: $mode"
    echo "autostart: $(autostart_state)"
    echo "installed: $(grep -m1 '^VERSION=' "$BODY" 2>/dev/null) $(grep -m1 '^TUNING=' "$DIR/dropcache_tuning.sh" 2>/dev/null)"
    echo
    echo "== device"
    for prop in ro.product.manufacturer ro.product.model ro.product.device ro.build.display.id ro.build.version.release ro.soc.model; do
      echo "$prop=$(getprop $prop 2>/dev/null)"
    done
    # what may stop the menu's layer: SELinux, and the domain the script runs in
    echo "selinux: $(getenforce 2>/dev/null || echo unknown), the script runs in $(tr -d '\000' < /proc/self/attr/current 2>/dev/null)"
    echo
    echo "== memory"
    grep -e '^MemTotal' -e '^MemFree' -e '^MemAvailable' -e '^Cached' -e '(file)' -e '^Swap' /proc/meminfo 2>&1
    cat /proc/pressure/memory 2>&1
    echo "memory blocks: $(ls -d /sys/devices/system/memory/memory* 2>/dev/null | wc -l), offline: $(grep -l offline /sys/devices/system/memory/memory*/state 2>/dev/null | wc -l)"
    # how the boot line splits the RAM (only these words, the line also holds the serial number)
    echo "boot memory settings: $(tr ' ' '\n' < /proc/cmdline 2>/dev/null | grep -e '^mem=' -e '^movable_node' -e '^memhp_default_state=' -e '^movablecore=' -e '^kernelcore=' -e '^memmap=' | tr '\n' ' ')"
    echo "memory blocks by state and zones:"
    for b in /sys/devices/system/memory/memory*; do
      [ -r "$b/state" ] || continue
      echo "$(cat "$b/state" 2>/dev/null) $(cat "$b/valid_zones" 2>/dev/null)"
    done | sort | uniq -c
    echo
    echo "== zones and watermarks (what lmkd compares free memory with)"
    grep -e '^Node' -e 'pages free' -e ' min ' -e ' low ' -e ' high ' -e ' present' -e ' managed' -e 'protection' -e 'nr_free_cma' /proc/zoneinfo 2>&1
    echo "watermark_scale_factor=$(cat /proc/sys/vm/watermark_scale_factor 2>&1) min_free_kbytes=$(cat /proc/sys/vm/min_free_kbytes 2>&1)"
    echo "-- vendor lmkd settings"
    grep -o 'Name="ro\.lmk\.[a-z_]*" *Value="[^"]*"' /vendor/etc/perf/perfconfigstore.xml 2>&1
    echo
    echo "== graphics memory (what can keep the RAM from going back)"
    echo "freed graphics memory kept in the pools: $(cat /sys/kernel/dma_heap/total_pools_kb 2>/dev/null || echo unknown) kB"
    if command -v timeout > /dev/null 2>&1; then
      timeout 20 dumpsys meminfo 2>/dev/null | grep -e 'DMA-BUF' -e 'GPU:' -e 'Lost RAM' -e 'ZRAM'
    else
      dumpsys meminfo 2>/dev/null | grep -e 'DMA-BUF' -e 'GPU:' -e 'Lost RAM' -e 'ZRAM'
    fi
    echo
    echo "== developer options and what Android may close"
    for key in development_settings_enabled settings_enable_monitor_phantom_procs always_finish_activities; do
      echo "$key=$(settings get global $key 2>/dev/null)"
    done
    echo "max_phantom_processes=$(device_config get activity_manager max_phantom_processes 2>/dev/null)"
    echo
    echo "== dropcache.conf"
    if [ -r "$CONF" ]; then cat "$CONF"; else echo "(none, defaults in use)"; fi
    echo
    echo "== why Android last closed the watched apps"
    for app in $apps; do
      echo "-- $app"
      if command -v timeout > /dev/null 2>&1; then
        timeout 10 dumpsys activity exit-info "$app" 2>&1 | head -n 60
      else
        dumpsys activity exit-info "$app" 2>&1 | head -n 60
      fi
    done
    echo
    echo "== recent kills (who closed what, newest last)"
    logcat -d -b events 2>/dev/null | grep -e 'am_kill' | tail -n 30
    logcat -d 2>/dev/null | grep -i -e 'lowmemorykiller' -e 'lmkd' -e 'phantom' | grep -v 'avc:' | tail -n 30
    echo
    echo "== the window, last time (with timings)"
    cat "$WINDOWF" 2>/dev/null || echo "not opened yet"
    echo
    echo "== log"
    cat "$LOG" 2>&1
  } > "$REPORT" 2>&1
  say "report written to $REPORT"
}

# Version of the copy in folder $1 as a number that sorts: 8.6 -> 8006000, 8.5.1 -> 8005001.
version_key() {
  sed -n 's/^VERSION=//p' "$1/dropcache_body.sh" 2>/dev/null | head -n 1 |
    awk -F. '$1 ~ /^[0-9]+$/ { printf "%d\n", $1 * 1000000 + $2 * 1000 + $3 }'
}

# Is there a newer copy of this folder on the internal storage? The whole storage is searched
# except Android/, as root through $MEDIA when that can be read, else through $SDCARD.
# -> $newest_dir and $newest_version (0 = yes, 1 = this copy is the newest or the only one)
newest_copy() {
  own=$(version_key "$HERE"); [ -n "$own" ] || own=0
  if ls "$MEDIA" > /dev/null 2>&1; then root=$MEDIA; else root=$SDCARD; fi
  best=$(find "$root" -path "$root/Android" -prune -o -name dropcache_ctl.sh -print 2>/dev/null |
    while IFS= read -r found; do
      dir=${found%/*}
      case $dir in "$MEDIA"/*) dir=$SDCARD/${dir#"$MEDIA"/} ;; esac
      key=$(version_key "$dir")
      [ -n "$key" ] && [ "$key" -gt "$own" ] && echo "$key $dir"
    done | sort -n | tail -n 1)
  [ -n "$best" ] || return 1
  newest_dir=${best#* }
  newest_version=$(sed -n 's/^VERSION=//p' "$newest_dir/dropcache_body.sh" | head -n 1)
  return 0
}

# The value of $1 (AUTOSTART, WINDOW or NOTIFY) in the dropcache.conf of this folder: on, off
# or nothing. Read the way the script itself reads that file: a line with anything else as
# its value does not count, and of the lines that do, the last one wins.
conf_value() {
  sed -n "s/^ *$1 *= *//p" "$HERE/dropcache.conf" 2>/dev/null | tr -d '\r' | sed 's/#.*//; s/ *$//' |
    grep -x -e on -e off | tail -n 1
}

# The apps the dropcache.conf $1 lists, again as the script reads them: the last APPS line
# that holds nothing but package names and names at least one. -> commas, or nothing
apps_of() {
  sed -n 's/^ *APPS *= *//p' "$1" 2>/dev/null | tr -d '\r' | sed 's/#.*//' | grep -v '[^A-Za-z0-9._, ]' |
    tr ' ' ',' | tr -s ',' | sed 's/^,//; s/,$//' | grep . | tail -n 1
}

# The apps the file in this folder lists, or the default. -> $watched (commas)
watched_apps() {
  watched=$(apps_of "$HERE/dropcache.conf")
  [ -n "$watched" ] || watched=com.droiddeck.launcher
}

# Sets $1=$2 in the dropcache.conf of this folder. Without that file, it starts from
# dropcache.conf.example. The line takes the place of the "#$1=" example line if there is
# one; every other line stays as it is. An empty $2 takes the line out (the default applies).
set_conf() {
  conf=$HERE/dropcache.conf
  if [ ! -f "$conf" ]; then
    if [ -r "$HERE/dropcache.conf.example" ]; then
      cp "$HERE/dropcache.conf.example" "$conf" 2>/dev/null || return 1
    else
      : > "$conf" 2>/dev/null || return 1
    fi
  fi
  awk -v key="$1" -v value="$2" '
    $0 ~ "^[ \t]*" key "[ \t]*=" { next }
    !done && $0 ~ "^[ \t]*#[ \t]*" key "[ \t]*=" { if (value != "") print key "=" value; else print; done = 1; next }
    { print }
    END { if (!done && value != "") print key "=" value }
  ' "$conf" > "$conf.new" 2>/dev/null && mv -f "$conf.new" "$conf" 2>/dev/null
}

# The window: the apps on the handheld with the watched ones ticked, and the autostart
# switch. Start writes both into dropcache.conf. -> 0 after Start, 1 after Cancel (or when
# it can't go on; $why_not says why), 2 when the window can't be shown on this device,
# 3 after Stop, 4 after Check for updates. $AYNRAM_MSG, if set, is shown at the top.
# Then the window's own notes go into the log, so a report shows why.
show_window() {
  why_not=
  if pidof aynramscript_picker > /dev/null 2>&1; then
    why_not="the menu is already open"
    return 1
  fi
  if [ ! -r "$HERE/$PICKER" ]; then          # only the .sh files were copied, for example
    log "no menu: $PICKER is missing in $HERE, starting without it"
    return 2
  fi
  # by way of a second file, so that a notification being posted from the old copy at this
  # moment never reads a half-written one
  if ! { cp "$HERE/$PICKER" "$DIR/$PICKER.new" && mv -f "$DIR/$PICKER.new" "$DIR/$PICKER"; } 2>/dev/null; then
    log "no menu: could not copy $PICKER to $DIR, starting without it"
    return 2
  fi
  chmod 644 "$DIR/$PICKER" 2>/dev/null
  watched_apps
  auto=$(conf_value AUTOSTART)
  case $auto in on|off) ;; *) auto=$(autostart_state) ;; esac
  state=                            # the dot in the window: empty = not running
  if running; then read_last_mode; state=$last_mode; fi
  switch=${state:-$mode}            # the Basic / Plus switch: as it runs, else as this file starts
  limit=
  command -v timeout > /dev/null 2>&1 && limit="timeout $PICKER_WAIT"
  t_window=$(now_ms)
  version=$(sed -n 's/^VERSION=//p' "$HERE/dropcache_body.sh" 2>/dev/null | head -n 1)
  # MENU=layer in dropcache.conf: the menu goes straight to its layer, without trying a window
  menu_kind=$(sed -n 's/^ *MENU *= *//p' "$HERE/dropcache.conf" 2>/dev/null | tr -d '\r' | sed 's/#.*//; s/ *$//' |
              grep -x layer | tail -n 1)
  output=$(AYNRAM_MENU=$menu_kind CLASSPATH="$DIR/$PICKER" $limit app_process /system/bin --nice-name=aynramscript_picker Picker \
           "$watched" "$auto" "$state" "$switch" "$version" "$AYNRAM_MSG" 2>/dev/null | tr -d '\r')
  {
    echo "$(date '+%m-%d %T') the window, from $HERE"
    echo "waited for the search for a newer copy: ${t_find:-0} ms, app_process started at clock $(( t_window % 100000000 ))"
    echo "window open until the answer: $(( $(now_ms) - t_window )) ms"
    printf '%s\n' "$output" | sed -n 's/^# /  /p' | head -n 60
  } > "$WINDOWF" 2>/dev/null
  chmod 666 "$WINDOWF" 2>/dev/null                 # so it can be read with adb too
  answer=$(printf '%s\n' "$output" | grep -v '^# ' | tail -n 1)
  case $answer in
    CANCEL)
      # The menu was up and then failed (it says "crash" and answers Cancel): nothing
      # changes, and the log shows what it said.
      case $output in *"crash:"*) log "the menu closed with an error, nothing changed. What it said:"; window_notes ;; esac
      return 1 ;;
    STOP) return 3 ;;
    UPDATE) return 4 ;;
    APPS|"APPS "*) ;;
    *)
      [ -s "$NEWERF" ] && return 2                  # closed because a newer copy takes over
      log "no menu (${answer:-no answer}), starting without it. What the menu said:"
      window_notes
      return 2 ;;
  esac
  output=$(printf '%s\n' "$output" | grep -v '^# ')
  picked=${answer#APPS}; picked=${picked# }
  picked_auto=$(printf '%s\n' "$output" | sed -n 's/^AUTOSTART //p' | tail -n 1)
  picked_mode=$(printf '%s\n' "$output" | sed -n 's/^MODE //p' | tail -n 1)
  case $picked in
    *[!A-Za-z0-9._,]*) why_not="start failed: the menu gave back something that is not a package name"; return 1 ;;
  esac
  if ! set_conf APPS "$picked"; then
    why_not="start failed: could not write $HERE/dropcache.conf"
    return 1
  fi
  case $picked_auto in on|off) set_conf AUTOSTART "$picked_auto" ;; esac
  case $picked_mode in plus|basic) mode=$picked_mode ;; esac     # the Basic / Plus switch
  return 0
}

# What the menu said along the way (in $output), into the log.
window_notes() {
  printf '%s\n' "$output" | sed -n 's/^# /  /p' | head -n 40 | while IFS= read -r line; do log "$line"; done
}

# Writes dropcache_apps.txt: the package names of the installed apps. For handhelds where
# the window can't be shown. $1 = quiet: no status line when it worked.
list_apps_file() {
  installed=$(pm list packages -3 2>/dev/null | sed -n 's/^package://p' | tr -d '\r' | sort)
  title="The apps you installed, by package name:"
  if [ -z "$installed" ]; then              # 'pm' did not answer: use the app data folders
    installed=$(ls "$PKGDIR" 2>/dev/null | sort)
    title="All apps on this device, by package name:"
  fi
  if [ -z "$installed" ]; then
    [ "$1" = quiet ] || say "apps failed: could not read the list of installed apps"
    return 1
  fi
  {
    echo "AYNRAMSCRIPT apps, $(date '+%Y-%m-%d %H:%M:%S')"
    echo
    echo "The window for picking apps can't be shown on this device. To have the script watch"
    echo "apps other than DroidDeck: copy dropcache.conf.example to dropcache.conf, write"
    echo "their package names from the list below into the APPS line, separated by commas,"
    echo "then start again with dropcache_run_plus.sh. For example:"
    echo
    echo "APPS=com.droiddeck.launcher,another.package.name"
    echo
    echo "The script only acts while one of them is open. Only DroidDeck has been tested."
    echo
    echo "$title"
    printf '%s\n' "$installed" | sed 's/^/  /'
  } > "$APPSF" 2>&1
  [ "$1" = quiet ] || say "app list written to $APPSF"
}

cmd_apps() {
  list_apps_file
}

cmd_autostart() {
  case $1 in
    on)
      if ! install_files; then
        say "autostart failed: could not copy the script from $HERE to $DIR"
        return 1
      fi
      if add_boot_line; then
        say "autostart switched on ($mode). It follows the way you last started the script."
      else
        say "autostart failed: cannot write $BOOTF on this firmware"
        return 1
      fi ;;
    off)
      if remove_boot_line; then
        say "autostart switched off"
      else
        say "autostart: cannot change $BOOTF, nothing changed"
        return 1
      fi ;;
    *)
      echo "usage: dropcache_ctl.sh autostart on|off" ;;
  esac
}

cmd_uninstall() {
  stop_standby
  stopped=1; stop_running || stopped=
  boot_clean=1; remove_boot_line || boot_clean=
  rm -rf "$LOCKD"                 # a copy that did not stop finds its lock gone and ends itself
  rm -f "$BODY" "$BODY.new" "$DIR/dropcache_tuning.sh" "$DIR/dropcache_tuning.sh.new" \
        "$CONF" "$MODEF" "$LOG" "$LOG.tmp" "$STOP" "$DIR/$PICKER" "$DIR/$PICKER.new" "$FOLDERF" \
        "$STANDBYF" "$WINDOWF" "$NEWERF" "$DIR/dropcache_boot.tmp" "$UPDCTL"
  rm -rf "$UPDDIR"
  if [ -z "$boot_clean" ]; then
    say "uninstalled, but the autostart line in $BOOTF could not be taken out. Remove that line by hand."
    return 1
  elif [ -z "$stopped" ]; then
    say "uninstalled. The copy that was running (pid $old_pid) did not stop at once; it ends within half a minute, or with a reboot."
  else
    say "uninstalled. Nothing of it is left on the system; this folder can be deleted."
  fi
}

# ---- update ----
# Only when dropcache_update.sh is picked, never by itself. The newest release is the one
# releases/latest points to. Its zip for this package is downloaded, the same zip as on the
# release page, and unpacked by the app window's program, as Android has no unzip. Every file
# has to match its sha256 in dropcache_files.txt and, for a .sh file, pass "sh -n" before any
# file in this folder is replaced. dropcache.conf is never touched. This file replaces itself
# too, so it first runs from a copy in $DIR.

# A version as a number that sorts: 8.6 -> 8006000, 8.5.1 -> 8005001.
key_of() {
  echo "$1" | awk -F. '$1 ~ /^[0-9]+$/ { printf "%d\n", $1 * 1000000 + $2 * 1000 + $3 }'
}

sha256_of() {
  { sha256sum "$1" 2>/dev/null || toybox sha256sum "$1" 2>/dev/null; } | head -n 1 | cut -d ' ' -f 1
}

# Unpacks the files in AYNRAMSCRIPT/ of zip $1 into folder $2 (tools/picker/Unzip.kt). The
# program runs from a copy in $UPDDIR, as the window's runs from one in $DIR.
unzip_release() { cp "$HERE/$PICKER" "$UPDDIR/unzip.dex" 2>/dev/null && chmod 644 "$UPDDIR/unzip.dex" && { t=; command -v timeout > /dev/null 2>&1 && t="timeout 120"; CLASSPATH="$UPDDIR/unzip.dex" $t app_process /system/bin --nice-name=aynramscript_unzip Unzip "$1" "$2" > /dev/null 2>&1; }; }  # HOOK:unzip

# Says why the update stopped and leaves everything as it was.
update_failed() {
  rm -rf "$UPDDIR"
  log "update failed: $1"
  say "update failed: $1. Nothing was changed."
  return 1
}

cmd_update() {
  if [ -z "$AYNRAM_HERE" ]; then
    cp "$HERE/dropcache_ctl.sh" "$UPDCTL" 2>/dev/null || { say "update failed: could not copy dropcache_ctl.sh to $DIR"; return 1; }
    export AYNRAM_HERE="$HERE"
    exec sh "$UPDCTL" update
  fi
  unset AYNRAM_HERE
  own=$(sed -n 's/^VERSION=//p' "$HERE/dropcache_body.sh" 2>/dev/null | head -n 1)
  package=$(sed -n 's/^TUNING=//p' "$HERE/dropcache_tuning.sh" 2>/dev/null | head -n 1)   # 16gb, 12gb, 8gb or auto
  case $package in *[!0-9a-z]*) package= ;; esac
  [ -n "$own" ] && [ -n "$package" ] || update_failed "dropcache_body.sh or dropcache_tuning.sh is missing in $HERE, update by hand" || return 1
  command -v curl > /dev/null 2>&1 || update_failed "this firmware has no curl, update by hand" || return 1
  location=$(curl -sSI --max-time 20 "$REPO_URL/releases/latest" 2>/dev/null | tr -d '\r' | sed -n 's/^[Ll]ocation: *//p' | tail -n 1)
  latest=${location##*/}
  case $latest in
    ''|*[!0-9.]*) update_failed "could not reach GitHub (Wi-Fi off?)" ; return 1 ;;
  esac
  if [ "$(key_of "$latest")" -le "$(key_of "$own")" ]; then
    log "update: $own is up to date (newest release $latest)"
    say "up to date: this is $own and the newest release is $latest"
    return 0
  fi

  zip=AynRamScript-$package.zip
  new=$UPDDIR/files
  rm -rf "$UPDDIR"
  mkdir -p "$new" 2>/dev/null || update_failed "could not make $new" || return 1
  curl -fsSL --max-time 300 -o "$UPDDIR/$zip" "$REPO_URL/releases/download/$latest/$zip" < /dev/null > /dev/null 2>&1 ||
    update_failed "could not download $zip of $latest" || return 1
  unzip_release "$UPDDIR/$zip" "$new" || update_failed "could not unpack $zip" || return 1
  head -n 1 "$new/$FILESF" 2>/dev/null | grep -qx "# AynRamScript files, package $package, version $latest" ||
    update_failed "$zip of $latest has no file list for the $package package" || return 1
  names=; problem=
  while read -r sum name; do
    case $sum in ''|'#'*) continue ;; esac
    case $name in ''|.*|*[!A-Za-z0-9._-]*|dropcache.conf|"$FILESF") problem="the file list names \"$name\""; break ;; esac
    case $sum in *[!0-9a-f]*) problem="the file list has a bad sum for $name"; break ;; esac
    [ ${#sum} -eq 64 ] || { problem="the file list has a bad sum for $name"; break; }
    [ -f "$new/$name" ] || { problem="$name is not in $zip"; break; }
    [ "$(sha256_of "$new/$name")" = "$sum" ] || { problem="$name did not match its sha256"; break; }
    case $name in
      *.sh) sh -n "$new/$name" 2>/dev/null || { problem="$name did not pass sh -n"; break; } ;;
    esac
    names="$names $name"
  done < "$new/$FILESF"
  [ -z "$problem" ] || update_failed "$problem" || return 1
  for need in dropcache_body.sh dropcache_ctl.sh dropcache_tuning.sh; do
    case " $names " in *" $need "*) ;; *) update_failed "$need is not in the file list of $latest" ; return 1 ;; esac
  done
  [ "$(sed -n 's/^VERSION=//p' "$new/dropcache_body.sh" | head -n 1)" = "$latest" ] ||
    update_failed "the downloaded script is not version $latest" || return 1

  # Every file is there and checked: now they replace the ones in this folder.
  for name in $names $FILESF; do
    { cp "$new/$name" "$HERE/$name.new" && mv -f "$HERE/$name.new" "$HERE/$name"; } 2>/dev/null || {
      rm -f "$HERE/$name.new"; rm -rf "$UPDDIR"
      log "update stopped half way: could not write $name in $HERE"
      say "update stopped half way: could not write $name in $HERE. Pick dropcache_update.sh again."
      return 1
    }
  done
  rm -rf "$UPDDIR"
  log "update: $own -> $latest ($package package)"

  # The new version takes over the way the old one ran.
  if running; then
    read_last_mode
    AYNRAM_NEWEST=1 sh "$HERE/dropcache_ctl.sh" start "$last_mode" nowindow
    if running; then
      say "updated from $own to $latest and started again (pid $pid), $last_mode"
    else
      say "updated from $own to $latest, but it did not start again. The log lines below may say why."
      return 1
    fi
  elif [ "$(autostart_state)" = on ]; then
    sh "$HERE/dropcache_ctl.sh" autostart on
    say "updated from $own to $latest. It is not running now. Autostart starts the new version at the next boot."
  else
    say "updated from $own to $latest. Pick dropcache_run_plus.sh to start it."
  fi
}

case $1 in
  start)     cmd_start "$2" "$3" ;;
  menu)      cmd_menu ;;
  standby)   cmd_standby ;;
  note)      say "$2" ;;
  stop)      cmd_stop ;;
  report)    cmd_report ;;
  apps)      cmd_apps ;;
  autostart) cmd_autostart "$2" ;;
  uninstall) cmd_uninstall ;;
  update)    cmd_update ;;
  *) echo "usage: dropcache_ctl.sh start [plus] [nowindow] | stop | report | apps | autostart on|off | uninstall | update" ;;
esac
