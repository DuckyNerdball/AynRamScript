"""Test harness for the dropcache scripts.

The tests run the real scripts. A copy is made in which
  - the lines marked '# HOOK:...' are swapped, so that Python can play time, memory and
    the watched app to the script, and
  - the paths at the top point into a temporary directory.
Nothing else is changed; the decision logic under test is the shipped one.
"""
import os
import re
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGES = {name: os.path.join(ROOT, name, "AYNRAMSCRIPT") for name in ("16gb", "12gb", "8gb", "auto")}
SCRIPT = PACKAGES["16gb"]                  # what research/ simulates by default

# What a hooked line turns into. S, D and P are a tiny protocol on stdout/stdin:
# the script says "S 3" (I want to sleep 3 s), "D" (drop now) or "P" (which pid has the
# app?) and waits for the answer.
HOOKS = {
    "nap": "nap() { printf 'S %s\\n' \"$1\"; read -r _ack; }",
    "drop": "dropnow() { echo \"${1:-1}\" >> \"$SIMDIR/drop_args\"; printf 'D\\n'; read -r _ack; [ \"$_ack\" = ok ]; }",
    # freeing before the way back: only counted, so the tests can see that it ran
    "dropall": "dropall() { echo dropall >> \"$SIMDIR/dropall_calls\"; }",
    "shrink": "shrink() { echo shrink >> \"$SIMDIR/dropall_calls\"; [ -n \"$SIMPOOLS_AFTER\" ] && echo \"$SIMPOOLS_AFTER\" > \"$SIMDIR/total_pools_kb\"; }",
    # swap: the calls are written down, and /proc/swaps is a file that follows them
    "swap_on": ("swap_on() { echo \"on $1 $2\" >> \"$SIMDIR/swap_calls\"; [ ! -f \"$SIMDIR/swap_fails\" ] || return 1; "
                "echo \"$1 partition 4194300 0 ${2:--3}\" >> \"$SIMDIR/swaps\"; }"),
    "swap_off": ("swap_off() { echo \"off $1\" >> \"$SIMDIR/swap_calls\"; grep -v \"^$1 \" \"$SIMDIR/swaps\" > \"$SIMDIR/swaps.new\"; "
                 "mv \"$SIMDIR/swaps.new\" \"$SIMDIR/swaps\"; }"),
    # a memory group is emptied: written down, and what it held is gone
    "empty_group": "empty_group() { echo \"empty ${1#$MEMCG}: $(cat \"$1/cgroup.procs\" 2>/dev/null | tr '\\n' ' ')\" >> \"$SIMDIR/group_calls\"; }",
    # next to the main loop, so not on the scripted clock: the test plays each step to it, or it runs fast
    "hold_nap": "hold_nap() { if [ -r \"$SIMDIR/hold_steps\" ]; then _hn=$((_hn + 1)); . \"$SIMDIR/hold_steps\"; else sleep 0.02; fi; }",
    "killer_log": "killer_log() { until [ -s \"$SIMDIR/killer\" ]; do sleep 0.01; done; echo '--------- beginning of main'; cat \"$SIMDIR/killer\"; rm -f \"$SIMDIR/killer\"; }",
    "home_app": "home_app() { echo 777; }",
    "stamp": "stamp() { read -r _t < \"$SIMCLOCK\"; echo \"t=$_t\"; }",
    "findapp": "findapp() { printf 'P\\n'; read -r app_pid; apid=$app_pid; app_name=${APPS%% *}; }",
    # the unzip of an update (app_process and the dex on the device): the same rule in Python,
    # only the plain file names right inside AYNRAMSCRIPT/
    "unzip": ("unzip_release() { python3 -c \"import sys, zipfile, re; z = zipfile.ZipFile(sys.argv[1]); "
              "ok = [e for e in z.infolist() if e.filename.startswith('AYNRAMSCRIPT/') and re.fullmatch('[A-Za-z0-9_][A-Za-z0-9._-]*', e.filename[13:])]; "
              "[open(sys.argv[2] + '/' + e.filename[13:], 'wb').write(z.read(e)) for e in ok]; sys.exit(0 if ok else 1)\" "
              "\"$1\" \"$2\" > /dev/null 2>&1; }"),
    # the lock of the folder: root's chown cannot be done here, so it is noted, and the files
    # get the mode (the folder keeps its own, so that the test can still write into it)
    "lockone": "lock_one() { echo \"lock $2 $1\" >> \"$SIMDIR/lock_calls\"; [ -d \"$1\" ] || chmod \"$2\" \"$1\"; }",
    "unlockone": "unlock_one() { echo \"unlock $2 $3 $1\" >> \"$SIMDIR/lock_calls\"; [ -d \"$1\" ] || chmod \"$3\" \"$1\"; }",
    # whether ps gives process names: yes, unless the test sets SIMPS (0 = no)
    "psnames": "  ps_names=${SIMPS:-1}",
    "now": "    read -r now < \"$SIMCLOCK\"",
    # the notification: posting and removing are counted, "shown" is a file, and the event
    # log is a file the tests write lines into (only when SIMNOTE is set; otherwise none)
    "note_post": "note_post() { echo \"post $1\" >> \"$SIMDIR/note_calls\"; [ -f \"$SIMDIR/note_blocked\" ] || : > \"$SIMDIR/note_shown\"; }",
    "note_cancel": "note_cancel() { echo cancel >> \"$SIMDIR/note_calls\"; rm -f \"$SIMDIR/note_shown\"; }",
    "note_shown": "note_shown() { [ -f \"$SIMDIR/note_shown\" ]; }",
    # Only lines written after it started, like the event log read from "now" on. Not
    # "tail -n 0 -f": the tail of Android's toybox prints the whole file for "-n 0", so every
    # new watcher would be handed every old tap again, and each of those opens a menu.
    "note_events": ("note_events() { [ -n \"$SIMNOTE\" ] || return 0; : >> \"$SIMDIR/note_events\"; _n=$(wc -l < \"$SIMDIR/note_events\"); "
                    "while :; do _m=$(wc -l < \"$SIMDIR/note_events\"); [ \"$_m\" -gt \"$_n\" ] && { sed -n \"$((_n + 1)),${_m}p\" \"$SIMDIR/note_events\"; _n=$_m; }; sleep 0.3; done; }"),
}

PATHS = {
    "DIR=": 'DIR="$SIMDIR"',
    "BOOTF=": 'BOOTF="$SIMBOOT"',
    "MEMINFO=": 'MEMINFO="$SIMMEM"',
    "PROCD=": 'PROCD="$SIMPROC"',
    "PSIF=": 'PSIF="$SIMPSI"',
    "IOPSIF=": 'IOPSIF="$SIMDIR/psi_io"',
    "ZONEF=": 'ZONEF="$SIMDIR/zoneinfo"',
    "PERFCONF=": 'PERFCONF="$SIMDIR/perfconfigstore.xml"',
    "MEMSYS=": 'MEMSYS="$SIMSYS"',
    "PKGDIR=": 'PKGDIR="$SIMDIR/data_data"',
    "LOADF=": 'LOADF="$SIMDIR/loadavg"',
    "MEMCG=": 'MEMCG="$SIMDIR/memcg"',
    "SWAPSF=": 'SWAPSF="$SIMDIR/swaps"',
    "LRUF=": 'LRUF="$SIMDIR/lru_gen"',
    "SWAPPYF=": 'SWAPPYF="$SIMDIR/swappiness"',
    "LMKDF=": 'LMKDF="$SIMDIR/lmkd"',
    "ZCTL=": 'ZCTL="$SIMDIR/zctl"',
    "ZBLOCK=": 'ZBLOCK="$SIMDIR/zblock"',
    "ZDEV=": 'ZDEV="$SIMDIR/zdev"',
    "BOOTIDF=": 'BOOTIDF="$SIMDIR/boot_id"',
    "POOLF=": 'POOLF="$SIMDIR/total_pools_kb"',
    "POOLF_ION=": 'POOLF_ION="$SIMDIR/total_pools_kb_ion"',
    "MEDIA=": 'MEDIA="$SIMDIR/media0"',
    "SDCARD=": 'SDCARD="$SIMDIR/sdcard"',
    "EMULATED=": 'EMULATED="$SIMDIR/emulated0"',
}


def instrument_file(src, dst, overrides=None, keep=(), shell_drop_fail=False):
    """Copies one script to dst with hooks and paths swapped. 'overrides' replaces the
    value of 'KEY=value' lines; 'keep' names hooks to leave as shipped."""
    out = []
    for line in open(src).read().splitlines():
        m = re.search(r"# HOOK:(\w+)", line)
        if m and m.group(1) not in keep:
            out.append(HOOKS[m.group(1)])
            continue
        for prefix, repl in PATHS.items():
            if line.startswith(prefix):
                line = repl
        if line.startswith("DROPF=") and shell_drop_fail:
            line = "DROPF=/nonexistent/drop_caches"
        for k, v in (overrides or {}).items():
            if re.match(rf"^{k}=", line):
                line = re.sub(rf"^{k}=\S+", f"{k}={v}", line)
        out.append(line)
    with open(dst, "w", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    return dst


def instrument(src, workdir, overrides=None, shell_drop_fail=False, keep=()):
    """Puts a hooked copy of the script into workdir and returns the path to run.
    'src' is a package folder (body + tuning + ctl) or, for the old single-file
    versions kept under research/data, one script file."""
    dst = os.path.join(workdir, "dropcache_body.sh")
    if os.path.isdir(src):
        for name in ("dropcache_body.sh", "dropcache_tuning.sh", "dropcache_ctl.sh"):
            instrument_file(os.path.join(src, name), os.path.join(workdir, name), overrides, keep, shell_drop_fail)
    else:
        instrument_file(src, dst, overrides, keep, shell_drop_fail)
    return dst


def sim_env(workdir, shell=None):
    """Environment the hooked scripts read their paths from. With 'shell', a folder with
    that shell under the name 'sh' is put first on PATH: on Android the scripts are
    always run as 'sh', and dropcache_ctl.sh starts the body with 'sh' as well."""
    env = dict(os.environ, SIMDIR=workdir, SIMBOOT=os.path.join(workdir, "boot_start.sh"),
               SIMMEM=os.path.join(workdir, "meminfo"), SIMPROC=os.path.join(workdir, "proc"),
               SIMCLOCK=os.path.join(workdir, "clock"), SIMPSI=os.path.join(workdir, "psi"),
               SIMSYS=os.path.join(workdir, "sys"))
    if shell:
        env["PATH"] = os.path.dirname(as_sh(shell)) + os.pathsep + env["PATH"]
    return env


_SH = {}


def as_sh(shell):
    """Returns the path of a link named 'sh' that points at the given shell."""
    if shell not in _SH:
        import shutil
        real = shutil.which(shell)
        if not real:
            raise SystemExit(f"shell not found: {shell}")
        d = tempfile.mkdtemp(prefix="ddsh_")
        os.symlink(real, os.path.join(d, "sh"))
        _SH[shell] = os.path.join(d, "sh")
    return _SH[shell]
