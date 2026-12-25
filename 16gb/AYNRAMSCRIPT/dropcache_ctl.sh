#!/system/bin/sh
# dropcache_ctl.sh - installs, starts, stops and reports. The files the user picks call this file.
#
#   start [plus] [nowindow] [lock]
#                      show the window (apps to watch, autostart), then copy the script to
#                      /data/local/tmp and (re)start it. With nowindow, or WINDOW=off in
#                      dropcache.conf, it starts straight away with the apps already set there.
#                      With lock, which the start files add, this folder is locked too (see
#                      "the lock")
#   stop               stop it
#   report             write dropcache_report.txt into this folder
#   apps               write dropcache_apps.txt: package names of the apps on this device
#   autostart on|off   start it at every boot, or stop doing that
#   uninstall          stop it, unlock this folder and remove everything outside it
#   unlock             unlock this folder, for apps that start the script and keep its folder.
#                      A start with lock locks it again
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
#
# Where it runs from. A start copies this file to /data/local/tmp too, where no app can
# write, and from then on the start files run that copy (the installed one) instead of
# looking for this file on the storage, where any app can put a file. The installed copy
# works with the folder it was installed from, and only takes another copy of the script
# that it finds on the storage if every file of it is the official release on GitHub (see
# "other copies"). Run by path from a folder (another app that starts the script, or adb),
# this file uses that folder, as asked, and never switches to another one.

MEDIA=/data/media/0               # the internal storage itself, faster to search as root
SDCARD=/sdcard                    # the same storage as apps see it
EMULATED=/storage/emulated/0      # and its other name
DIR=/data/local/tmp               # the running copy lives here
case $0 in */*) HERE=${0%/*} ;; *) HERE=. ;; esac     # the folder this file is in
case $HERE in /*) ;; *) HERE=$(cd "$HERE" 2>/dev/null && pwd) ;; esac   # run from inside it: its full path
[ "$1" = update ] && [ -n "$AYNRAM_HERE" ] && HERE=$AYNRAM_HERE    # the copy an update runs from
SELF=$0
INSTALLED=
if [ "$0" = "$DIR/dropcache_ctl.sh" ]; then        # the installed copy, and the folder it came from
  INSTALLED=1; HERE=
  [ -r "$DIR/dropcache.folder" ] && read -r HERE < "$DIR/dropcache.folder"
fi
# A folder on the internal storage has three names. It is always kept as /sdcard/..., so that
# it is known again (the locked folder, for example) whichever name a start came with.
as_sdcard() {
  case $1 in
    "$MEDIA"/*) echo "$SDCARD/${1#"$MEDIA"/}" ;;
    "$EMULATED"/*) echo "$SDCARD/${1#"$EMULATED"/}" ;;
    *) echo "$1" ;;
  esac
}
HERE=$(as_sdcard "$HERE")
LRUF=/sys/kernel/mm/lru_gen/enabled   # the kernel's newer page reclaim (MGLRU)
LMKDF=/system/bin/lmkd                # Android's low memory killer (HOLD_CACHE)
BOOTF=/data/boot_start.sh         # AYN's firmware runs this file at boot, if it exists
umask 022                         # what it writes can be read by apps and over adb

BODY=$DIR/dropcache_body.sh
LOG=$DIR/dropcache_log.txt
STOP=$DIR/dropcache_stop
LOCKD=$DIR/dropcache.lock
CONF=$DIR/dropcache.conf
MODEF=$DIR/dropcache.mode         # remembers "plus" or "basic" from the last start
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
STAGE=$DIR/dropcache_stage        # the files of a folder, copied here first and used from here
INSTF=$DIR/dropcache.installed    # sha256 of the files installed, and where they came from
LOCKF=$DIR/dropcache.locked       # the locked folder, and its owners and modes from before
REJECTF=$DIR/dropcache.rejected   # copies on the storage already found not to be the release
CODE="dropcache_ctl.sh dropcache_body.sh dropcache_tuning.sh $PICKER"   # what runs as root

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

# Where this file writes into the folder. That is the folder itself, or, while it is locked
# (see "the lock"), the same folder on the storage's own layer, where root can still write.
# -> $W, and the status, report and app list files in it
set_paths() {
  W=$HERE
  if folder_locked && [ "$lk" = "$HERE" ]; then W=$(lower_of "$HERE") || W=$HERE; fi
  if [ -n "$W" ]; then
    STATUS=$W/dropcache_status.txt; REPORT=$W/dropcache_report.txt; APPSF=$W/dropcache_apps.txt
  else
    STATUS=/dev/null; REPORT=/dev/null; APPSF=/dev/null   # the installed copy, its folder unknown
  fi
}

sha256_of() {
  { sha256sum "$1" 2>/dev/null || toybox sha256sum "$1" 2>/dev/null; } | head -n 1 | cut -d ' ' -f 1
}

# Copies the files of folder $1 that run as root to $STAGE, right away, so that what is checked
# and installed later is this copy, not the folder, which an app could change in between.
# 1 = the script itself or its tuning file is not there.
stage_copy() {
  rm -rf "$STAGE"
  mkdir -p "$STAGE" 2>/dev/null || return 1
  for file in $CODE; do
    [ -r "$1/$file" ] || continue
    cp "$1/$file" "$STAGE/$file" 2>/dev/null || return 1
  done
  [ -r "$STAGE/dropcache_body.sh" ] && [ -r "$STAGE/dropcache_tuning.sh" ]
}

# Installs the files in folder $1 ($STAGE, or the files of a checked release) to $DIR, notes
# their sha256 and $HERE as the folder they came from, and copies dropcache.conf. $1 = $DIR:
# only the folder and the config.
install_files() {
  if [ "$1" != "$DIR" ]; then
    for file in dropcache_body.sh dropcache_tuning.sh; do
      [ -r "$1/$file" ] || return 1
    done
    for file in $CODE; do
      [ -r "$1/$file" ] || continue          # the window program can be missing (only the .sh files copied)
      cp "$1/$file" "$DIR/$file.new" 2>/dev/null || return 1
      mv -f "$DIR/$file.new" "$DIR/$file" 2>/dev/null || return 1
      chmod 644 "$DIR/$file" 2>/dev/null
    done
    chmod 666 "$BODY" "$DIR/dropcache_tuning.sh" 2>/dev/null     # so "adb push" can still replace them
    for file in $CODE; do
      [ -r "$1/$file" ] && echo "$(sha256_of "$DIR/$file")  $file"
    done > "$INSTF" 2>/dev/null
  fi
  echo "$HERE" > "$FOLDERF" 2>/dev/null && chmod 666 "$FOLDERF" 2>/dev/null
  chmod 644 "$LOG" 2>/dev/null              # readable over adb, also when an older version made it
  if [ -r "$HERE/dropcache.conf" ]; then
    cp "$HERE/dropcache.conf" "$CONF" 2>/dev/null && chmod 666 "$CONF" 2>/dev/null
  else
    rm -f "$CONF"                           # no config in the folder = defaults
  fi
  return 0
}

# Are the files of folder $1 that run as root still the ones installed from it? 1 = one of
# them changed or is gone, or there is one that is not installed.
same_as_installed() {
  [ -s "$INSTF" ] || return 1
  for file in $CODE; do
    [ ! -f "$1/$file" ] || grep -q "  $file\$" "$INSTF" || return 1
  done
  while read -r sum file; do
    [ "$(sha256_of "$1/$file")" = "$sum" ] || return 1
  done < "$INSTF"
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

# ---- the lock ----
# Any app can change or replace files on the storage, without asking for a permission, and
# Run script as Root runs the start files in this folder as root. So a start from those files
# locks the folder on the storage's own layer. Its files and the folder belong to root and
# can only be read. Apps reach the storage through Android's media service, which then cannot
# write there either. dropcache.conf stays the user's, to change by hand. The script never
# runs it, it only reads values from it. The status, report and app list files are only
# written by the script (as root, through the storage's own layer) and never run either.
# Uninstall (or "dropcache_ctl.sh unlock", run as root) puts the owners and modes back the
# way they were. No setting in dropcache.conf can do that, as any app can write that file.
# One folder is locked at a time.
lock_one() { chown 0:0 "$1" && chmod "$2" "$1"; }                       # HOOK:lockone
unlock_one() { chown "$2" "$1" && chmod "$3" "$1"; }                    # HOOK:unlockone

# A folder as apps see it, on the storage's own layer (/sdcard/... -> /data/media/0/...).
lower_of() {
  case $1 in
    "$SDCARD"/*) echo "$MEDIA/${1#"$SDCARD"/}" ;;
    *) return 1 ;;
  esac
}

# Is a folder locked? -> $lk, and $lk_owner and $lk_mode it had before
folder_locked() {
  lk=; lk_owner=; lk_mode=
  [ -r "$LOCKF" ] || return 1
  read -r lk_owner lk_mode lk < "$LOCKF"
  lk=$(as_sdcard "$lk")            # 9.4 could note it by another name
  [ -n "$lk" ]
}

# Locks $HERE. 0 = locked now. A file in the way, or a folder outside the internal storage
# (an SD card), leaves it as it is, and the log says why.
lock_folder() {
  [ -n "$HERE" ] || return 1
  if folder_locked && [ "$lk" != "$HERE" ]; then unlock_folder; fi
  low=$(lower_of "$HERE") && [ -d "$low" ] || { log "folder not locked: $HERE is not on the internal storage"; return 1; }
  if ! folder_locked; then
    # how it is now, written down before anything changes
    { stat -c '%u:%g %a' "$low" | tr '\n' ' '; echo "$HERE"
      for f in "$low"/*; do [ -f "$f" ] && stat -c '%u:%g %a %n' "$f"; done; } > "$LOCKF" 2>/dev/null
    folder_locked || { rm -f "$LOCKF"; log "folder not locked: cannot read $low"; return 1; }
    # dropcache.conf has to be there now, as no file can be made in the folder later
    if [ ! -f "$low/dropcache.conf" ]; then
      { cp "$low/dropcache.conf.example" "$low/dropcache.conf" || : > "$low/dropcache.conf"; } 2>/dev/null
      unlock_one "$low/dropcache.conf" "$lk_owner" 660 2>/dev/null
    fi
  fi
  failed=
  for f in "$low"/*; do
    [ -f "$f" ] || continue
    case ${f##*/} in dropcache.conf|dropcache_status.txt|dropcache_report.txt|dropcache_apps.txt) continue ;; esac
    lock_one "$f" 444 2>/dev/null || failed=1
  done
  lock_one "$low" 555 2>/dev/null || failed=1
  if [ -n "$failed" ]; then
    unlock_folder
    log "folder not locked: could not change the owner of the files in $low"
    return 1
  fi
  set_paths
  return 0
}

# Puts the locked folder back the way it was. Files made while it was locked get the owner of
# the folder and mode 660, like the others.
unlock_folder() {
  folder_locked || return 0
  low=$(lower_of "$lk")
  if [ -n "$low" ] && [ -d "$low" ]; then
    unlock_one "$low" "$lk_owner" "$lk_mode" 2>/dev/null
    for f in "$low"/*; do
      [ -f "$f" ] || continue
      saved=$(awk -v f="$f" 'NR > 1 { p = $0; sub(/^[^ ]* [^ ]* /, "", p); if (p == f) { print $1, $2; exit } }' "$LOCKF" 2>/dev/null)
      [ -n "$saved" ] || saved="$lk_owner 660"
      unlock_one "$f" ${saved% *} ${saved#* } 2>/dev/null
    done
    log "folder unlocked: $lk"
  fi
  rm -f "$LOCKF"
  set_paths
}

# Gives a file that root made in the locked folder back to the user, who keeps changing it.
users_file() {
  folder_locked && [ "$lk" = "$HERE" ] && unlock_one "$1" "$lk_owner" 660 2>/dev/null
  return 0
}

# ---- the commands ----

cmd_start() {
  mode=basic; nowindow=; menu=; lockit=; start_args=
  for arg in "$@"; do
    case $arg in plus) mode=plus ;; nowindow) nowindow=1 ;; menu) menu=1 ;; lock) lockit=1 ;; *) continue ;; esac
    start_args="$start_args $arg"
  done
  if [ -z "$menu" ] && { [ -n "$nowindow" ] || [ "$(conf_value WINDOW)" = off ]; }; then
    want_window=
  else
    want_window=1
  fi
  # The files to start. Run by path, this folder's, copied to $DIR first. The installed copy
  # starts its own files, unless another copy takes over (see "other copies").
  note=; t_find=$(now_ms); search=; changed_here=
  if [ -n "$INSTALLED" ]; then
    SRC=$DIR
    if [ ! -r "$BODY" ] || [ ! -r "$DIR/dropcache_tuning.sh" ]; then
      say "start failed: the installed copy in $DIR is not complete. Pick dropcache_uninstall.sh, then start again."
      return 1
    fi
    if [ -z "$HERE" ] || [ ! -d "$HERE" ] || ! same_as_installed "$HERE"; then
      other_copy
    elif [ -z "$AYNRAM_NEWEST" ]; then
      # A newer copy on the storage takes over, if it is the release. Searching takes about
      # half a second, so with a window it runs alongside it. When it finds one, that window
      # is closed, the copy is checked, and the window opens again.
      if [ -z "$want_window" ]; then
        newest_copy && check_copy "$newest_dir"
      else
        rm -f "$NEWERF"
        (
          if newest_copy; then
            echo "$newest_dir" > "$NEWERF"
            for p in $(pidof aynramscript_picker 2>/dev/null); do kill "$p" 2>/dev/null; done
          fi
        ) &
        search=$!
      fi
    fi
  elif stage_copy "$HERE"; then
    SRC=$STAGE
  else
    # A folder that is not complete cannot start anything. That is said before the copy that
    # runs is stopped for it, so that copy keeps running.
    rm -rf "$STAGE"
    say "start failed: could not copy the script from $HERE to $DIR"
    return 1
  fi
  [ -n "$note" ] && log "$note"
  [ -z "$AYNRAM_MSG" ] && AYNRAM_MSG=$note
  # The lock. The start files ask for it, and it stays on (with any new files) until
  # uninstall or unlock. A folder with files in it that are not the installed ones is not
  # locked, so that a clean copy can be unpacked over them.
  if [ -n "$changed_here" ]; then
    [ -z "$lockit" ] || { folder_locked && [ "$lk" = "$HERE" ]; } ||
      log "folder not locked: its files are not the installed ones. Unpack the zip there again."
  elif [ -n "$lockit" ] || { folder_locked && [ "$lk" = "$HERE" ]; }; then
    lock_folder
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
      read -r cand < "$NEWERF"
      rm -f "$NEWERF"
      check_copy "$cand"           # takes it over and does not come back, or says why not
      log "$note"
      # If the window was closed for it, it opens again and says why. If the search was too late
      # to close it, the answer stands, and the reason is in the log.
      if [ $window = 2 ]; then
        export AYNRAM_NEWEST=1 AYNRAM_MSG="$note"
        exec sh "$SELF" start $start_args
      fi
    fi
  fi
  if [ $window = 4 ]; then         # Check for updates: the update runs, then the window opens again
    sh "$SELF" update                # with what it said at the top (the new version's window, if it
    msg=$(sed -n '2s/^[^ ]* [^ ]*  //p' "$STATUS" 2>/dev/null)   # updated)
    export AYNRAM_NEWEST=1 AYNRAM_MSG="$msg"
    rm -rf "$STAGE"
    if [ -n "$INSTALLED" ]; then exec sh "$SELF" start $start_args; fi
    exec sh "$HERE/dropcache_ctl.sh" start $start_args
  fi
  if [ $window = 3 ]; then         # Stop in the window: stopped, with a way back in the notification
    rm -rf "$STAGE"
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
    rm -rf "$STAGE"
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
  stop_standby
  if ! stop_running; then
    rm -rf "$STAGE"
    say "start failed: the running copy (pid $old_pid) did not stop. Reboot and try again."
    return 1
  fi
  if ! install_files "$SRC"; then
    rm -rf "$STAGE"
    say "start failed: could not copy the script from $HERE to $DIR"
    return 1
  fi
  rm -rf "$STAGE"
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
  [ -r "$DIR/$PICKER" ] && [ -r "$DIR/dropcache_ctl.sh" ] || return 1
  detach sh "$DIR/dropcache_ctl.sh" standby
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
      1) detach sh "$DIR/dropcache_ctl.sh" menu ;;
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
    if folder_locked; then echo "from: $HERE, locked: $lk"; else echo "from: $HERE, not locked"; fi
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
    echo "== kernel and low memory killer"
    echo "kernel: $(uname -r)"
    echo "swappiness: $(cat /proc/sys/vm/swappiness 2>/dev/null)"
    echo "Multi-gen LRU: $(cat "$LRUF" 2>/dev/null || echo "not in this kernel")"
    if grep -q com.android.launcher3 "$LMKDF" 2>/dev/null; then echo "the killer has a rule for the home screen: yes"; else echo "the killer has a rule for the home screen: no"; fi
    home=$(pidof com.android.launcher3 2>/dev/null); home=${home%% *}
    echo "home screen: oom_score_adj $(cat "/proc/${home:-none}/oom_score_adj" 2>/dev/null || echo "not running")"
    echo "screens: $(dumpsys display 2>/dev/null | grep -c '^  Display [0-9]*:')"
    if [ -w /dev/memcg/cgroup.procs ]; then echo "memory groups: v1"; else echo "memory groups: not v1"; fi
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
    logcat -d 2>/dev/null | grep -e "lowmemorykiller.*Kill '" -e 'kill_one_process' | tail -n 40
    echo "-- the killer's last other lines"
    logcat -d 2>/dev/null | grep -i -e 'lowmemorykiller' -e 'lmkd' -e 'phantom' | grep -v -e 'avc:' -e "Kill '" -e 'kill_one_process' | tail -n 30
    echo
    echo "== compressed memory (zram)"
    cat /proc/swaps 2>/dev/null
    for z in /sys/block/zram*; do
      [ -r "$z/mm_stat" ] && awk -v z="${z##*/}" '{ printf "%s: %d MB held in %d MB\n", z, $1 / 1048576, $3 / 1048576 }' "$z/mm_stat"
    done 2>/dev/null
    echo
    echo "== the window, last time (with timings)"
    cat "$WINDOWF" 2>/dev/null || echo "not opened yet"
    echo
    echo "== log"
    cat "$LOG" 2>&1
  } > "$REPORT" 2>&1
  say "report written to $HERE/dropcache_report.txt"
}

# Version of the copy in folder $1 as a number that sorts: 8.6 -> 8006000, 8.5.1 -> 8005001.
version_key() {
  sed -n 's/^VERSION=//p' "$1/dropcache_body.sh" 2>/dev/null | head -n 1 |
    awk -F. '$1 ~ /^[0-9]+$/ { printf "%d\n", $1 * 1000000 + $2 * 1000 + $3 }'
}

# ---- other copies ----
# The installed copy takes another copy of the script that is on the storage (a newer version
# unpacked somewhere else, or its own folder with files that changed) only if that copy is
# the official release. The release's zip is downloaded from GitHub as for an update, and
# every file of the copy has to be in it, byte for byte. Then the files from the zip are
# installed, not the copy's. Without a way to check (no Wi-Fi), a copy is only taken when its
# own folder is gone and it is the only copy on the storage, which is how an update by hand
# goes. Anything else is not used, and the log and the menu say why.

# Every copy of the script on the internal storage, outside Android/, as apps see its folder.
# Searched as root through $MEDIA when that can be read, else through $SDCARD.
all_copies() {
  if ls "$MEDIA" > /dev/null 2>&1; then root=$MEDIA; else root=$SDCARD; fi
  find "$root" -path "$root/Android" -prune -o -name dropcache_ctl.sh -print 2>/dev/null |
    while IFS= read -r found; do
      as_sdcard "${found%/*}"
    done
}

# Is there a copy newer than the installed one (any copy, with "any")? -> $newest_dir and
# $newest_version (0 = yes)
newest_copy() {
  own=$(version_key "$DIR"); [ -n "$own" ] && [ "$1" != any ] || own=0
  best=$(all_copies | while IFS= read -r dir; do
      key=$(version_key "$dir")
      [ -n "$key" ] && [ "$key" -gt "$own" ] && echo "$key $dir"
    done | sort -n | tail -n 1)
  [ -n "$best" ] || return 1
  newest_dir=${best#* }
  newest_version=$(sed -n 's/^VERSION=//p' "$newest_dir/dropcache_body.sh" | head -n 1)
  return 0
}

# The installed copy's folder is gone, or its files changed. Is another copy to take over?
other_copy() {
  if [ -n "$HERE" ] && [ -d "$HERE" ]; then
    check_copy "$HERE" changed
    return
  fi
  copies=$(all_copies)
  [ -n "$copies" ] || { note="the folder $HERE is gone and there is no other copy on the storage"; return; }
  if [ "$(printf '%s\n' "$copies" | wc -l)" -eq 1 ]; then
    check_copy "$copies" alone
  elif newest_copy any; then
    check_copy "$newest_dir"
  fi
}

# Takes the copy in folder $1 if it is the release, and with "alone" also when that cannot be
# checked. Once it takes it, it does not come back, as that version runs on. -> $note
check_copy() {
  # A copy that is not the release is not downloaded and compared again, unless a file in it
  # changes. That its version is no release is only remembered for the day.
  key="$(folder_sum "$1")  $1"; day=$(date '+%Y-%m-%d')
  if grep -qxF -e "$key" -e "$day $key" "$REJECTF" 2>/dev/null; then
    note="not using the copy in $1: it is not the release (found before)"
  else
    verify_copy "$1"
    rc=$?
    if [ $rc = 0 ]; then
      take_copy "$1" "$UPDDIR/files" "the release, checked on GitHub"
    elif [ $rc = 2 ] && [ "$2" = alone ] && stage_copy "$1"; then
      take_copy "$1" "$STAGE" "the only copy on the storage, not checked: $why"
    elif [ $rc = 2 ]; then
      note="not using the copy in $1 yet: $why"
    else
      [ $rc = 3 ] && key="$day $key"
      echo "$key" >> "$REJECTF"; chmod 666 "$REJECTF" 2>/dev/null
      note="not using the copy in $1: $why"
    fi
    rm -rf "$STAGE" "$UPDDIR"
  fi
  [ "$2" = changed ] && { changed_here=1; note="$note. The installed version runs on."; }
  return 1
}

# One sha256 for all files of the copy in folder $1 that have to match the release.
folder_sum() {
  for f in "$1"/*; do
    [ -f "$f" ] || continue
    case ${f##*/} in dropcache.conf|dropcache_status.txt|dropcache_report.txt|dropcache_apps.txt) continue ;; esac
    echo "$(sha256_of "$f")  ${f##*/}"
  done | { sha256sum 2>/dev/null || toybox sha256sum 2>/dev/null; } | cut -d ' ' -f 1
}

# Installs the copy in folder $1 from the files in $2, as $3 says, and starts that version.
# Comes back only when it could not install them (-> $note).
take_copy() {
  version=$(sed -n 's/^VERSION=//p' "$2/dropcache_body.sh" 2>/dev/null | head -n 1)
  locked=; folder_locked && locked=1
  was=$HERE; HERE=$1
  if ! install_files "$2"; then
    HERE=$was
    note="not using the copy in $1: it could not be installed"
    return 1
  fi
  rm -rf "$UPDDIR" "$STAGE"
  set_paths
  log "took the copy in $1 (version $version): $3"
  if [ -n "$lockit" ] || [ -n "$locked" ]; then lock_folder; fi
  [ -n "$AYNRAM_MSG" ] || AYNRAM_MSG="now version $version, from $1"
  export AYNRAM_NEWEST=1 AYNRAM_MSG
  exec sh "$DIR/dropcache_ctl.sh" start $start_args
}

# Is folder $1 the official release? 0 = yes, and the release's files are in $UPDDIR/files.
# 1 = no. 2 = there is no way to check it now. 3 = GitHub has no such release. -> $why
verify_copy() {
  why=
  v=$(sed -n 's/^VERSION=//p' "$1/dropcache_body.sh" 2>/dev/null | head -n 1)
  pk=$(sed -n 's/^TUNING=//p' "$1/dropcache_tuning.sh" 2>/dev/null | head -n 1)
  case $v in ''|*[!0-9.]*) why="it has no version"; return 1 ;; esac
  case $pk in ''|*[!0-9a-z]*) why="it has no package"; return 1 ;; esac
  command -v curl > /dev/null 2>&1 || { why="this firmware has no curl to check it"; return 2; }
  zip=AynRamScript-$pk.zip
  rm -rf "$UPDDIR"
  mkdir -p "$UPDDIR/files" 2>/dev/null || { why="could not make $UPDDIR"; return 2; }
  code=$(curl -fsSL --max-time 120 -w '%{http_code}' -o "$UPDDIR/$zip" "$REPO_URL/releases/download/$v/$zip" < /dev/null 2>/dev/null)
  case "$? $code" in
    "0 "*) ;;
    "22 404") rm -rf "$UPDDIR"; why="$v is not a release on GitHub"; return 3 ;;
    "22 "*) rm -rf "$UPDDIR"; why="GitHub answered with error $code"; return 2 ;;     # too many requests, or down
    *) rm -rf "$UPDDIR"; why="GitHub could not be reached to check it (Wi-Fi off?)"; return 2 ;;
  esac
  unzip_release "$UPDDIR/$zip" "$UPDDIR/files" || { rm -rf "$UPDDIR"; why="the zip of $v could not be unpacked"; return 2; }
  check_release "$UPDDIR/files" "$pk" "$v" || { rm -rf "$UPDDIR"; why="the release itself did not pass the check: $problem"; return 1; }
  for f in "$1"/*; do
    [ -f "$f" ] || continue
    n=${f##*/}
    case $n in dropcache.conf|dropcache_status.txt|dropcache_report.txt|dropcache_apps.txt) continue ;; esac
    if [ ! -f "$UPDDIR/files/$n" ]; then
      why="$n is not part of release $v"
    elif [ "$(sha256_of "$f")" != "$(sha256_of "$UPDDIR/files/$n")" ]; then
      why="its $n is not the one of release $v"
    fi
    [ -z "$why" ] || { rm -rf "$UPDDIR"; return 1; }
  done
  return 0
}

# The value of $1 (AUTOSTART, WINDOW, NOTIFY and others that are on or off) in the dropcache.conf of this folder: on, off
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
  conf=$W/dropcache.conf
  if [ ! -f "$conf" ]; then
    if [ -r "$W/dropcache.conf.example" ]; then
      cp "$W/dropcache.conf.example" "$conf" 2>/dev/null || return 1
    else
      : > "$conf" 2>/dev/null || return 1
    fi
  fi
  awk -v key="$1" -v value="$2" '
    $0 ~ "^[ \t]*" key "[ \t]*=" { next }
    !done && $0 ~ "^[ \t]*#[ \t]*" key "[ \t]*=" { if (value != "") print key "=" value; else print; done = 1; next }
    { print }
    END { if (!done && value != "") print key "=" value }
  ' "$conf" > "$conf.new" 2>/dev/null && mv -f "$conf.new" "$conf" 2>/dev/null && users_file "$conf"
}

# What is behind Experimental in the menu, and how it is set now. -> $options ("KEY=on KEY=off").
# MGLRU only if the kernel has it and Android leaves it off, HOLD_CACHE only if the low memory
# killer has the rule that it is for (dropcache_body.sh, 12).
experimental() {
  options=
  for key in EARLY_ROOM MORE_ZRAM HOLD_CACHE MGLRU; do
    [ $key != HOLD_CACHE ] || grep -q com.android.launcher3 "$LMKDF" 2>/dev/null || continue
    value=$(conf_value $key)
    if [ $key = MGLRU ]; then
      if [ -z "$value" ]; then value=off; fi
      if [ $value = off ]; then case $(cat "$LRUF" 2>/dev/null) in 0|0x0000) ;; *) continue ;; esac; fi
    fi
    options="$options $key=${value:-on}"
  done
  options=${options# }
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
  if [ ! -r "$SRC/$PICKER" ]; then           # only the .sh files were copied, for example
    log "no menu: $PICKER is missing in $HERE, starting without it"
    return 2
  fi
  # by way of a second file, so that a notification being posted from the old copy at this
  # moment never reads a half-written one
  if [ "$SRC" != "$DIR" ]; then
    if ! { cp "$SRC/$PICKER" "$DIR/$PICKER.new" && mv -f "$DIR/$PICKER.new" "$DIR/$PICKER"; } 2>/dev/null; then
      log "no menu: could not copy $PICKER to $DIR, starting without it"
      return 2
    fi
    chmod 644 "$DIR/$PICKER" 2>/dev/null
  fi
  watched_apps
  auto=$(conf_value AUTOSTART)
  case $auto in on|off) ;; *) auto=$(autostart_state) ;; esac
  state=                            # the dot in the window: empty = not running
  if running; then read_last_mode; state=$last_mode; fi
  switch=${state:-$mode}            # the Basic / Plus switch: as it runs, else as this file starts
  limit=
  command -v timeout > /dev/null 2>&1 && limit="timeout $PICKER_WAIT"
  t_window=$(now_ms)
  version=$(sed -n 's/^VERSION=//p' "$SRC/dropcache_body.sh" 2>/dev/null | head -n 1)
  # MENU=layer in dropcache.conf: the menu goes straight to its layer, without trying a window
  menu_kind=$(sed -n 's/^ *MENU *= *//p' "$HERE/dropcache.conf" 2>/dev/null | tr -d '\r' | sed 's/#.*//; s/ *$//' |
              grep -x layer | tail -n 1)
  experimental
  output=$(AYNRAM_MENU=$menu_kind AYNRAM_OPTIONS=$options CLASSPATH="$DIR/$PICKER" $limit app_process /system/bin --nice-name=aynramscript_picker Picker \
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
  for pair in $(printf '%s\n' "$output" | sed -n 's/^EXPERIMENTAL //p' | tail -n 1); do
    case " $options " in *" $pair "*) continue ;; esac           # as it was
    case $pair in
      EARLY_ROOM=on|MORE_ZRAM=on|HOLD_CACHE=on|MGLRU=off) set_conf "${pair%=*}" "" ;;       # the default: no line
      EARLY_ROOM=off|MORE_ZRAM=off|HOLD_CACHE=off|MGLRU=on) set_conf "${pair%=*}" "${pair#*=}" ;;
    esac
  done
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
    echo "The script only acts while one of them is open."
    echo
    echo "$title"
    printf '%s\n' "$installed" | sed 's/^/  /'
  } > "$APPSF" 2>&1
  [ "$1" = quiet ] || say "app list written to $HERE/dropcache_apps.txt"
}

cmd_apps() {
  list_apps_file
}

cmd_autostart() {
  case $1 in
    on)
      if [ -n "$INSTALLED" ]; then
        SRC=$DIR
      elif stage_copy "$HERE"; then
        SRC=$STAGE
      else
        SRC=
      fi
      if [ -z "$SRC" ] || ! install_files "$SRC"; then
        rm -rf "$STAGE"
        say "autostart failed: could not copy the script from $HERE to $DIR"
        return 1
      fi
      rm -rf "$STAGE"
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

cmd_unlock() {
  if folder_locked; then
    was=$lk
    unlock_folder
    say "unlocked: $was. A start from dropcache_run_plus.sh or dropcache_run_basic.sh locks it again."
  else
    say "nothing is locked"
  fi
}

cmd_uninstall() {
  stop_standby
  stopped=1; stop_running || stopped=
  boot_clean=1; remove_boot_line || boot_clean=
  unlock_folder                   # first, so that the status below can go into the folder too
  rm -rf "$LOCKD"                 # a copy that did not stop finds its lock gone and ends itself
  rm -f "$BODY" "$BODY.new" "$DIR/dropcache_tuning.sh" "$DIR/dropcache_tuning.sh.new" \
        "$CONF" "$MODEF" "$LOG" "$LOG.tmp" "$STOP" "$DIR/$PICKER" "$DIR/$PICKER.new" "$FOLDERF" \
        "$STANDBYF" "$WINDOWF" "$NEWERF" "$DIR/dropcache_boot.tmp" "$UPDCTL" \
        "$DIR/dropcache_ctl.sh" "$DIR/dropcache_ctl.sh.new" "$INSTF" "$LOCKF" "$REJECTF" \
        "$DIR/dropcache_zram" "$DIR/dropcache_swappiness" "$DIR/dropcache_asked"
  rm -rf "$UPDDIR" "$STAGE"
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

# Unpacks the files in AYNRAMSCRIPT/ of zip $1 into folder $2 (tools/picker/Unzip.kt). The
# program runs from a copy in $UPDDIR, as the window's runs from one in $DIR. That is the
# installed one where there is one, else the folder's.
unzip_release() { u=$DIR/$PICKER; [ -r "$u" ] || u=$HERE/$PICKER; cp "$u" "$UPDDIR/unzip.dex" 2>/dev/null && chmod 644 "$UPDDIR/unzip.dex" && { t=; command -v timeout > /dev/null 2>&1 && t="timeout 120"; CLASSPATH="$UPDDIR/unzip.dex" $t app_process /system/bin --nice-name=aynramscript_unzip Unzip "$1" "$2" > /dev/null 2>&1; }; }  # HOOK:unzip

# Checks the files of a release in folder $1 (package $2, version $3) against the list of
# them in it. Every file has to be there with its sha256, every .sh file has to pass "sh -n",
# and the script, its tuning file and this file have to be among them. -> $problem, and $names, the files
check_release() {
  problem=; names=
  head -n 1 "$1/$FILESF" 2>/dev/null | grep -qx "# AynRamScript files, package $2, version $3" ||
    { problem="$zip of $3 has no file list for the $2 package"; return 1; }
  while read -r sum name; do
    case $sum in ''|'#'*) continue ;; esac
    case $name in ''|.*|*[!A-Za-z0-9._-]*|dropcache.conf|"$FILESF") problem="the file list names \"$name\""; break ;; esac
    case $sum in *[!0-9a-f]*) problem="the file list has a bad sum for $name"; break ;; esac
    [ ${#sum} -eq 64 ] || { problem="the file list has a bad sum for $name"; break; }
    [ -f "$1/$name" ] || { problem="$name is not in $zip"; break; }
    [ "$(sha256_of "$1/$name")" = "$sum" ] || { problem="$name did not match its sha256"; break; }
    case $name in
      *.sh) sh -n "$1/$name" 2>/dev/null || { problem="$name did not pass sh -n"; break; } ;;
    esac
    names="$names $name"
  done < "$1/$FILESF"
  [ -z "$problem" ] || return 1
  for need in dropcache_body.sh dropcache_ctl.sh dropcache_tuning.sh; do
    case " $names " in *" $need "*) ;; *) problem="$need is not in the file list of $3"; return 1 ;; esac
  done
  [ "$(sed -n 's/^VERSION=//p' "$1/dropcache_body.sh" | head -n 1)" = "$3" ] ||
    { problem="the downloaded script is not version $3"; return 1; }
  return 0
}

# Says why the update stopped and leaves everything as it was.
update_failed() {
  rm -rf "$UPDDIR"
  log "update failed: $1"
  say "update failed: $1. Nothing was changed."
  return 1
}

cmd_update() {
  if [ -z "$HERE" ] || [ ! -d "$HERE" ]; then
    log "update failed: the folder the script was installed from is gone"
    return 1
  fi
  if [ -z "$AYNRAM_HERE" ]; then
    cp "$SELF" "$UPDCTL" 2>/dev/null || { say "update failed: could not copy dropcache_ctl.sh to $DIR"; return 1; }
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
  check_release "$new" "$package" "$latest" || update_failed "$problem" || return 1

  # Every file is there and checked, so now they replace the ones in this folder. They go
  # through $W, which while the folder is locked is the storage's own layer, where root can
  # still write.
  for name in $names $FILESF; do
    { cp "$new/$name" "$W/$name.new" && mv -f "$W/$name.new" "$W/$name"; } 2>/dev/null || {
      rm -f "$W/$name.new"; rm -rf "$UPDDIR"
      log "update stopped half way: could not write $name in $HERE"
      say "update stopped half way: could not write $name in $HERE. Pick dropcache_update.sh again."
      return 1
    }
  done
  rm -rf "$UPDDIR"
  log "update: $own -> $latest ($package package)"
  folder_locked && [ "$lk" = "$HERE" ] && lock_folder     # the new files are locked too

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

set_paths
case $1 in
  start)     shift; cmd_start "$@" ;;
  menu)      cmd_menu ;;
  standby)   cmd_standby ;;
  note)      say "$2" ;;
  stop)      cmd_stop ;;
  report)    cmd_report ;;
  apps)      cmd_apps ;;
  autostart) cmd_autostart "$2" ;;
  uninstall) cmd_uninstall ;;
  unlock)    cmd_unlock ;;
  update)    cmd_update ;;
  *) echo "usage: dropcache_ctl.sh start [plus] [nowindow] [lock] | stop | report | apps | autostart on|off | uninstall | unlock | update" ;;
esac
