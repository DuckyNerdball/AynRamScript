"""Behaviour tests for the dropcache scripts. They run the real scripts of both packages;
see harness.py for how time and memory are played to them.

    python3 tests/test_dropcache.py                      all packages under mksh
    python3 tests/test_dropcache.py --shell dash         another shell (may be repeated)
    python3 tests/test_dropcache.py --package auto       one package only

Android's own shell is mksh, so that is the one that counts. Every test prints PASS or
FAIL with the numbers it looked at; the exit code is 1 if anything failed."""
import argparse
import hashlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import PACKAGES, as_sh, instrument, sim_env

GB = 1048576  # kB
MB = 1024
RESULTS = []
PKG = "16gb"              # the package under test, set by main()
J = os.path.join
VERSION = re.search(r"^VERSION=(\S+)", open(J(PACKAGES["16gb"], "dropcache_body.sh")).read(), re.M).group(1)


class Env:
    """A scripted world: free memory, droppable cache, the watched app, the clock."""

    def __init__(self, free=3 * GB, cache=0, pid="4242", alive=True, cache_rate=0, mapped=0,
                 memtotal=15621188):
        self.mapped = mapped          # file cache a drop cannot free (program code in use)
        self.memtotal = memtotal
        self.t = 0.0
        self.free, self.cache, self.pid, self.alive = free, cache, pid, alive
        self.cache_rate = cache_rate  # kB/s of new page cache taken from free
        self.events = []  # (t, fn)
        self.drops = []   # (t, before, after)
        self.naps = []
        self.finds = 0
        self.drop_fail = False
        self.garbage = False

    def at(self, t, fn):
        self.events.append((t, fn))
        self.events.sort(key=lambda e: e[0])

    def advance(self, dt):
        end = self.t + dt
        while self.events and self.events[0][0] <= end:
            te, fn = self.events.pop(0)
            self._flow(te - self.t)
            self.t = te
            fn(self)
        if end > self.t:
            self._flow(end - self.t)
            self.t = end

    def _flow(self, dt):
        if dt <= 0:
            return
        mv = min(self.free, self.cache_rate * dt)
        self.free -= mv
        self.cache += mv


def read(path):
    return open(path).read() if os.path.exists(path) else ""


def run(env, length, overrides=None, shell="mksh", actions=None, args=(), conf=None, keep=(),
        extra_env=None, setup=None, plain=True):
    """Runs the background script against the scripted world 'env' for 'length' seconds of
    scripted time, then asks it to stop. args: its command line; conf: text of
    dropcache.conf; setup(wd): called before the start to prepare files."""
    wd = tempfile.mkdtemp(prefix="ddtest_")
    os.makedirs(J(wd, "proc"))
    path = instrument(PACKAGES[PKG], wd, overrides, keep=keep)
    envv = sim_env(wd, shell)
    if extra_env:
        envv.update(extra_env)
    if plain:                       # tests of one rule: nothing is done at the start, no cache is kept back
        body = J(wd, "dropcache_body.sh")
        text = read(body)
        for a, b in (("\nEARLY_ROOM=on\n", "\nEARLY_ROOM=off\n"), ("\nKEEP_KB=409600 ", "\nKEEP_KB=0 ")):
            assert text.count(a) == 1, a
            text = text.replace(a, b)
        with open(body, "w", newline="\n") as f:
            f.write(text)
    if conf is not None:
        with open(J(wd, "dropcache.conf"), "w", newline="") as f:
            f.write(conf)
    if setup:
        setup(wd)
    # fake sysfs: env.blocks = {n: (state, valid_zones[, "ro"])}; "ro" = the kernel refuses writes
    for n, spec in getattr(env, "blocks", {352: ("online", "Movable"), 360: ("offline", "Movable Normal")}).items():
        d = J(wd, "sys", f"memory{n}")
        os.makedirs(d, exist_ok=True)
        open(J(d, "state"), "w").write(spec[0] + "\n")
        open(J(d, "valid_zones"), "w").write(spec[1] + "\n")
        if spec[2:] == ("ro",):
            os.chmod(J(d, "state"), 0o444)

    def write():
        with open(J(wd, "meminfo"), "w") as f:
            if env.garbage:
                f.write("garbage line\nMemFree: notanumber kB\n")
            else:
                f.write(f"MemTotal:       {int(env.memtotal):>8d} kB\nMemFree:        {int(env.free):>8d} kB\n"
                        f"MemAvailable:   {int(env.free + env.cache):>8d} kB\n"
                        f"Active(file):   {int((env.cache + env.mapped) / 2):>8d} kB\nInactive(file): {int((env.cache + env.mapped) / 2):>8d} kB\n")
        with open(J(wd, "clock"), "w") as f:
            f.write(f"{100000 + int(env.t)}\n")
        with open(J(wd, "psi"), "w") as f:
            tot = int(env.t * 2000)  # 2 ms of full stall per second
            f.write(f"some avg10=0.30 avg60=0.10 avg300=0.00 total={tot}\nfull avg10=0.20 avg60=0.10 avg300=0.00 total={tot}\n")
        with open(J(wd, "psi_io"), "w") as f:
            f.write("some avg10=0.12 avg60=0.00 avg300=0.00 total=1\nfull avg10=0.05 avg60=0.00 avg300=0.00 total=1\n")
        if getattr(env, "zones", True) and not env.garbage:
            # /proc/zoneinfo as on the Thor: an empty DMA32, Normal, Movable. Free memory is
            # put in Normal except for env.movable_free.
            mov = min(getattr(env, "movable_free", 0), env.free)
            with open(J(wd, "zoneinfo"), "w") as f:
                f.write("Node 0, zone    DMA32\n  pages free     0\n        min      0\n        low      0\n        high     0\n"
                        "        spanned  0\n        present  0\n        managed  0\n        cma      0\n        protection: (0, 0, 0)\n"
                        f"Node 0, zone   Normal\n  pages free     {int(env.free - mov) // 4}\n        min      3085\n        low      10798\n"
                        "        high     18511\n        spanned  11010048\n        present  3073184\n        managed  2856721\n"
                        f"        cma      157696\n        protection: (0, 0, {getattr(env, 'protection', 8192)})\n      nr_free_cma  0\n"
                        "  pagesets\n    cpu: 0\n              count: 180\n              high:  378\n              batch: 63\n"
                        f"Node 0, zone  Movable\n  pages free     {int(mov) // 4}\n        min      283\n        low      990\n"
                        "        high     1697\n        spanned  262144\n        present  262144\n        managed  262144\n"
                        "        cma      0\n        protection: (0, 0, 0)\n")
        for d in os.listdir(J(wd, "proc")):
            if (d != env.pid or not env.alive) and d not in getattr(env, "adj", {}) and not getattr(env, "keep_procdir", False):
                shutil.rmtree(J(wd, "proc", d))
        if env.alive and env.pid and not os.path.isdir(J(wd, "proc", env.pid)):
            os.makedirs(J(wd, "proc", env.pid))
        # env.adj = {pid: oom_score_adj}: written to /proc/<pid>/oom_score_adj
        for apid, adj in getattr(env, "adj", {}).items():
            os.makedirs(J(wd, "proc", apid), exist_ok=True)
            with open(J(wd, "proc", apid, "oom_score_adj"), "w") as f:
                f.write(f"{adj}\n")
        # env.cmd = {pid: name}: written to /proc/<pid>/cmdline; env.kreclaim adds the two lines
        for apid, name in getattr(env, "cmd", {}).items():
            with open(J(wd, "proc", apid, "cmdline"), "w") as f:
                f.write(name + "\0")
        if getattr(env, "swap", None):
            with open(J(wd, "meminfo"), "a") as f:
                f.write(f"SwapTotal:      {env.swap[0]:>8d} kB\nSwapFree:       {env.swap[1]:>8d} kB\n")
        if getattr(env, "kreclaim", None):
            with open(J(wd, "meminfo"), "a") as f:
                f.write(f"KReclaimable:   {env.kreclaim[0]:>8d} kB\nSReclaimable:   {env.kreclaim[1]:>8d} kB\n")

    env.wd = wd
    write()
    sh = as_sh(shell)
    p = subprocess.Popen([sh, path, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, bufsize=1, env=envv)
    env.proc, env.path, env.envv, env.sh = p, path, envv, sh
    stopping = False
    t0 = time.time()
    # A script that stops answering without a word would leave the loop below waiting for
    # its next line for ever: after two minutes it is ended instead, and the run fails.
    hung = []
    watchdog = threading.Timer(120, lambda: (hung.append(True), p.kill()))
    watchdog.daemon = True
    watchdog.start()

    def say(text):
        # a copy that was just told to stop may be gone before the answer is written
        try:
            p.stdin.write(text)
            p.stdin.flush()
            return True
        except (BrokenPipeError, OSError):
            return False

    while True:
        line = p.stdout.readline()
        if not line:
            break
        c = line.split()
        ok = True
        if c[0] == "S":
            env.naps.append((env.t, float(c[1])))
            if not stopping:
                env.advance(float(c[1]))
                if actions:
                    actions(env)
                if env.t >= length:
                    stopping = True
                    open(J(wd, "dropcache_stop"), "w").close()
            write()
            ok = say("ok\n")
        elif c[0] == "D":
            before = env.free
            if env.drop_fail:
                ok = say("fail\n")
            else:
                env.free += env.cache
                env.cache = 0
                env.drops.append((env.t, before, env.free))
                write()
                ok = say("ok\n")
        elif c[0] == "P":
            env.finds += 1
            ok = say((env.pid if env.alive else "") + "\n")
        if not ok:
            break
        if time.time() - t0 > 60:
            p.kill()
            raise RuntimeError("test runner timeout")
    watchdog.cancel()
    if hung:
        raise RuntimeError("test runner timeout: the script stopped answering")
    p.wait(timeout=10)
    env.exit = p.returncode
    env.stderr = p.stderr.read()
    env.log = read(J(wd, "dropcache_log.txt"))
    env.lock_left = os.path.exists(J(wd, "dropcache.lock"))
    return env


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


def clean(env):
    shutil.rmtree(env.wd, ignore_errors=True)


def loop_tests(shell):
    """The background loop: when it drops, when it does not, and how it starts and stops."""
    sfx = f" ({PKG}, {shell})"
    # T1 the app never runs for 1 h: no drops, one look at the processes per 30 s, and between
    #    those only the memory is read (idle_nap)
    e = run(Env(alive=False, free=1 * GB // 2, cache=4 * GB), 3600, shell=shell)
    gaps = {d for (_, d) in e.naps}
    check("T1 idle 1 h: no drops, looks for the app every 30 s" + sfx, not e.drops and gaps == {3.0} and 115 <= e.finds <= 125,
          f"drops={len(e.drops)} finds={e.finds} naps={len(e.naps)} gaps={gaps}")
    check("T1 idle: clean exit, lock removed, no stderr" + sfx, e.exit == 0 and not e.lock_left and not e.stderr.strip(),
          f"exit={e.exit} lock={e.lock_left} err={e.stderr.strip()[:80]}")
    clean(e)

    # T2 the app starts at t=100 -> detected within 30 s. POLL is 5 here, so that a check with
    #    the app open can be told from an idle one
    e = Env(alive=False)
    e.at(100, lambda s: setattr(s, "alive", True))
    e = run(e, 200, shell=shell, overrides={"POLL": 5, "FAST_POLL": 5})
    first = next((t for (t, d) in e.naps if d == 5.0), None)
    check("T2 the app start detected within 30 s" + sfx, first is not None and 100 <= first <= 133, f"first check with the app at t={first}")
    clean(e)

    # T3 steady low MemFree (0.7 GB) with a trickle of new cache (3 MB/s): only useful drops
    e = run(Env(free=int(0.7 * GB), cache=0, cache_rate=3 * 1024), 3600, shell=shell)
    gains = [(a - b) // 1024 for (t, b, a) in e.drops]
    check("T3 steady low free + trickle: every drop frees >=100 MB, <=90 drops/h" + sfx,
          len(e.drops) <= 90 and all(g >= 100 for g in gains[1:]), f"drops/h={len(e.drops)} min gain={min(gains[1:]) if len(gains) > 1 else None} MB")
    clean(e)

    # T4 spike between polls: free 1.5 GB -> 0.3 GB with 2 GB cache at t=50.5 -> drop within 3 s
    e = Env(free=int(1.5 * GB), cache=0)
    def spike(s):
        s.free = int(0.3 * GB); s.cache = 2 * GB
    e.at(50.5, spike)
    e = run(e, 80, shell=shell)
    d = [x for x in e.drops if x[0] >= 50.5]
    check("T4 sudden spike caught at next check (<=3 s) as 'floor'" + sfx,
          d and d[0][0] - 50.5 <= 3.0 and "drop(floor)" in e.log, f"first drop at t={d[0][0] if d else None}")
    clean(e)

    # T5 memory used by the game itself (no new cache) -> no pointless drop; new cache -> drop
    e = Env(free=int(0.9 * GB), cache=0)
    e.at(10.0, lambda s: setattr(s, "free", s.free - 300 * 1024))
    def addcache(s):
        s.free -= 300 * 1024; s.cache += 300 * 1024
    e.at(30.5, addcache)
    e = run(e, 50, shell=shell)
    times = [x[0] for x in e.drops]
    check("T5 no drop for game memory, drop within 3 s once 300 MB of cache appears" + sfx,
          times and all(x >= 30.5 for x in times) and times[0] - 30.5 <= 3.0, f"drop times={times}")
    clean(e)

    # T6 stop file while gaming -> exits within 3 s; while idle -> within 30 s
    e = Env(free=3 * GB)
    e.at(30.0, lambda s: open(os.path.join(s.wd, "dropcache_stop"), "w").close())
    e = run(e, 1000, shell=shell)
    check("T6 stop file honoured within one 3 s check" + sfx, e.t <= 33.0 and e.exit == 0 and not e.lock_left and "stopped" in e.log,
          f"exited at t={e.t} exit={e.exit} lock={e.lock_left}")
    clean(e)
    e = Env(alive=False)
    e.at(30.0, lambda s: open(os.path.join(s.wd, "dropcache_stop"), "w").close())
    e = run(e, 1000, shell=shell)
    check("T6b stop file honoured while idle (<=30 s)" + sfx, e.t <= 60.0 and e.exit == 0 and not e.lock_left, f"exited at t={e.t}")
    clean(e)

    # T7 a second copy refuses to start while the first runs
    state = {}
    def second(s):
        if s.t >= 9 and "done" not in state:
            state["done"] = True
            r = subprocess.run([s.sh, s.path], env=s.envv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
            state["rc"] = r.returncode
    e = run(Env(free=3 * GB), 30, shell=shell, actions=second)
    check("T7 second copy refuses (exit 0, 'already running'), first keeps going" + sfx,
          state.get("rc") == 0 and "already running" in e.log and e.exit == 0 and e.t >= 30,
          f"second rc={state.get('rc')} first ran to t={e.t}")
    clean(e)

    # T8/T9 stale lock from before a reboot (pid now belongs to another process / no such pid)
    for label, stale_pid in (("other process", str(os.getpid())), ("dead pid", "999999")):
        def stale(wd, pid=stale_pid):
            os.makedirs(os.path.join(wd, "dropcache.lock"))
            with open(os.path.join(wd, "dropcache.lock", "pid"), "w") as f:
                f.write(pid + "\n")
        e = run(Env(free=3 * GB), 20, shell=shell, setup=stale)
        check(f"T8 stale lock ({label}) is replaced and script runs" + sfx, re.search(r"start v[\d.]+", e.log) is not None and e.t >= 20 and e.exit == 0,
              f"t={e.t} log={e.log.splitlines()[:1]}")
        clean(e)

    # T10 drop_caches not writable -> 3 failures, then gives up cleanly (no tight loop)
    e = Env(free=int(0.5 * GB), cache=GB)
    e.drop_fail = True
    e = run(e, 3600, shell=shell)
    check("T10 drop failure: gives up after 3 tries, exit 0, lock removed" + sfx,
          e.log.count("drop failed") == 3 and "giving up" in e.log and e.exit == 0 and not e.lock_left,
          f"fails={e.log.count('drop failed')} t_end={e.t}")
    clean(e)

    # T11 unreadable/garbage meminfo -> never drops, keeps running
    e = Env(free=int(0.2 * GB), cache=GB)
    e.garbage = True
    e = run(e, 120, shell=shell)
    check("T11 garbage meminfo: no drops, no errors, keeps running" + sfx, not e.drops and e.t >= 120 and e.exit == 0,
          f"drops={len(e.drops)} err={e.stderr.strip()[:60]}")
    clean(e)

    # T12 log rotation (LOGMAX forced to 3000 bytes)
    e = run(Env(free=int(0.7 * GB), cache=0, cache_rate=10 * 1024), 3600, overrides={"LOGMAX": 3000}, shell=shell)
    size = len(e.log.encode())
    check("T12 log stays bounded and keeps the newest lines" + sfx, size <= 3000 + 200 and "stopped" in e.log, f"log bytes={size}")
    clean(e)

    # T13 suspend / clock jump of 2 h inside one nap -> no burst of drops afterwards
    e = Env(free=int(1.5 * GB), cache=0, cache_rate=1024)
    e.at(60.0, lambda s: setattr(s, "t", s.t + 7200))
    e = run(e, 7400, shell=shell)
    after = [x for x in e.drops if 7260 <= x[0] <= 7300]
    check("T13 clock jump (suspend): no drop burst" + sfx, len(after) <= 1, f"drops right after jump={len(after)}")
    clean(e)

    # T14 the app restarts with a new pid -> followed
    e = Env(free=int(0.5 * GB), cache=GB)
    e.at(30.0, lambda s: (setattr(s, "alive", False)))
    def back(s):
        s.alive = True; s.pid = "5555"; s.cache = GB; s.free = int(0.5 * GB)
    e.at(70.0, back)
    e = run(e, 130, shell=shell)
    later = [x for x in e.drops if x[0] >= 70]
    check("T14 the app restart (new pid) is followed" + sfx, bool(later) and later[0][0] <= 70 + 30 + 3, f"first drop after restart t={later[0][0] if later else None}")
    clean(e)

    # T15 pid reuse: the app dies but its /proc/<pid> stays (pid reused) -> noticed within 20 checks
    e = Env(free=int(3 * GB))
    def die_keep_dir(s):
        s.keep_procdir = True; s.alive = False
    e.at(30.0, die_keep_dir)
    e = run(e, 200, shell=shell, overrides={"POLL": 5, "FAST_POLL": 5})
    idle = next((t for (t, d) in e.naps if d == 3.0 and t >= 30), None)
    check("T15 reused pid noticed within 20 checks (back to idle polling)" + sfx, idle is not None and idle <= 30 + 20 * 5 + 5,
          f"idle polling from t={idle}")
    clean(e)

    # T17 cache cap: 1.5 GB free, 1 GB of mapped (non-droppable) files, new cache at 50 MB/s
    e = run(Env(free=int(1.9 * GB), cache=0, mapped=GB, cache_rate=50 * 1024), 120, overrides={"CAP_KB": 524288}, shell=shell)
    gains = [(round(t), (a - b) // 1024) for (t, b, a) in e.drops]
    first_cache = re.search(r"drop\(cache\)", e.log)
    check("T17 cache cap: one learning drop, then a drop per ~512 MB of new cache; the 1 GB mapped part is ignored" + sfx,
          first_cache and len(gains) >= 4 and gains[0][1] == 0 and all(400 <= g <= 700 for (_, g) in gains[1:6])
          and all(9 <= b[0] - a[0] <= 15 for a, b in zip(gains[1:6], gains[2:6])),
          f"drops (t, MB freed)={gains[:5]}")
    clean(e)

    # T18 no cap drops while MemFree >= HIGH (2.5 GB), however large the cache
    e = run(Env(free=int(2.6 * GB), cache=4 * GB), 300, shell=shell)
    check("T18 no drops while MemFree >= 2.5 GB" + sfx, not e.drops, f"drops={len(e.drops)}")
    clean(e)

    # T19 telemetry: one status line per minute while gaming, with PSI; none while idle
    e = run(Env(free=3 * GB), 600, shell=shell)
    hb = re.findall(r"hb free (\d+)kB filecache (\d+)kB psi_full10 ([\d.]+) stall (\d+)ms drops (\d+)", e.log)
    check("T19 heartbeat every 60 s with PSI + stall ms" + sfx, 9 <= len(hb) <= 11 and hb[1][2] == "0.20" and 100 <= int(hb[2][3]) <= 140,
          f"lines={len(hb)} sample={hb[2] if len(hb) > 2 else None}")
    clean(e)
    e = run(Env(alive=False), 600, shell=shell)
    check("T19b no heartbeat while the app is closed" + sfx, " hb " not in e.log, "")
    clean(e)

    # T20 without plus: never touches memory blocks; start + heartbeat report offline block count
    e = Env(free=3 * GB)
    e.blocks = {352: ("online", "Movable"), 360: ("offline", "Movable Normal"), 361: ("offline", "Movable Normal"), 200: ("online", "Normal")}
    e = run(e, 130, shell=shell)
    states = {n: open(os.path.join(e.wd, "sys", f"memory{n}", "state")).read().strip() for n in (360, 361)}
    check("T20 without plus: blocks untouched, offline count logged" + sfx,
          states == {360: "offline", 361: "offline"} and "offline_blocks=2" in e.log and "offline_blocks 2" in e.log,
          f"states={states}")
    clean(e)

    # T21 plus: onlines the parked blocks as Normal (the zone the GPU can use) once per app
    # start; a block that may only go to Movable goes there; online blocks are left alone
    e = Env(free=3 * GB)
    e.blocks = {352: ("online", "Movable"), 360: ("offline", "Movable Normal"), 361: ("offline", "Normal"),
                362: ("offline", "Movable Normal"), 363: ("offline", "Movable")}
    def reoffline(s):
        open(os.path.join(s.wd, "sys", "memory360", "state"), "w").write("offline\n")
    e.at(50.0, reoffline)  # driver puts one back offline mid-game: script must NOT fight it
    e = run(e, 120, args=("plus",), shell=shell)
    st_ = {n: open(os.path.join(e.wd, "sys", f"memory{n}", "state")).read().strip() for n in (352, 360, 361, 362, 363)}
    check("T21 plus: parked blocks go to Normal, Movable-only ones to Movable, once, and the driver is not fought" + sfx,
          st_ == {352: "online", 360: "offline", 361: "online_kernel", 362: "online_kernel", 363: "online_movable"}
          and e.log.count("onlined 3 blocks as Normal and 1 as Movable") == 1
          and "plus=1 zone=normal" in e.log and "com.droiddeck.launcher started (pid 4242)" in e.log,
          f"states={st_} log={[l for l in e.log.splitlines() if 'onlined' in l]}")
    clean(e)

    # T21c plus with no parked blocks (fresh boot): Movable blocks that are on are moved to
    # Normal one by one, except the lowest one; a block the kernel refuses stays as it was
    e = Env(free=3 * GB)
    e.blocks = {n: ("online", "Movable") for n in range(352, 364)}
    e.blocks[362] = ("online", "Movable", "ro")
    e.blocks[200] = ("online", "Normal")
    e = run(e, 30, args=("plus",), shell=shell)
    st_ = {n: open(os.path.join(e.wd, "sys", f"memory{n}", "state")).read().strip() for n in range(352, 364)}
    check("T21c plus on a fresh boot: on Movable blocks above the lowest one move to Normal, a refused one stays" + sfx,
          st_[352] == "online" and all(st_[n] == "online_kernel" for n in range(353, 364) if n != 362)
          and st_[362] == "online" and "moved 10 from Movable to Normal (1 refused)" in e.log and not e.stderr.strip(),
          f"states={st_} log={[l for l in e.log.splitlines() if 'moved' in l]} err={e.stderr.strip()[:80]}")
    clean(e)

    # T21d back from sleep: the driver parked a block while the handheld slept; plus runs once
    # more right after the gap, and not again while the game goes on
    e = Env(free=3 * GB)
    e.blocks = {352: ("online", "Movable"), 360: ("offline", "Movable Normal")}
    def sleep_and_park(s):
        open(os.path.join(s.wd, "sys", "memory360", "state"), "w").write("offline\n")
        s.t += 300.0                     # five minutes pass in one step: the handheld slept
    e.at(40.0, sleep_and_park)
    e = run(e, 420, args=("plus",), shell=shell)
    st360 = open(os.path.join(e.wd, "sys", "memory360", "state")).read().strip()
    back = [l for l in e.log.splitlines() if "back after" in l]
    check("T21d back from sleep: parked RAM goes to Normal again once, right after the gap" + sfx,
          st360 == "online_kernel" and len(back) == 1 and "onlined 1 blocks as Normal" in back[0]
          and e.log.count("onlined 1 blocks as Normal") == 2 and not e.stderr.strip(),
          f"state={st360} back={back} err={e.stderr.strip()[:80]}")
    clean(e)

    # T21b PLUS_ZONE=movable in dropcache.conf: the behaviour up to 8.1, Normal-only blocks skipped
    e = Env(free=3 * GB)
    e.blocks = {360: ("offline", "Movable Normal"), 361: ("offline", "Normal")}
    e.blocks.update({n: ("online", "Movable") for n in range(370, 380)})
    e = run(e, 30, args=("plus",), shell=shell, conf="PLUS_ZONE=movable\n")
    st_ = {n: open(os.path.join(e.wd, "sys", f"memory{n}", "state")).read().strip() for n in (360, 361)}
    check("T21b PLUS_ZONE=movable: blocks go to Movable as up to 8.1, Normal-only ones are skipped" + sfx,
          st_ == {360: "online_movable", 361: "offline"} and "onlined 0 blocks as Normal and 1 as Movable, moved 0" in e.log
          and all(open(os.path.join(e.wd, "sys", f"memory{n}", "state")).read().strip() == "online" for n in range(370, 380))
          and "zone=movable" in e.log and "ignored" not in e.log,
          f"states={st_} log={[l for l in e.log.splitlines() if 'onlined' in l or 'ignored' in l]}")
    clean(e)

    # T26 the way back: one check after the app closed, the RAM goes back to Movable after
    # freeing; a refused block stays in Normal and is tried again 10 checks later; the
    # kernel's own RAM below the Movable zone is never touched
    def states(wd, ns):
        return {n: open(os.path.join(wd, "sys", f"memory{n}", "state")).read().strip() for n in ns}
    e = Env(free=3 * GB)
    e.blocks = {200: ("online", "Normal"), 352: ("online", "Movable")}
    e.blocks.update({n: ("online", "Normal") for n in range(353, 368)})
    e.blocks[368] = ("online", "Normal", "ro")
    e.at(60.0, lambda s: setattr(s, "alive", False))
    e.at(200.0, lambda s: os.chmod(os.path.join(s.wd, "sys", "memory368", "state"), 0o644))
    e = run(e, 500, args=("plus",), shell=shell)
    st_ = states(e.wd, [200, 352, *range(353, 369)])
    closed = [l for l in e.log.splitlines() if " closed: " in l]
    retry = [l for l in e.log.splitlines() if "retry:" in l]
    t_closed = int(closed[0].split()[0][2:]) - 100000 if closed else None
    t_retry = int(retry[0].split()[0][2:]) - 100000 if retry else None
    calls = read(J(e.wd, "dropall_calls")).split()
    check("T26 way back: one check after the app closed, freed first, 15 blocks back, the refused one tried again 10 checks later" + sfx,
          closed and "com.droiddeck.launcher closed: put 15 blocks back in Movable (1 refused, they stay in Normal)" in closed[0]
          and 80 <= t_closed <= 100 and retry and "put 1 more blocks back in Movable (0 still in Normal)" in retry[0]
          and 370 <= t_retry <= 410 and len(retry) == 1 and calls == ["dropall"]
          and all(st_[n] == "online_movable" for n in range(353, 369))
          and st_[200] == st_[352] == "online" and "restore=1" in e.log and not e.stderr.strip(),
          f"closed={closed} t={t_closed} retry={retry} t={t_retry} calls={calls} states={st_} err={e.stderr.strip()[:80]}")
    clean(e)

    # T26b no app open at the start: blocks left in Normal by an earlier run go back at once;
    # PLUS_RESTORE=0, starting without plus, or PLUS_ZONE=movable leave them where they are
    blocks = {352: ("online", "Movable"), 360: ("online", "Normal"), 361: ("online", "Normal")}
    got = {}
    for label, args, conf in (("plus", ("plus",), None), ("PLUS_RESTORE=0", ("plus",), "PLUS_RESTORE=0\n"),
                              ("no plus", (), None), ("PLUS_ZONE=movable", ("plus",), "PLUS_ZONE=movable\n")):
        e = Env(alive=False)
        e.blocks = dict(blocks)
        e = run(e, 40, args=args, shell=shell, conf=conf)
        got[label] = (states(e.wd, [360, 361]), "put 2 blocks back" in e.log, os.path.exists(J(e.wd, "dropall_calls")),
                      e.stderr.strip())
        clean(e)
    check("T26b no app at the start: leftovers go back with plus; PLUS_RESTORE=0, no plus or PLUS_ZONE=movable keep them" + sfx,
          got["plus"][:3] == ({360: "online_movable", 361: "online_movable"}, True, True)
          and all(got[k][:3] == ({360: "online", 361: "online"}, False, False) for k in ("PLUS_RESTORE=0", "no plus", "PLUS_ZONE=movable"))
          and not any(v[3] for v in got.values()),
          f"{got}")

    # T26f stopped before the way back (the app closed at 60 s, the RAM would go back at
    # 80-100 s, the stop comes at 70 s): the RAM goes back on the way out, freed first
    e = Env(free=3 * GB)
    e.blocks = {200: ("online", "Normal"), 352: ("online", "Movable")}
    e.blocks.update({n: ("online", "Normal") for n in range(353, 368)})
    e.at(60.0, lambda s: setattr(s, "alive", False))
    e = run(e, 70, args=("plus",), shell=shell)
    st_ = states(e.wd, [200, 352, *range(353, 368)])
    lines = e.log.splitlines()
    gone = [l for l in lines if "stopped: put" in l]
    calls = read(J(e.wd, "dropall_calls")).split()
    check("T26f stopped before the way back: the RAM goes back on the way out, freed first" + sfx,
          gone and "stopped: put 15 blocks back in Movable (0 refused)" in gone[0]
          and lines.index(gone[0]) > max(i for i, l in enumerate(lines) if l.endswith(" stopped"))
          and not any(" closed: " in l for l in lines) and calls == ["dropall"]
          and all(st_[n] == "online_movable" for n in range(353, 368))
          and st_[200] == st_[352] == "online" and e.exit == 0 and not e.lock_left and not e.stderr.strip(),
          f"gone={gone} calls={calls} states={st_} exit={e.exit} err={e.stderr.strip()[:80]}")
    clean(e)

    # T26g stopped while the game is still open: the RAM stays in Normal (the next start gives
    # it back), nothing is freed, and the log says so; PLUS_RESTORE=0 keeps it without a word
    got = {}
    for label, conf in (("default", None), ("PLUS_RESTORE=0", "PLUS_RESTORE=0\n")):
        e = Env(free=3 * GB)
        e.blocks = {n: ("online", "Movable") for n in range(352, 360)}
        e.blocks.update({n: ("online", "Normal") for n in range(360, 364)})
        e = run(e, 40, args=("plus",), shell=shell, conf=conf)
        got[label] = (states(e.wd, range(360, 364)), [l for l in e.log.splitlines() if "stopped while" in l or "stopped: put" in l],
                      os.path.exists(J(e.wd, "dropall_calls")), e.exit, e.stderr.strip())
        clean(e)
    check("T26g stopped with the game open: the RAM stays in Normal and the log says why; PLUS_RESTORE=0 stays quiet" + sfx,
          all(v[0] == {n: "online_kernel" for n in range(360, 364)} or v[0] == {n: "online" for n in range(360, 364)} for v in got.values())
          and len(got["default"][1]) == 1 and "stopped while com.droiddeck.launcher is open: the RAM stays in Normal until the next start" in got["default"][1][0]
          and got["PLUS_RESTORE=0"][1] == [] and not got["default"][2] and not got["PLUS_RESTORE=0"][2]
          and all(v[3] == 0 and not v[4] for v in got.values()),
          f"{got}")

    # T26d the graphics pools: their size goes into the log line; still over 64 MB after the
    # first drop, they are emptied once more; a retry leaves small pools alone
    e = Env(free=3 * GB)
    e.blocks = {n: ("online", "Movable") for n in range(352, 360)}
    e.blocks[360] = ("online", "Normal", "ro")
    e.at(60.0, lambda s: setattr(s, "alive", False))
    e = run(e, 1000, args=("plus",), shell=shell, extra_env={"SIMPOOLS_AFTER": "20000"},
            setup=lambda wd: open(J(wd, "total_pools_kb"), "w").write("600000\n"))
    closed = [l for l in e.log.splitlines() if " closed: " in l]
    calls = read(J(e.wd, "dropall_calls")).split()
    check("T26d graphics pools: in the log line; emptied once more while over 64 MB, small pools left alone on a retry" + sfx,
          closed and closed[0].endswith("(1 refused, they stay in Normal), graphics pools 585 -> 19 MB")
          and calls == ["dropall", "shrink"] and not e.stderr.strip(),
          f"closed={closed} calls={calls} err={e.stderr.strip()[:80]}")
    clean(e)

    # T26e pools that do not go down: at most two more passes after the drop, and on each
    # retry one shrink plus at most two more
    e = Env(free=3 * GB)
    e.blocks = {n: ("online", "Movable") for n in range(352, 360)}
    e.blocks[360] = ("online", "Normal", "ro")
    e.at(60.0, lambda s: setattr(s, "alive", False))
    e = run(e, 1000, args=("plus",), shell=shell,
            setup=lambda wd: open(J(wd, "total_pools_kb"), "w").write("600000\n"))
    calls = read(J(e.wd, "dropall_calls")).split()
    rest = calls[3:]
    check("T26e pools that stay full: two more passes after the drop, three per retry, never more" + sfx,
          calls[:3] == ["dropall", "shrink", "shrink"] and rest and len(rest) % 3 == 0
          and set(rest) == {"shrink"} and not e.stderr.strip(),
          f"calls={calls} err={e.stderr.strip()[:80]}")
    clean(e)

    # T26c the app is back before that check (a quick restart): nothing is given back
    e = Env(free=3 * GB)
    e.blocks = {352: ("online", "Movable"), 360: ("online", "Normal")}
    e.at(60.0, lambda s: setattr(s, "alive", False))
    def back3(s):
        s.alive = True; s.pid = "7000"
    e.at(75.0, back3)
    e = run(e, 200, args=("plus",), shell=shell)
    check("T26c app back before the check: the RAM stays in Normal" + sfx,
          states(e.wd, [360]) == {360: "online"} and " closed: " not in e.log and e.log.count("started (pid") == 2
          and not os.path.exists(J(e.wd, "dropall_calls")),
          f"state={states(e.wd, [360])} log={[l for l in e.log.splitlines() if 'closed' in l or 'started' in l]}")
    clean(e)

    # T27 the game goes to the background until Android only keeps it cached: that counts as
    # closed, the RAM goes back; back in front, the same process counts as started again
    e = Env(free=3 * GB)
    e.adj = {"4242": 0}
    e.blocks = {n: ("online", "Movable") for n in range(352, 360)}
    e.blocks.update({n: ("online", "Normal") for n in range(360, 364)})
    e.at(60.0, lambda s: s.adj.update({"4242": 999}))
    e.at(200.0, lambda s: s.adj.update({"4242": 0}))
    e = run(e, 260, args=("plus",), shell=shell)
    closed = [l for l in e.log.splitlines() if " closed: " in l]
    t_closed = int(closed[0].split()[0][2:]) - 100000 if closed else None
    check("T27 game cached in the background: the RAM goes back one check later; back in front it counts as started again" + sfx,
          len(closed) == 1 and closed[0].endswith("put 4 blocks back in Movable (0 refused)") and 80 <= t_closed <= 100
          and e.log.count("com.droiddeck.launcher started (pid 4242)") == 2 and not e.stderr.strip(),
          f"closed={closed} t={t_closed} starts={e.log.count('started (pid 4242)')} err={e.stderr.strip()[:80]}")
    clean(e)

    # T22 plus runs again after the app restarts
    e = Env(free=3 * GB)
    e.blocks = {360: ("offline", "Movable Normal")}
    e.at(30.0, lambda s: setattr(s, "alive", False))
    def back2(s):
        s.alive = True; s.pid = "6000"
        open(os.path.join(s.wd, "sys", "memory360", "state"), "w").write("offline\n")
    e.at(70.0, back2)
    e = run(e, 140, args=("plus",), shell=shell)
    check("T22 plus repeats when the app restarts" + sfx, e.log.count("started (pid") == 2, f"{e.log.count('started (pid')} starts logged")
    clean(e)

    # T23 real-device case (12:50-12:55 log): MemFree ~300 MB for 5 min, nothing left to drop
    e = run(Env(free=300 * 1024, cache=0, cache_rate=3 * 1024), 300, shell=shell)
    gaps = [b[0] - a[0] for a, b in zip(e.drops, e.drops[1:])]
    gains = [(a - b) // 1024 for (t_, b, a) in e.drops]
    check("T23 low MemFree with only a trickle of cache: no 'floor' storm (<=15 drops/5 min, each >=50 MB; v7: ~50 x 15 MB)" + sfx,
          len(e.drops) <= 15 and all(g >= 50 for g in gains[1:]), f"drops={len(e.drops)} gains={gains[:6]} (first = start-up learning drop)")
    clean(e)

    # T24 ...but a new spike during that state is still caught right away
    e = Env(free=300 * 1024, cache=0, cache_rate=3 * 1024)
    def spike2(s):
        s.free = 100 * 1024; s.cache += 600 * 1024
    e.at(100.5, spike2)
    e = run(e, 130, shell=shell)
    d = [x for x in e.drops if x[0] >= 100.5]
    check("T24 spike during low state still caught within 3 s" + sfx, d and d[0][0] - 100.5 <= 3.0, f"first drop after spike t={d[0][0] if d else None}")
    clean(e)

    # T25 script file replaced while it runs (the v7 -> v7.1 update case): still stops cleanly, no stray waits
    def replace_then_stop(s):
        if s.t >= 20 and not getattr(s, "replaced", False):
            s.replaced = True
            body = open(s.path).read()
            with open(s.path, "w") as f:
                f.write("# " + "x" * 300 + "\n" + body + "\n      nap 60\n    fi\n  nap $POLL\ndone\n")
        if s.t >= 30 and not getattr(s, "stopped", False):
            s.stopped = True
            open(os.path.join(s.wd, "dropcache_stop"), "w").close()
    e = run(Env(free=3 * GB), 1000, shell=shell, actions=replace_then_stop)
    late = [d for (t_, d) in e.naps if t_ >= 30]
    check("T25 file replaced while running: exits within one check after stop, no stray 'nap 60'" + sfx,
          e.exit == 0 and not e.lock_left and e.t <= 36 and 60.0 not in late, f"exit={e.exit} t_end={e.t} naps after stop={late}")
    clean(e)

    # T28 a drop that fails is followed by a wait of a minute: that wait is not the handheld
    # having slept, so plus does not run again
    e = Env(free=int(0.3 * GB), cache=GB)
    e.drop_fail = True
    e.blocks = {352: ("online", "Movable"), 360: ("offline", "Movable Normal")}
    e = run(e, 200, args=("plus",), shell=shell)
    check("T28 the wait after a failed drop is not taken for sleep: no 'back after'" + sfx,
          "back after" not in e.log and e.log.count("drop failed") == 3,
          f"fails={e.log.count('drop failed')} back={[l for l in e.log.splitlines() if 'back after' in l][:2]}")
    clean(e)

    # T29 the stall in the first status line after an app start is not the stall of all the
    # time the app was closed
    e = Env(free=3 * GB)
    e.at(100.0, lambda s: setattr(s, "alive", False))
    def back4(s):
        s.alive = True; s.pid = "5555"
    e.at(700.0, back4)
    e = run(e, 800, shell=shell)
    lines = e.log.splitlines()
    at = next((n for n, l in enumerate(lines) if "started (pid 5555)" in l), len(lines))
    stalls = [int(m.group(1)) for m in (re.search(r" hb .* stall (\d+)ms", l) for l in lines[at:]) if m]
    check("T29 heartbeat after an app start: the stall counts from that start, not from the last session" + sfx,
          len(stalls) >= 2 and stalls[0] <= 130 and all(100 <= s <= 140 for s in stalls[1:]), f"stall ms after the restart={stalls}")
    clean(e)

    # T30 the lock names another copy (two were started at the same moment and both got in):
    # this one stops at its next check and leaves the lock to the other
    def taken(s):
        if s.t >= 10 and not getattr(s, "taken", False):
            s.taken = True
            with open(J(s.wd, "dropcache.lock", "pid"), "w") as f:
                f.write("1\n")
    e = run(Env(free=3 * GB), 100, shell=shell, actions=taken)
    check("T30 the lock belongs to another copy: this one stops within a check and leaves the lock" + sfx,
          e.t <= 16 and e.exit == 0 and e.lock_left and "another copy" in e.log, f"t={e.t} exit={e.exit} lock left={e.lock_left}")
    clean(e)
    # T30b the lock folder is gone (an uninstall whose stop did not get through): it stops too
    def gone(s):
        if s.t >= 10 and not getattr(s, "gone", False):
            s.gone = True
            shutil.rmtree(J(s.wd, "dropcache.lock"))
    e = run(Env(free=3 * GB), 100, shell=shell, actions=gone)
    check("T30b the lock folder was removed: the script stops within a check" + sfx,
          e.t <= 16 and e.exit == 0 and not e.lock_left, f"t={e.t} exit={e.exit} lock left={e.lock_left}")
    clean(e)

    # T31 another copy is just starting: it has made the lock folder and writes its pid a
    # moment later. This one waits for that pid instead of taking the lock for a leftover.
    def starting(wd):
        os.makedirs(J(wd, "dropcache.lock"))
        lock_pid = J(wd, "dropcache.lock", "pid")
        # a process that stays, named like the script; its pid goes into the lock after 0.4 s
        subprocess.Popen(["sh", "-c", f"sh -c 'sleep 20; :' dropcache_body_standin & p=$!; sleep 0.4; echo $p > '{lock_pid}'"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    e = run(Env(free=3 * GB), 20, shell=shell, setup=starting)
    other = read(J(e.wd, "dropcache.lock", "pid")).strip()
    check("T31 lock folder without a pid yet (a copy that is just starting): waited for, not taken" + sfx,
          "already running" in e.log and not e.naps and e.exit == 0 and e.lock_left and other.isdigit(),
          f"naps={len(e.naps)} exit={e.exit} lock left={e.lock_left} log={e.log.strip()[-70:]!r}")
    if other.isdigit():                 # never "kill 0": that would end the tests themselves
        subprocess.run(["sh", "-c", f"kill {other} 2>/dev/null"], timeout=20)
    subprocess.run(["sh", "-c", "pkill -f dropcache_body_standi[n] 2>/dev/null; true"], timeout=20)
    clean(e)

    # T16 SIGTERM -> exits 0, lock removed
    def term(s):
        if s.t >= 15 and not getattr(s, "termd", False):
            s.termd = True
            s.proc.send_signal(signal.SIGTERM)
    e = run(Env(free=3 * GB), 100, shell=shell, actions=term)
    check("T16 SIGTERM: clean exit, lock removed" + sfx, e.exit == 0 and not e.lock_left, f"exit={e.exit} lock={e.lock_left} t={e.t}")
    clean(e)


def lru_tests(shell):
    """MGLRU: the kernel's newer page reclaim, only while a watched app is open (9.5)."""
    sfx = f" ({PKG}, {shell})"

    def play(conf, was="0x0000", t=120, close=None):
        e = Env(free=2 * GB, cache=1 * GB)
        if close:
            e.at(close, lambda s: setattr(s, "alive", False))
        seen = []
        def setup(wd):
            if was is not None:
                open(J(wd, "lru_gen"), "w").write(was + "\n")
        e.at(30, lambda s: seen.append(read(J(s.wd, "lru_gen")).strip()))
        run(e, t, shell=shell, conf=conf, setup=setup)
        e.seen, e.lru = seen, read(J(e.wd, "lru_gen")).strip()
        return e

    e = play("")
    check("L1 MGLRU not set: the kernel's setting is not touched" + sfx, e.seen == ["0x0000"] and e.lru == "0x0000" and "MGLRU" not in e.log, f"{e.seen} {e.lru}")
    clean(e)
    e = play("MGLRU=on\n", close=60)
    check("L2 MGLRU=on: on while the app is open, then put back" + sfx,
          e.seen == ["y"] and e.lru == "0x0000" and e.log.count("MGLRU on") == 1 and e.log.count("MGLRU off") == 1 and not e.stderr.strip(), f"{e.seen} {e.lru} {e.stderr[:80]}")
    clean(e)
    e = play("MGLRU=on\n", t=60)
    check("L3 stopped with the app open: put back too" + sfx, e.seen == ["y"] and e.lru == "0x0000", f"{e.seen} {e.lru}")
    clean(e)
    e = play("MGLRU=on\n", was="0x0007", close=60)
    check("L4 Android has it on already: left alone, also afterwards" + sfx, e.seen == ["0x0007"] and e.lru == "0x0007" and e.log.count("MGLRU") == 1, f"{e.seen} {e.lru}")
    clean(e)
    e = play("MGLRU=on\n", was=None)
    check("L5 a kernel without it: said once, everything else goes on" + sfx,
          e.log.count("this kernel does not have it") == 1 and not os.path.exists(J(e.wd, "lru_gen")) and e.exit == 0 and not e.stderr.strip(), f"{e.stderr[:80]}")
    clean(e)


def hold_tests(shell):
    """HOLD_CACHE: the kernel keeps the file cache for some seconds when little RAM is available (9.5)."""
    sfx = f" ({PKG}, {shell})"

    def step(play, was="100", conf="", lmkd="x com.android.launcher3 x", steps=80, asked=None, moved=None, home="100"):
        """hold_cache by itself: play(n) -> (available MB, full stall ms in all) at step n. -> what
        swappiness was at each step, the log, the files left, the nap lengths. asked: the step at which the
        killer gets to the home screen, moved: at which Android gives the home screen another place"""
        wd = tempfile.mkdtemp(prefix="ddtest_")
        os.makedirs(J(wd, "proc", "4242")); os.makedirs(J(wd, "proc", "777")); open(J(wd, "proc", "777", "oom_score_adj"), "w").write(home + "\n")
        path = instrument(PACKAGES[PKG], wd)
        text = read(path)
        assert text.count('main "$@"; exit $?') == 1
        text = text.replace('main "$@"; exit $?', f'log_bytes=0; . "$TUNEF"; read_config; boot_id=b1; app_pid=4242; hold_pid=; ear_pid=; hold_on; [ -n "$hold_pid" ] && wait "$hold_pid"; exit 0')
        open(path, "w", newline="\n").write(text)
        for n in range(steps + 1):
            av, st = play(n)
            open(J(wd, f"m{n}"), "w").write(f"MemTotal: 16000000 kB\nMemFree: 60000 kB\nMemAvailable: {int(av * 1024)} kB\nSwapFree: 1 kB\n")
            open(J(wd, f"p{n}"), "w").write(f"some avg10=0 avg60=0 avg300=0 total=1\nfull avg10=0 avg60=0 avg300=0 total={int(st * 1000)}\n")
        shutil.copy(J(wd, "m0"), J(wd, "meminfo")); shutil.copy(J(wd, "p0"), J(wd, "psi")); open(J(wd, "clock"), "w").write("1\n")
        if was is not None:
            open(J(wd, "swappiness"), "w").write(was + "\n")
        if lmkd:
            open(J(wd, "lmkd"), "w").write(lmkd)
        open(J(wd, "dropcache.conf"), "w").write(conf)
        open(J(wd, "hold_steps"), "w").write('cat "$SIMDIR/swappiness" >> "$SIMDIR/seen"; echo "$1" >> "$SIMDIR/naps"\n'
            f'[ $_hn -lt {steps} ] || rm -rf "$SIMDIR/proc/4242"\ncp "$SIMDIR/m$_hn" "$MEMINFO"; cp "$SIMDIR/p$_hn" "$PSIF"\n'
            + (f'[ $_hn != {asked} ] || {{ echo "kill_one_process(777): taskname=com.android.launcher3,MemAvailable=76800" > "$SIMDIR/k"; mv "$SIMDIR/k" "$SIMDIR/killer"; until [ -s "$ASKEDF" ]; do sleep 0.01; done; }}\n' if asked else "")
            + (f'[ $_hn != {moved} ] || echo 0 > "$SIMDIR/proc/777/oom_score_adj"\n' if moved else ""))
        p = subprocess.run([as_sh(shell), path], capture_output=True, text=True, timeout=60, env=sim_env(wd, shell))
        out = read(J(wd, "seen")).split(), read(J(wd, "dropcache_log.txt")), os.path.exists(J(wd, "dropcache_swappiness")) or os.path.exists(J(wd, "dropcache_asked")), read(J(wd, "naps")).split(), read(J(wd, "swappiness")).strip(), p.stderr
        shutil.rmtree(wd)
        return out

    seen, log_, left, naps, end, err = step(lambda n: (400 if n < 10 else 250, 0))
    check("H1 little RAM is available: held from then on, and put back at the end" + sfx,
          seen[:10] == ["100"] * 10 and seen[10:] == ["200"] * 70 and end == "100" and not left
          and set(naps) == {"0.5"} and log_.count("file cache held: available 256000kB") == 1 and not err.strip(), f"{seen} {end} {log_!r} {err[:80]}")
    seen, log_, left, naps, end, err = step(lambda n: (250, n * 100))
    check("H2 while everything stalls (the game loads): not held" + sfx, set(seen) == {"100"} and "held" not in log_ and not left, f"{seen}")
    seen, log_, left, naps, end, err = step(lambda n: (250, 0 if n < 10 else min(n - 9, 10) * 700))
    check("H3 a stall of three seconds while held: let go until it is calm again" + sfx,
          seen[3:14] == ["200"] * 11 and seen[14:21] == ["100"] * 7 and set(seen[23:]) == {"200"} and end == "100" and "held 2 times in all" in log_, f"{seen} {end} {log_!r}")
    seen, log_, left, naps, end, err = step(lambda n: (250, n * 40))
    check("H3b small stalls that never make three seconds within ten: it stays held" + sfx, set(seen[4:]) == {"200"}, f"{seen}")
    seen, log_, left, naps, end, err = step(lambda n: (250, 0), asked=20)
    check("H14 the low memory killer got to the home screen: let go, and a look every 2 seconds from then on" + sfx,
          seen[3:20] == ["200"] * 17 and seen[20:] == ["100"] * 60 and set(naps[20:]) == {"2"} and "got to the home screen with 300 MB available" in log_
          and log_.count("got to the home screen") == 1 and end == "100" and not left and not err.strip(), f"{seen} {naps[18:24]} {log_!r} {err[:80]}")
    seen, log_, left, naps, end, err = step(lambda n: (250, 0), asked=20, moved=40)
    check("H15 and Android moved the home screen after that: it is held again" + sfx, seen[20:40] == ["100"] * 20 and set(seen[46:]) == {"200"} and end == "100" and not left, f"{seen}")
    seen, log_, left, naps, end, err = step(lambda n: (3000 if n < 10 else 250, 0))
    check("H4 much RAM is available: a look every 2 seconds, then every half" + sfx, naps[:10] == ["2"] * 10 and set(naps[10:]) == {"0.5"} and "200" in seen[10:16], f"{naps[:14]} {seen[:20]}")
    for title, kw, want in (("H5 a killer without that rule: nothing is done", {"lmkd": "x"}, "100"), ("H6 HOLD_CACHE=off", {"conf": "HOLD_CACHE=off\n"}, "100"),
                            ("H7 Android has 200 already: left alone", {"was": "200"}, "200"), ("H8 a kernel without it", {"was": None}, "")):
        seen, log_, left, naps, end, err = step(lambda n: (250, 0), **kw)
        check(title + sfx, set(seen) <= {want} and end == want and "held" not in log_ and "ignored" not in log_ and not left and not err.strip(), f"{seen[:8]} {end} {log_!r} {err[:80]}")

    seen, log_, left, naps, end, err = step(lambda n: (250, 0), home="600")
    check("H16 the home screen is in the background (one screen): nothing is held" + sfx, set(seen) == {"100"} and "held" not in log_ and not left and not err.strip(), f"{seen[:30]} {log_!r}")
    seen, log_, left, naps, end, err = step(lambda n: (250, 0), home="600", moved=30)
    check("H17 it comes to the other screen: held from the next look on" + sfx, seen[:30] == ["100"] * 30 and set(seen[56:]) == {"200"}, f"{seen}")
    body = read(J(PACKAGES[PKG], "dropcache_body.sh"))
    check("H13 swappiness is read with cat: with read, Android's shell gets only its first digit from the kernel" + sfx,
          'cat "$SWAPPYF"' in body and '< "$SWAPPYF"' not in body and "PROCD/sys" not in body, "")

    # with the whole script around it
    def play(t=120, close=None, was="100", left=None, free=200 * MB, change=None, end=None):
        e = Env(free=free, cache=0); e.cache_rate = 0; e.adj = {"777": 100}
        if close:
            e.at(close, lambda s: setattr(s, "alive", False))
        seen = []
        def look(s):
            time.sleep(0.6); seen.append(read(J(s.wd, "swappiness")).strip())
            if change: open(J(s.wd, "swappiness"), "w").write(change + "\n")
            if end: end(s)
        e.at(30, look)
        def setup(wd):
            open(J(wd, "swappiness"), "w").write(was + "\n"); open(J(wd, "lmkd"), "w").write("com.android.launcher3"); open(J(wd, "boot_id"), "w").write("boot-a\n")
            if left: open(J(wd, "dropcache_swappiness"), "w").write(left + "\n")
        run(e, t, shell=shell, conf="", setup=setup)
        time.sleep(0.2)
        e.got = seen, read(J(e.wd, "swappiness")).strip(), os.path.exists(J(e.wd, "dropcache_swappiness"))
        return e

    for title, kw in (("H9 the app closes: put back", {"close": 60}), ("H10 stopped with the app open: put back", {"t": 60})):
        e = play(**kw)
        check(title + sfx, "file cache held" in e.log and e.got[1:] == ("100", False) and e.exit == 0 and not e.stderr.strip(), f"{e.got} {e.stderr[:80]} {e.log[-200:]!r}")
        clean(e)
    for title, left, want in (("H11 a copy was killed while it held: put back at the next start", "boot-a 90", "90"), ("H12 but not after a reboot", "boot-b 90", "200")):
        e = play(was="200", left=left, free=4 * GB)
        check(title + sfx, e.got[1:] == (want, False) and not e.stderr.strip(), f"{e.got} {e.stderr[:80]}")
        clean(e)


def zram_tests(shell):
    """MORE_ZRAM: a second zram once Android's own is half full (9.5)."""
    sfx = f" ({PKG}, {shell})"

    def kernel(wd, zrams=("zram0",), make=True, prio="32758"):
        """what the Thor shows: 4 GB, lzo-rle, and a kernel that names the next one 1"""
        for z in ("zram0", "zram1"):
            os.makedirs(J(wd, "zblock", z)); os.makedirs(J(wd, "zdev"), exist_ok=True)
            open(J(wd, "zdev", z), "w").close()
        open(J(wd, "zblock", "zram0", "size"), "w").write("8388608\n")
        open(J(wd, "zblock", "zram0", "comp_algorithm"), "w").write("lzo [lzo-rle] lz4 zstd \n")
        os.makedirs(J(wd, "zctl"))
        if make:
            open(J(wd, "zctl", "hot_add"), "w").write("1\n")
        open(J(wd, "boot_id"), "w").write("boot-a\n")
        with open(J(wd, "swaps"), "w") as f:
            f.write("Filename\t\t\t\tType\t\tSize\t\tUsed\t\tPriority\n")
            for z in zrams:
                f.write(f"{J(wd, 'zdev', z)}                        partition\t4194300\t\t856888\t\t{prio}\n")

    def play(left, t=60, conf="", setup=kernel, avail=None, close=None, **kw):
        e = Env(free=2 * GB, cache=1 * GB); e.swap = (4194300, left * 1024)
        if close:
            e.at(close, lambda s: setattr(s, "alive", False))
        run(e, t, shell=shell, conf=conf, setup=setup, **kw)
        e.calls = read(J(e.wd, "swap_calls")).replace(e.wd, "").splitlines()
        return e
    on = "on /zdev/zram1 32757"

    e = play(3000)
    check("Z1 Android's zram is not half full yet: no second one" + sfx, not e.calls and "second zram" not in e.log, f"{e.calls}")
    clean(e)

    e = play(1500, 200)
    z = lambda n: read(J(e.wd, "zblock", "zram1", n)).strip()
    check("Z2 more than half full: one more, as big, same algorithm, filled after Android's own, once" + sfx,
          e.calls[:1] == [on] and sum(c.startswith("on") for c in e.calls) == 1 and z("disksize") == "4194304K" and z("comp_algorithm") == "lzo-rle"
          and "second zram on: 4096 MB (lzo-rle), 1500 of 4095 MB were left" in e.log and not e.stderr.strip(), f"{e.calls} {z('disksize')} {e.stderr[:80]}")
    clean(e)

    e = play(1500, 200, close=60)
    check("Z3 the app closes: taken away again" + sfx, e.calls == [on, "off /zdev/zram1"] and "second zram off" in e.log
          and read(J(e.wd, "zctl", "hot_remove")).strip() == "1" and not os.path.exists(J(e.wd, "dropcache_zram")), f"{e.calls}")
    clean(e)

    e = play(1500, 60)
    check("Z4 stopped with the app open: it stays, and the file says which one it is" + sfx,
          e.calls == [on] and read(J(e.wd, "dropcache_zram")).strip() == "boot-a 1" and "second zram off" not in e.log, f"{e.calls}")
    clean(e)

    def left_over(boot, used="1000"):
        def fn(wd):
            kernel(wd, ("zram0", "zram1"))
            s_ = read(J(wd, "swaps")).splitlines(); s_[2] = f"{J(wd, 'zdev', 'zram1')} partition 4194300 {used} 32757"
            open(J(wd, "swaps"), "w").write("\n".join(s_) + "\n")
            open(J(wd, "dropcache_zram"), "w").write(f"{boot} 1\n")
        return fn
    e = play(3000, 200, setup=left_over("boot-a"), close=1)
    check("Z5 one is left from a copy that was stopped: taken over and taken away" + sfx, e.calls == ["off /zdev/zram1"] and "second zram off" in e.log, f"{e.calls}")
    clean(e)
    e = play(1500, 200, setup=left_over("boot-before"), close=60)
    check("Z6 the file is from before a reboot: that zram is not touched, and with two there already none is added" + sfx,
          not e.calls and not os.path.exists(J(e.wd, "dropcache_zram")), f"{e.calls}")
    clean(e)
    e = play(3000, 200, setup=left_over("boot-a", used="99999999"), close=1)
    check("Z7 no room to unpack what is in it: it stays for now" + sfx, not e.calls and "second zram off" not in e.log and e.exit == 0, f"{e.calls}")
    clean(e)

    def fails(wd):
        kernel(wd); open(J(wd, "swap_fails"), "w").close()
    for title, kw, said in (("Z8 MORE_ZRAM=off", {"conf": "MORE_ZRAM=off\n"}, None),
                            ("Z9 the kernel can't make one", {"setup": lambda wd: kernel(wd, make=False)}, "this kernel can't make one"),
                            ("Z10 Android has no zram", {"setup": lambda wd: kernel(wd, zrams=())}, None),
                            ("Z11 Android does not accept it", {"setup": fails}, "Android did not accept it")):
        e = play(1500, 200, **kw)
        check(title + ": nothing is left behind, said at most once" + sfx, "second zram on" not in e.log and e.log.count("second zram") == (1 if said else 0) and (not said or said in e.log)
              and not os.path.exists(J(e.wd, "dropcache_zram")) and "ignored" not in e.log and not e.stderr.strip() and e.exit == 0, f"{e.calls} {e.stderr[:80]} {e.log[-120:]!r}")
        clean(e)

    e = play(1500, 60, setup=lambda wd: kernel(wd, prio="-2"))
    check("Z12 Android's own has no number of its own (-2): the kernel puts the new one below it by itself" + sfx, e.calls == ["on /zdev/zram1 "], f"{e.calls}")
    clean(e)


def room_tests(shell):
    """EARLY_ROOM: room is made right as the app opens. KEEP_MB: some cache always stays (9.5)."""
    sfx = f" ({PKG}, {shell})"
    adj = {"4242": 0, "700": 905, "701": 250, "702": 100, "703": -800, "704": 700}
    cmd = {"4242": "com.droiddeck.launcher", "700": "com.a", "701": "com.b", "702": "com.home", "703": "system", "704": "com.droiddeck.launcher:x"}

    def kernel(wd, own=(), v1=True):
        os.makedirs(J(wd, "memcg"))
        if v1:
            open(J(wd, "memcg", "cgroup.procs"), "w").close()
            # the kernel fills a new group with files, a plain folder does not: made beforehand
            os.makedirs(J(wd, "memcg", "aynramscript"))
            for n in ("cgroup.procs", "memory.move_charge_at_immigrate"):
                open(J(wd, "memcg", "aynramscript", n), "w").close()
        for p in adj:
            os.makedirs(J(wd, "proc", p), exist_ok=True)
            open(J(wd, "proc", p, "cgroup"), "w").write(f"4:memory:{'/apps/uid_1/pid_' + p if p in own else '/'}\n3:cpuset:/top-app\n0::/uid_1/pid_{p}\n")

    def play(free=3 * GB, cache=2 * GB, t=30, conf="", setup=kernel, **kw):
        e = Env(free=free, cache=cache); e.adj, e.cmd, e.keep_procdir, e.swap = adj, cmd, True, kw.pop("swap", (4194300, 3900000))
        run(e, t, shell=shell, conf=conf, setup=setup, plain=False, **kw)
        e.groups = read(J(e.wd, "group_calls")).splitlines(); e.args = read(J(e.wd, "drop_args")).split()
        return e

    e = play()
    check("R1 the app opens: the apps in the background are compressed, then cache and pools are dropped once, none is closed" + sfx,
          len(e.groups) == 1 and e.groups[0].startswith("empty /aynramscript") and e.args == ["3"] and "2 background apps" in e.log
          and e.log.count("room for the game: free 3145728kB") == 1 and not read(J(e.wd, "kill_calls")) and not e.stderr.strip(), f"{e.groups} {e.args} {e.stderr[:80]} {e.log[-200:]!r}")
    clean(e)
    e = play(setup=lambda wd: kernel(wd, own=("700", "701")))
    check("R2 apps that have a memory group already: that one is emptied" + sfx,
          sorted(e.groups) == ["empty /apps/uid_1/pid_700: ", "empty /apps/uid_1/pid_701: "] and e.args == ["3"], f"{e.groups}")
    clean(e)
    for title, kw, drops in (("R3 much RAM is available: nothing is done", {"free": 5 * GB}, []),
                             ("R4 EARLY_ROOM=off", {"conf": "EARLY_ROOM=off\n"}, []),
                             ("R5 a kernel without these groups: only the cache is dropped", {"setup": lambda wd: kernel(wd, v1=False)}, ["3"]),
                             ("R6 the swap is nearly full: only the cache is dropped", {"swap": (4194300, 300000)}, ["3"])):
        e = play(**kw)
        check(title + sfx, not e.groups and e.args == drops and "ignored" not in e.log and not e.stderr.strip() and e.exit == 0, f"{e.groups} {e.args} {e.stderr[:80]}")
        clean(e)

    def little(s):
        s.free, s.cache = 60 * 1024, 380 * 1024
    def more(s):
        s.free, s.cache = 60 * 1024, 700 * 1024
    e = play(cache=0, conf="EARLY_ROOM=off\n", actions=little, t=200); n = len(e.args); clean(e)
    e = play(cache=0, conf="EARLY_ROOM=off\n", actions=more, t=200); m = len(e.args); clean(e)
    e = play(cache=0, conf="EARLY_ROOM=off\nKEEP_MB=100\n", actions=little, t=200); k = len(e.args); clean(e)
    check("R7 less than KEEP_MB of cache: it is left alone, however little is free" + sfx, n == 0 and m > 10 and k > 1, f"{n} {m} {k}")
    e = play(cache=0, conf="EARLY_ROOM=off\n", actions=little, t=200, setup=lambda wd: (kernel(wd), open(J(wd, "total_pools_kb"), "w").write("300000\n")))
    check("R8 but the graphics pools are emptied, without the cache, once a minute" + sfx, set(e.args) == {"2"} and 3 <= len(e.args) <= 4 and "drop(pools)" in e.log, f"{e.args}")
    clean(e)

    # the game reads its files, then asks for its memory: free RAM falls by 1 GB within two seconds
    def world(fall, new, at=60, later=400 * MB):
        w = Env(free=3 * GB, cache=500 * MB); w.adj, w.cmd, w.keep_procdir, w.swap = adj, cmd, True, (4194300, 3900000)
        w.at(20, lambda s: setattr(s, "cache", s.cache + new))
        for t in (at, at + 1): w.at(t, lambda s: setattr(s, "free", s.free - fall / 2))
        w.at(at + 20, lambda s: setattr(s, "cache", s.cache + new))
        for t in (at + 40, at + 41): w.at(t, lambda s: setattr(s, "free", s.free - later))
        return run(w, at + 70, shell=shell, conf="", setup=kernel, plain=False)
    e = world(1000 * MB, 800 * MB)
    check("R9 the game starts to ask: what piled up since is dropped once, not again later" + sfx,
          e.log.count("drop(start)") == 1 and [round(t) for t, _, _ in e.drops][1:2] in ([60], [61], [62], [63]) and not e.stderr.strip(), f"{e.log.count('drop(start)')} {e.drops} {e.stderr[:80]}")
    check("R10 until then the script looks every second, then as before" + sfx,
          sum(1 for t, n in e.naps if n == 1.0 and t < 58) >= 40 and not [n for t, n in e.naps if t > 66 and n != 3.0], f"{e.naps[:4]} {e.naps[-4:]}")
    clean(e)
    e = world(1000 * MB, 300 * MB); a = e.log.count("drop(start)"); clean(e)
    e = world(600 * MB, 800 * MB, later=300 * MB); b = e.log.count("drop(start)"); clean(e)
    e = world(1000 * MB, 800 * MB, at=640); c = e.log.count("drop(start)"); late = [n for t, n in e.naps if t > 625]; clean(e)
    check("R11 little has piled up, RAM falls slowly, or 10 minutes have passed: no such drop" + sfx, (a, b, c) == (0, 0, 0) and set(late) == {3.0}, f"{a} {b} {c} {late[:4]}")
    e = play(cache=800 * MB, conf="EARLY_ROOM=off\n", t=40); d = [n for t, n in e.naps if n == 1.0]; clean(e)
    check("R12 EARLY_ROOM=off: no look every second" + sfx, not d, f"{d[:5]}")


def pool_tests(shell):
    """A drop also empties the graphics pools when they hold much, once a minute at most (9.5)."""
    sfx = f" ({PKG}, {shell})"

    def refill(s):                      # free memory low and new cache at every look: a drop each time
        s.free, s.cache = 50 * 1024, 300 * 1024
    out = {}
    for name, where, kb in (("big", "total_pools_kb", 300000), ("small", "total_pools_kb", 100000),
                            ("older kernel", "total_pools_kb_ion", 300000), ("not there", None, 0)):
        e = run(Env(free=50 * 1024, cache=300 * 1024), 130, shell=shell, conf="FLOOR_NEW_MB=64\n", actions=refill,
                setup=lambda wd: where and open(J(wd, where), "w").write(f"{kb}\n"))
        args = read(J(e.wd, "drop_args")).split()
        out[name] = (args.count("3"), args.count("1"), e.log.count("kB (emptied)"), e.stderr.strip()[:60])
        clean(e)
    for name in out:
        three, one, logged, err = out[name]
        check(f"G1 graphics pools, {name}: " + ("emptied with a drop, at most once a minute" if name in ("big", "older kernel") else "a plain drop") + sfx,
              one > 10 and not err and three == logged and (2 <= three <= 3 if name in ("big", "older kernel") else three == 0), f"{out[name]}")

    def full(s):                        # much new cache and hardly any free memory: rule cache as well
        s.free, s.cache = 250 * 1024, 1500 * 1024
    e = run(Env(free=250 * 1024, cache=1500 * 1024), 70, shell=shell, actions=full, conf="FLOOR_MB=100\n",
            setup=lambda wd: open(J(wd, "total_pools_kb"), "w").write("300000\n"))
    check("G4 rule cache with hardly any free memory: the pools are emptied too" + sfx, "drop(cache)" in e.log and "(emptied)" in e.log, e.log[-160:].strip())
    clean(e)

    def plenty(s):                      # RAM is not short yet, there is only much new cache
        s.free, s.cache = 1100 * 1024, 1500 * 1024
    e = run(Env(free=1100 * 1024, cache=1500 * 1024), 70, shell=shell, actions=plenty,
            setup=lambda wd: open(J(wd, "total_pools_kb"), "w").write("300000\n"))
    args = read(J(e.wd, "drop_args")).split()
    check("G2 graphics pools: left alone by the rule cache, while there is still RAM" + sfx,
          len(args) > 3 and set(args) == {"1"} and "drop(cache)" in e.log and "emptied" not in e.log, f"{len(args)} drops, {set(args)}")
    clean(e)


    # G3 newer kernels count every pool in /proc/meminfo, the GPU driver's too. That one is used
    e = Env(free=50 * 1024, cache=300 * 1024); e.kreclaim = (600000, 200000)
    run(e, 130, shell=shell, conf="FLOOR_NEW_MB=64\n", actions=refill, setup=lambda wd: open(J(wd, "total_pools_kb"), "w").write("1000\n"))
    check("G3 graphics pools: with KReclaimable in meminfo, all the pools are counted" + sfx,
          "pools 400000kB (emptied)" in e.log and read(J(e.wd, "drop_args")).split().count("3") in (2, 3), e.log[-200:].strip())
    clean(e)


def tuning_limits(pkg):
    """The numbers written at the top of a package's tuning file, in kB."""
    text = read(J(PACKAGES[pkg], "dropcache_tuning.sh"))
    return {k: int(v) for k, v in re.findall(r"^([A-Z_]+)=(\d+)(?=\s|$)", text, re.M)}


def limits_tests(shell):
    """Each package must really decide with the limits written in its own tuning file."""
    sfx = f" ({PKG}, {shell})"
    L = tuning_limits(PKG)
    ram = {"16gb": 15621188, "12gb": 11500000, "8gb": 7800000, "auto": 15621188}[PKG]
    high, cap, low, floor = L["HIGH_KB"], L["CAP_KB"], L["LOW_KB"], L["FLOOR_KB"]

    # L1 above HIGH nothing is dropped, however large the cache
    e = run(Env(free=high + 100 * 1024, cache=4 * GB, memtotal=ram), 120, shell=shell)
    check("L1 free memory above the package's HIGH: no drops" + sfx, not e.drops, f"drops={len(e.drops)} high={high // 1024} MB")
    clean(e)

    # L2 between LOW and HIGH the cache rule drops once more than CAP has built up
    mid = (low + high) // 2
    e = run(Env(free=mid, cache=0, cache_rate=30 * 1024, memtotal=ram), 300, shell=shell,
            actions=lambda s_: setattr(s_, "free", mid))
    gains = [(a - b) // 1024 for (t_, b, a) in e.drops]
    check("L2 between LOW and HIGH: 'cache' drops, each a little over the package's CAP" + sfx,
          len(gains) >= 2 and "drop(cache)" in e.log and "drop(low)" not in e.log
          and all(cap // 1024 < g <= cap // 1024 + 100 for g in gains),
          f"cap={cap // 1024} MB gains={gains[:4]}")
    clean(e)

    # L3 just under FLOOR: 70 MB of new cache is dropped at once, by the floor rule
    e = Env(free=floor - 20 * 1024, cache=0, memtotal=ram)
    def some_cache(s_):
        s_.free -= 70 * 1024; s_.cache += 70 * 1024
    e.at(20.5, some_cache)
    e = run(e, 60, shell=shell)
    d = [x for x in e.drops if x[0] >= 20.5]
    check("L3 just under the package's FLOOR: 70 MB of new cache dropped at the next check, as 'floor'" + sfx,
          d and d[0][0] - 20.5 <= 3.0 and "drop(floor)" in e.log, f"floor={floor // 1024} MB first drop t={d[0][0] if d else None}")
    clean(e)

    # L4 just above FLOOR (and under LOW) the same 70 MB is left alone: too little for 'low'
    e = Env(free=floor + 90 * 1024, cache=0, memtotal=ram)
    e.at(20.5, some_cache)
    e = run(e, 60, shell=shell)
    check("L4 just above FLOOR: 70 MB of new cache is not worth a drop" + sfx, len(e.drops) <= 1 and all(t_ < 20 for (t_, b, a) in e.drops),
          f"drops={[(round(t_), (a - b) // 1024) for (t_, b, a) in e.drops]}")
    clean(e)


def pace_tests(shell):
    """The two optional refinements: checking faster while memory is short, and leaving
    alone files that are read straight back in. Both are off unless switched on."""
    FAST = {"FAST_POLL": 1}
    REREAD = {"REREAD_KB": 131072}
    sfx = f" ({PKG}, {shell})"
    MBk = 1024

    # F1 the pace follows free memory
    e = run(Env(free=int(0.7 * GB)), 30, shell=shell, overrides=FAST)
    e2 = run(Env(free=3 * GB), 30, shell=shell, overrides=FAST)
    e3 = run(Env(free=int(0.7 * GB)), 30, shell=shell)
    check("F1 FAST_POLL=1: a check every second under LOW, every 3 s above; as shipped it is 3 s everywhere" + sfx,
          {d for (_, d) in e.naps} == {1.0} and {d for (_, d) in e2.naps} == {3.0} and {d for (_, d) in e3.naps} == {3.0},
          f"low={ {d for (_, d) in e.naps} } high={ {d for (_, d) in e2.naps} } off={ {d for (_, d) in e3.naps} }")
    clean(e); clean(e2); clean(e3)

    # F2 a loading burst while memory is short is answered within a second
    def burst(s_):
        s_.free = int(0.25 * GB); s_.cache += 600 * MBk
    e = Env(free=int(0.9 * GB), cache=0)
    e.at(50.5, burst)
    e = run(e, 80, shell=shell, overrides=FAST)
    d = [x for x in e.drops if x[0] >= 50.5]
    check("F2 FAST_POLL=1, burst while under LOW: dropped within 1 s (as shipped: up to 3 s)" + sfx, d and d[0][0] - 50.5 <= 1.0,
          f"first drop {d[0][0] - 50.5 if d else None} s after the burst")
    clean(e)

    # R1 the 19:43-19:44 pattern of the 12-01 log: under FLOOR, the same ~66 MB of files come
    #    back about 30 s after every drop
    def hot_files(s_):
        over = s_.cache - 66 * MBk
        if over > 0:
            s_.cache -= over; s_.free += over
    world = lambda: Env(free=350 * MBk, cache=0, mapped=1350 * MBk, cache_rate=int(2.2 * MBk))
    on = run(world(), 300, shell=shell, actions=hot_files, overrides=REREAD)
    off = run(world(), 300, shell=shell, actions=hot_files)
    check("R1 REREAD on: files read straight back in are not dropped over and over (only the 2-minute fallback remains)" + sfx,
          len(on.drops) <= 4 and len(off.drops) >= 8, f"drops in 5 min: {len(on.drops)} (as shipped: {len(off.drops)})")
    clean(on); clean(off)

    # R2 ... but cache that is really new is still dropped at once
    e = world()
    def more(s_):
        s_.added = True; s_.free -= 300 * MBk; s_.cache += 300 * MBk
    e.at(100.5, more)
    def hot_plus(s_):
        if not getattr(s_, "added", False):
            hot_files(s_)
    e = run(e, 130, shell=shell, actions=hot_plus, overrides=REREAD)
    d = [x for x in e.drops if x[0] >= 100.5]
    check("R2 REREAD on: new cache on top of the re-read files is still dropped at the next check" + sfx,
          d and d[0][0] - 100.5 <= 3.0 and (d[0][2] - d[0][1]) // MBk >= 300, f"first drop {d[0][0] - 100.5 if d else None} s later, freed {(d[0][2] - d[0][1]) // MBk if d else None} MB")
    clean(e)


def lmkd_tests(shell):
    """What the script measures about lmkd's watermark. It only goes into the log."""
    sfx = f" ({PKG}, {shell})"
    boost4 = lambda wd: open(J(wd, "perfconfigstore.xml"), "w").write(
        '<Prop Name="ro.lmk.nstrat_psi_complete_ms" Value="70" />\n    <Prop Name="ro.lmk.nstrat_wmark_boost_factor" Value="4" />\n')

    # Z1 the Thor's numbers: boost 4, high 18511 pages, protection 8192 pages -> 427248 kB
    e = Env(free=int(0.6 * GB), cache=0, cache_rate=30 * 1024)
    e.movable_free = 200 * 1024
    e = run(e, 130, shell=shell, setup=boost4)
    start = [l for l in e.log.splitlines() if "lmkd line" in l]
    hb = re.findall(r" hb free (\d+)kB .* normal_free (\d+)kB io_some10 ([\d.]+)$", e.log, re.M)
    dr = re.findall(r"drop\(\w+\): free (\d+)kB -> .* normal_free (\d+)kB$", e.log, re.M)
    check("Z1 lmkd's line worked out as on the Thor (427248 kB); free outside Movable and storage pressure are logged" + sfx,
          start and "lmkd line 427248kB = boost 4 x (high 18511 + protection 8192 pages)" in start[0]
          and hb and all(abs(int(f) - int(n) - 200 * 1024) <= 4 for f, n, io in hb) and hb[0][2] == "0.12"
          and dr and all(abs(int(f) - int(n) - 200 * 1024) <= 4 for f, n in dr) and not e.stderr.strip(),
          f"{start[:1]} hb={hb[:1]} drop={dr[:1]} err={e.stderr.strip()[:60]}")
    clean(e)

    # Z2 no vendor file: boost 1 (lmkd's default). No zoneinfo: says so and carries on.
    e = run(Env(free=3 * GB), 70, shell=shell)
    e2 = Env(free=int(0.6 * GB), cache=0, cache_rate=30 * 1024)
    e2.zones = False
    e2 = run(e2, 70, shell=shell, setup=boost4)
    check("Z2 no vendor settings: boost 1; no zoneinfo: 'unknown' in the log, drops go on as usual" + sfx,
          "lmkd line 106812kB = boost 1 x" in e.log and "lmkd line unknown" in e2.log and "normal_free -kB" in e2.log
          and len(e2.drops) >= 1 and not e.stderr.strip() and not e2.stderr.strip(),
          f"{[l.split(' lmkd ')[-1][:40] for l in (e.log + e2.log).splitlines() if 'lmkd line' in l]} drops={len(e2.drops)} err={e2.stderr.strip()[:60]}")
    clean(e); clean(e2)

    # Z4 the zone lines exactly as the Thor printed them (tests/data/zoneinfo_thor.txt)
    real = read(J(os.path.dirname(os.path.abspath(__file__)), "data", "zoneinfo_thor.txt"))
    e = Env(free=3 * GB)
    e.zones = False
    def thor(wd):
        boost4(wd)
        open(J(wd, "zoneinfo"), "w").write(real)
    e = run(e, 10, shell=shell, setup=thor)
    check("Z4 the Thor's own /proc/zoneinfo: 427248 kB, and 4943304 kB free outside Movable" + sfx,
          "lmkd line 427248kB = boost 4 x (high 18511 + protection 8192 pages), free outside Movable 4943304kB" in e.log
          and not e.stderr.strip(), f"{[l.split(' lmkd ')[-1] for l in e.log.splitlines() if 'lmkd line' in l][:1]} err={e.stderr.strip()[:60]}")
    clean(e)

    # Z3 plus: the line is written again after blocks were switched on
    e = Env(free=3 * GB)
    e.blocks = {360: ("offline", "Movable Normal")}
    e = run(e, 20, shell=shell, args=("plus",), setup=boost4)
    check("Z3 plus: lmkd's line is logged again once blocks were switched on" + sfx, e.log.count("lmkd line 427248kB") == 2,
          f"{e.log.count('lmkd line')} lines")
    clean(e)


def settings_tests(shell):
    """dropcache.conf, the RAM size, several apps, and the launchers from before 8.0."""
    sfx = f" ({PKG}, {shell})"

    # S1 dropcache.conf: CRLF, spaces, comments; bad or hostile lines are ignored, never run
    marker = J(tempfile.gettempdir(), f"dd_marker_{os.getpid()}")
    conf = ("# my settings\r\n"
            "APPS = com.example.one, app.two_x\r\n"
            "LOW_MB=2000   # with a comment behind it\r\n"
            "FLOOR_NEW_MB = 32\r\n"
            f"HIGH_MB=$(touch {marker})\r\n"
            f"APPS=a;touch {marker}\r\n"
            f"CAP_MB=`touch {marker}`\r\n"
            "NOPE=1\r\n"
            "CAP_MB=123456\r\n"
            "PLUS_ZONE=kernel\r\n"
            "PLUS_RESTORE=2\r\n"
            "just text\r\n")
    own = tuning_limits(PKG)
    e = run(Env(free=3 * GB), 20, shell=shell, conf=conf)
    ram = [l for l in e.log.splitlines() if " ram " in l]
    check("S1 config: values applied, CRLF accepted, 8 bad lines ignored, nothing executed" + sfx,
          ram and "low 2048000/131072" in ram[0] and f"floor {own['FLOOR_KB']}/32768" in ram[0]
          and f"high {own['HIGH_KB']} cap {own['CAP_KB']}" in ram[0]
          and ram[0].endswith("apps com.example.one app.two_x") and e.log.count("ignored") == 8 and "zone=normal restore=1" in e.log
          and not os.path.exists(marker) and not e.stderr.strip(),
          f"ram line={ram[:1]} ignored={e.log.count('ignored')} executed={os.path.exists(marker)} err={e.stderr.strip()[:60]}")
    clean(e)

    # S2 the RAM size: auto picks the set for the device, the fixed packages keep theirs
    #    and say so in the log when the device does not match
    own = tuning_limits(PKG)
    sets = {name: tuning_limits(name) for name in ("16gb", "12gb", "8gb")}
    line = lambda name: (f"limits {name} high {sets[name]['HIGH_KB']} cap {sets[name]['CAP_KB']} "
                         f"low {sets[name]['LOW_KB']}/131072 floor {sets[name]['FLOOR_KB']}/65536")
    rams = {"16gb": 15621188, "16gb after a reboot": 15585348, "24gb": 23900000, "12gb": 11500000, "8gb": 7800000}
    got = {}
    for label, kb in rams.items():
        e = run(Env(free=3 * GB, memtotal=kb), 10, shell=shell)
        got[label] = ([l for l in e.log.splitlines() if " ram " in l] or [""])[0], "note:" in e.log, e.stderr.strip()
        clean(e)
    if PKG == "auto":
        want = {"16gb": "16gb", "16gb after a reboot": "16gb", "24gb": "16gb", "12gb": "12gb", "8gb": "8gb"}
        check("S2 auto: 16, 12 and 8 GB devices get their own set; a few MB less after a reboot changes nothing; no notes" + sfx,
              all(line(want[k]) in got[k][0] and not got[k][1] and not got[k][2] for k in rams),
              f"{ {k: v[0].split(' limits ')[-1][:40] for k, v in got.items()} }")
    else:
        fits = {"16gb": ("16gb", "16gb after a reboot", "24gb"), "12gb": ("12gb",), "8gb": ("8gb",)}[PKG]
        check(f"S2 {PKG}: always its own limits; a note in the log exactly when the device is another size" + sfx,
              all(line(PKG) in got[k][0] and got[k][1] == (k not in fits) and not got[k][2] for k in rams),
              f"notes={ {k: v[1] for k, v in got.items()} } line={got['16gb'][0].split(' limits ')[-1][:60]}")
    e = run(Env(free=3 * GB, memtotal=0), 10, shell=shell)
    check("S2b RAM size unreadable: keeps running on the limits of the file" + (" (16 GB set, with a note)" if PKG == "auto" else "") + sfx,
          (line("16gb") if PKG == "auto" else line(PKG)) in e.log and not e.stderr.strip() and (("note:" in e.log) == (PKG == "auto")),
          f"{[l for l in e.log.splitlines() if ' ram ' in l][:1]}")
    clean(e)

    # S3 the real app lookup with several apps. ps and pidof are replaced by stubs on PATH:
    #    the ps stub prints a header and init, as Android's ps does, then $SIMDIR/ps_list.
    tmpbin = tempfile.mkdtemp(prefix="ddbin_")
    with open(J(tmpbin, "pidof"), "w") as f:
        f.write('#!/bin/sh\ncat "$SIMDIR/pidof_$1" 2>/dev/null\n')
    with open(J(tmpbin, "ps"), "w") as f:
        f.write('#!/bin/sh\nprintf \'  PID NAME\\n    1 /system/bin/init\\n    2 [kthreadd]\\n\'\ncat "$SIMDIR/ps_list" 2>/dev/null\n')
    os.chmod(J(tmpbin, "pidof"), 0o755)
    os.chmod(J(tmpbin, "ps"), 0o755)
    stub_first = lambda envv: {"PATH": tmpbin + os.pathsep + envv["PATH"]}
    plist = lambda rows: (lambda wd: open(J(wd, "ps_list"), "w").write("".join(f"{p:>5} {n}\n" for p, n in rows)))
    started = lambda e: [l for l in e.log.splitlines() if "started" in l]
    e = run(Env(free=3 * GB, pid="777"), 40, shell=shell, keep=("findapp",), conf="APPS=app.first,app.second\n",
            extra_env=stub_first(sim_env("x", shell)), setup=plist([("777", "app.second"), ("778", "app.second")]))
    polls = {d for (_, d) in e.naps}
    check("S3 several apps: the second one in the list is found by name, its first pid is used" + sfx,
          "app.second started (pid 777)" in e.log and 3.0 in polls and not e.stderr.strip(),
          f"log={started(e)} polls={polls} err={e.stderr.strip()[:60]}")
    clean(e)
    e = run(Env(free=3 * GB, alive=False), 70, shell=shell, keep=("findapp",), conf="APPS=app.first,app.second\n",
            extra_env=stub_first(sim_env("x", shell)))
    check("S3b several apps, none open: idle polling only" + sfx, {d for (_, d) in e.naps} == {3.0} and "started" not in e.log,
          f"polls={ {d for (_, d) in e.naps} }")
    clean(e)

    # S3c a cached process of the first app (oom_score_adj 999, as Android starts some right
    #     after a boot) is skipped, and the second app, open in front, is found
    e = Env(free=3 * GB, pid="777")
    e.adj = {"555": 999, "777": 0}
    e = run(e, 40, shell=shell, keep=("findapp",), conf="APPS=app.first,app.second\n",
            extra_env=stub_first(sim_env("x", shell)), setup=plist([("555", "app.first"), ("777", "app.second")]))
    check("S3c a cached process (oom_score_adj 999) does not count; the app in front is found" + sfx,
          "app.second started (pid 777)" in e.log and "app.first started" not in e.log
          and not e.stderr.strip(),
          f"log={started(e)} err={e.stderr.strip()[:60]}")
    clean(e)

    # S3d only a cached process after a boot: nothing counts as open, plus moves nothing
    e = Env(free=3 * GB, pid="555")
    e.adj = {"555": 999}
    e.blocks = {352: ("online", "Movable"), 360: ("offline", "Movable Normal")}
    e = run(e, 100, shell=shell, args=("plus",), keep=("findapp",), conf="APPS=app.first\n",
            extra_env=stub_first(sim_env("x", shell)), setup=plist([("555", "app.first")]))
    st360 = open(J(e.wd, "sys", "memory360", "state")).read().strip()
    check("S3d only a cached process after a boot: idle polling, no plus, the parked block stays parked" + sfx,
          {d for (_, d) in e.naps} == {3.0} and "started" not in e.log and st360 == "offline" and not e.stderr.strip(),
          f"polls={ {d for (_, d) in e.naps} } state={st360} err={e.stderr.strip()[:60]}")
    clean(e)

    # S3e the game in a process of its own (Peanuts Native: "<package>:game"), the process
    #     named like the package cached in the background: the game process is the app. A
    #     longer name that only starts with the package (no colon) is another app.
    e = Env(free=3 * GB, pid="777")
    e.adj = {"555": 905, "777": 0}
    e = run(e, 40, shell=shell, keep=("findapp",), conf="APPS=app.first\n", extra_env=stub_first(sim_env("x", shell)),
            setup=plist([("555", "app.first"), ("600", "app.firstx"), ("601", "appXfirst:game"), ("777", "app.first:game")]))
    check("S3e a game in a second process (app.first:game) is found while the main process is cached; app.firstx is not the app" + sfx,
          "app.first:game started (pid 777)" in e.log and "pid 600" not in e.log and "pid 601" not in e.log
          and not e.stderr.strip(), f"log={started(e)} err={e.stderr.strip()[:60]}")
    clean(e)

    # S3f the order of APPS still decides: the first app's second process beats the second
    #     app, even with a lower pid. Names with more colons (Chrome's) count too.
    e = Env(free=3 * GB, pid="777")
    e.adj = {"500": 0, "777": 0}
    e = run(e, 40, shell=shell, keep=("findapp",), conf="APPS=app.first,app.second\n", extra_env=stub_first(sim_env("x", shell)),
            setup=plist([("500", "app.second"), ("777", "app.first:sandboxed_process0:org.x.Service0:0")]))
    check("S3f with two apps open the one earlier in APPS is used, its second process included" + sfx,
          "app.first:sandboxed_process0:org.x.Service0:0 started (pid 777)" in e.log and "pid 500" not in e.log
          and not e.stderr.strip(), f"log={started(e)} err={e.stderr.strip()[:60]}")
    clean(e)

    # S3i the app opens another process that gets a lower pid (seen with DroidDeck on the Thor):
    #     the look every 20 checks stays with the process it had, so nothing starts again
    e = Env(free=3 * GB, pid="777")
    e.adj = {"500": 0, "777": 0}
    e.at(30, lambda s: plist([("500", "app.first:g39"), ("777", "app.first")])(s.wd))
    e = run(e, 200, shell=shell, keep=("findapp",), conf="APPS=app.first\n", extra_env=stub_first(sim_env("x", shell)),
            setup=plist([("777", "app.first")]))
    check("S3i another process of the app with a lower pid: the app does not count as started again" + sfx,
          started(e) and "pid 500" not in e.log and e.log.count("started (pid 777)") == 1 and not e.stderr.strip(),
          f"log={started(e)} err={e.stderr.strip()[:60]}")
    clean(e)

    # S3k a game takes much memory in its first seconds: it is found right away, not after the
    #     30 seconds. Without that the look at the processes stays at 30 seconds
    def opens(drop):
        def fn(s):
            s.alive = True; s.free -= drop
        e = Env(free=4 * GB, alive=False); e.at(4, fn)
        return run(e, 14, shell=shell)
    e, e2 = opens(1 * GB), opens(0)
    check("S3k a game that fills memory is found within seconds" + sfx, "started (pid" in e.log and "started (pid" not in e2.log and e2.finds <= 2 and not e.stderr.strip(),
          f"finds={e.finds}/{e2.finds} err={e.stderr.strip()[:60]}")
    clean(e); clean(e2)

    # S3g ps without process names: pidof finds the process named like the app, as up to 9.0
    e = Env(free=3 * GB, pid="777")
    def by_pidof(wd):
        open(J(wd, "pidof_app.first"), "w").write("777\n")
        plist([("888", "app.first:game")])(wd)
    e = run(e, 40, shell=shell, keep=("findapp",), conf="APPS=app.first\n",
            extra_env={**stub_first(sim_env("x", shell)), "SIMPS": "0"}, setup=by_pidof)
    check("S3g ps gives no names: pidof is used, with a note in the log" + sfx,
          "app.first started (pid 777)" in e.log and "pid 888" not in e.log and "ps gives no process names" in e.log
          and not e.stderr.strip(), f"log={started(e)} err={e.stderr.strip()[:60]}")
    clean(e)

    # S3h the check itself (not hooked): the ps stub lists init, so names are there and no
    #     note is written; a ps that prints nothing leads to the note and to pidof
    e = run(Env(free=3 * GB, pid="777"), 40, shell=shell, keep=("findapp", "psnames"), conf="APPS=app.first\n",
            extra_env=stub_first(sim_env("x", shell)), setup=plist([("777", "app.first:game")]))
    nobin = tempfile.mkdtemp(prefix="ddbin_")
    with open(J(nobin, "ps"), "w") as f:
        f.write("#!/bin/sh\nexit 1\n")
    os.chmod(J(nobin, "ps"), 0o755)
    e2 = run(Env(free=3 * GB, pid="777"), 40, shell=shell, keep=("findapp", "psnames"), conf="APPS=app.first\n",
             extra_env={"PATH": nobin + os.pathsep + tmpbin + os.pathsep + sim_env("x", shell)["PATH"]},
             setup=lambda wd: open(J(wd, "pidof_app.first"), "w").write("777\n"))
    check("S3h the ps check: names found, no note; a ps that fails gives the note and pidof is used" + sfx,
          "app.first:game started (pid 777)" in e.log and "ps gives no process names" not in e.log
          and "app.first started (pid 777)" in e2.log and "ps gives no process names" in e2.log
          and not e.stderr.strip() and not e2.stderr.strip(),
          f"log={started(e)} log2={started(e2)} err={(e.stderr + e2.stderr).strip()[:60]}")
    clean(e); clean(e2)
    shutil.rmtree(nobin, ignore_errors=True)
    shutil.rmtree(tmpbin, ignore_errors=True)

    # S4 how it is started: "plus" argument, ONLINE_MOVABLE=1 (launchers before 8.0), or neither
    e = run(Env(free=3 * GB), 10, shell=shell, extra_env={"ONLINE_MOVABLE": "1"})
    e2 = run(Env(free=3 * GB), 10, shell=shell, args=("plus",))
    e3 = run(Env(free=3 * GB), 10, shell=shell)
    check("S4 plus from the argument and from ONLINE_MOVABLE=1; basic without either; package named in the log" + sfx,
          "plus=1" in e.log and "plus=1" in e2.log and "plus=0" in e3.log
          and re.search(rf"start v[\d.]+ {re.escape(PKG)} plus=0 zone=normal restore=1 uid=", e3.log) is not None, f"{e3.log.splitlines()[:1]}")
    clean(e); clean(e2); clean(e3)

    # S6 the two 8.0 additions can be set from dropcache.conf
    under_low = own["LOW_KB"] - 50 * 1024
    e = run(Env(free=under_low), 30, shell=shell, conf="FAST_POLL=1\nREREAD_MB=128\n")
    e2 = run(Env(free=under_low), 30, shell=shell, conf="FAST_POLL=0\nFAST_POLL=abc\nREREAD_MB=64\n")
    check("S6 config: FAST_POLL=1 gives 1 s checks under LOW; 0 and text are refused and the default (3 s) stays" + sfx,
          {d for (_, d) in e.naps} == {1.0} and "ignored" not in e.log
          and {d for (_, d) in e2.naps} == {3.0} and e2.log.count("ignored") == 2,
          f"polls={ {d for (_, d) in e.naps} }/{ {d for (_, d) in e2.naps} } ignored={e2.log.count('ignored')}")
    clean(e); clean(e2)

    # S7 spaces in front of a key or a comment are fine; an APPS line that names no app is
    #    skipped like any other bad line, so the apps set before it stay
    e = run(Env(free=3 * GB), 10, shell=shell, conf=" APPS=com.lead.space\n   # a comment further in\n  FLOOR_NEW_MB=32\n")
    e2 = run(Env(free=3 * GB), 10, shell=shell, conf="APPS=com.one\nAPPS=,\n")
    ram = ([l for l in e.log.splitlines() if " ram " in l] or [""])[0]
    ram2 = ([l for l in e2.log.splitlines() if " ram " in l] or [""])[0]
    check("S7 config: leading spaces accepted; an APPS line without an app is ignored and the earlier one stays" + sfx,
          ram.endswith("apps com.lead.space") and "/32768 apps" in ram and "ignored" not in e.log
          and ram2.endswith("apps com.one") and e2.log.count("ignored") == 1,
          f"ram={ram[-40:]!r} ignored={e.log.count('ignored')} | ram2={ram2[-30:]!r} ignored={e2.log.count('ignored')}")
    clean(e); clean(e2)

    # S5 the tuning file is missing (only the body was copied): says so and exits, no lock left
    e = run(Env(free=3 * GB), 10, shell=shell, setup=lambda wd: os.remove(J(wd, "dropcache_tuning.sh")))
    check("S5 tuning file missing: one clear log line, exit 1, nothing left running" + sfx,
          "cannot start" in e.log and "dropcache_tuning.sh is missing" in e.log and e.exit == 1 and not e.lock_left and not e.naps,
          f"exit={e.exit} log={e.log.strip()[:90]} err={e.stderr.strip()[:60]}")
    clean(e)


class Device:
    """A scripted install for the control script: a 'user folder' with the package in it
    and an empty install directory. The background script runs for real here (real sleep
    and clock) and watches an app that does not exist, so it just idles."""

    def __init__(self, shell, conf=None, boot=None, overrides=None):
        self.wd = tempfile.mkdtemp(prefix="ddctl_")
        self.user = J(self.wd, "user")
        os.makedirs(self.user)
        os.makedirs(J(self.wd, "proc"))
        instrument(PACKAGES[PKG], self.user, overrides={"APPS": "no.such.app.here", **(overrides or {})},
                   keep=("nap", "drop", "stamp", "findapp", "now"))
        with open(J(self.wd, "meminfo"), "w") as f:
            f.write("MemTotal:       15621188 kB\nMemFree:         3000000 kB\n")
        if conf is not None:
            open(J(self.user, "dropcache.conf"), "w").write(conf)
        self.boot = J(self.wd, "boot_start.sh")
        if boot is not None:
            open(self.boot, "w").write(boot)
        self.env = sim_env(self.wd, shell)
        self.sh = as_sh(shell)
        # no network here: a curl that is offline, unless a test puts its own GitHub first
        nonet = J(self.wd, "nonet")
        os.makedirs(nonet)
        open(J(nonet, "curl"), "w").write('#!/bin/sh\necho "curl: (6) Could not resolve host" >&2\nexit 6\n')
        os.chmod(J(nonet, "curl"), 0o755)
        self.env["PATH"] = nonet + os.pathsep + self.env["PATH"]

    def ctl(self, *args):
        return subprocess.run([self.sh, J(self.user, "dropcache_ctl.sh"), *args], env=self.env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)

    def ictl(self, *args):
        """The installed copy, as the start files run it once the script is installed."""
        return subprocess.run([self.sh, J(self.wd, "dropcache_ctl.sh"), *args], env=self.env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)

    def f(self, name):
        return read(J(self.wd, name))

    def status(self):
        return read(J(self.user, "dropcache_status.txt"))

    def pid(self):
        """pid of the running copy, or None."""
        p = self.f("dropcache.lock/pid").strip()
        return p if p and still_ours(p) else None

    def close(self):
        self.ctl("stop")
        shutil.rmtree(self.wd, ignore_errors=True)


def ver(d):
    """The version of the copy in a Device's user folder."""
    return re.search(r"^VERSION=(\S+)", read(J(d.user, "dropcache_body.sh")), re.M).group(1)


def last_start(log):
    """The newest 'start v...' line of a log."""
    return ([l for l in log.splitlines() if " start v" in l] or [""])[-1]


def still_ours(pid):
    """Is this pid a live copy of the background script?"""
    try:
        return b"dropcache_body" in open(f"/proc/{pid}/cmdline", "rb").read()
    except OSError:
        return False


def control_tests(shell):
    """dropcache_ctl.sh: install and start, restart, stop, autostart, report, uninstall."""
    sfx = f" ({PKG}, {shell})"

    # C1 start plus from the user folder
    d = Device(shell, conf="APPS=no.such.app.here\n")
    r = d.ctl("start", "plus")
    pid1 = d.pid()
    check("C1 start plus: body, tuning and config installed, running, status and mode say so" + sfx,
          r.returncode == 0 and pid1 and d.f("dropcache_body.sh") == read(J(d.user, "dropcache_body.sh"))
          and d.f("dropcache_tuning.sh") == read(J(d.user, "dropcache_tuning.sh"))
          and d.f("dropcache.conf") == "APPS=no.such.app.here\n" and d.f("dropcache.mode").strip() == "plus"
          and f"running (pid {pid1}), plus" in d.status() and f"{PKG} plus=1" in d.f("dropcache_log.txt")
          and not r.stderr.strip(),
          f"rc={r.returncode} pid={pid1} status={d.status().splitlines()[1:2]} err={r.stderr.strip()[:80]}")

    # C2 start again without plus and without a config: the old copy goes, a new one comes
    os.remove(J(d.user, "dropcache.conf"))
    t1 = time.time()
    r = d.ctl("start")
    took = time.time() - t1
    pid2 = d.pid()
    log = d.f("dropcache_log.txt")
    check("C2 start while running: old copy stopped, new copy basic, old config removed, within 8 s" + sfx,
          r.returncode == 0 and pid2 and pid2 != pid1 and not still_ours(pid1)
          and f"stopped (pid {pid1})" in log and log.count("start v") == 2 and "plus=0" in last_start(log)
          and not os.path.exists(J(d.wd, "dropcache.conf")) and d.f("dropcache.mode").strip() == "basic"
          and f"running (pid {pid2}), basic" in d.status() and took < 8,
          f"rc={r.returncode} pids={pid1}->{pid2} took={took:.1f}s status={d.status().splitlines()[1:2]}")

    # C3 report while running
    r = d.ctl("report")
    rep = read(J(d.user, "dropcache_report.txt"))
    check("C3 report: state, installed version and package, config, exit-info section and the log are in it" + sfx,
          r.returncode == 0 and f"running (pid {pid2})" in rep and f"installed: VERSION={VERSION} TUNING={PKG}" in rep
          and "last start: basic" in rep and "(none, defaults in use)" in rep and "-- com.droiddeck.launcher" in rep
          and "== kernel and low memory killer" in rep and "the killer has a rule for the home screen: no" in rep
          and "== log" in rep and f"start v{VERSION}" in rep and "report written" in d.status(),
          f"rc={r.returncode} len={len(rep)} err={r.stderr.strip()[:80]}")

    # C4 stop: quick, even though the copy sits in a 30 s sleep
    t1 = time.time()
    r = d.ctl("stop")
    took = time.time() - t1
    check("C4 stop: copy gone within 5 s, no lock or stop file left, status 'stopped'" + sfx,
          r.returncode == 0 and took < 5 and d.pid() is None and not os.path.exists(J(d.wd, "dropcache.lock"))
          and not os.path.exists(J(d.wd, "dropcache_stop")) and "  stopped" in d.status()
          and f"stopped (pid {pid2})" in d.f("dropcache_log.txt"),
          f"rc={r.returncode} took={took:.1f}s status={d.status().splitlines()[1:2]}")
    r = d.ctl("stop")
    check("C4b stop with nothing running: exit 0, status 'not running'" + sfx,
          r.returncode == 0 and "not running" in d.status() and not r.stderr.strip(), f"rc={r.returncode}")
    d.close()

    # C5 autostart: only our own line in the shared boot file is added, replaced, removed
    d = Device(shell, boot="sh /data/other_tool.sh &\n")
    body = J(d.wd, "dropcache_body.sh")
    r1 = d.ctl("autostart", "on")                      # never started: plus
    on1 = read(d.boot)
    r2 = d.ctl("autostart", "on")
    on2 = read(d.boot)
    st_on = d.status()
    d.ctl("start")                                     # basic: the boot line follows
    on3 = read(d.boot)
    d.ctl("stop")
    r3 = d.ctl("autostart", "off")
    off = read(d.boot)
    check("C5 autostart on (twice): one line, script installed; it follows the last start; off leaves the other tool" + sfx,
          on1 == on2 == f"sh /data/other_tool.sh &\nsh {body} plus > /dev/null 2>&1 &\n"
          and on3 == f"sh /data/other_tool.sh &\nsh {body} > /dev/null 2>&1 &\n"
          and off == "sh /data/other_tool.sh &\n" and os.path.exists(body) and "autostart: on" in st_on
          and "autostart: off" in d.status() and (r1.returncode, r2.returncode, r3.returncode) == (0, 0, 0),
          f"on={on1!r} after basic start={on3!r} off={off!r}")
    os.remove(d.boot)
    d.ctl("autostart", "on")
    only = read(d.boot)
    d.ctl("autostart", "off")
    check("C5b boot file with only our line: created by 'on', removed again by 'off'" + sfx,
          only.count("\n") == 1 and "dropcache_body.sh" in only and not os.path.exists(d.boot), f"on={only!r} left={os.path.exists(d.boot)}")
    # the boot line itself starts the script (this is what the firmware runs at boot)
    d.ctl("autostart", "on")
    subprocess.run([d.sh, d.boot], env=d.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    time.sleep(1.5)
    check("C5c running the boot file starts the script in the saved mode" + sfx,
          d.pid() is not None and "plus=0" in last_start(d.f("dropcache_log.txt")),
          f"pid={d.pid()} log={last_start(d.f('dropcache_log.txt'))[:60]}")

    # C6 uninstall while running, with a boot line and another tool's line present, and the
    # copy of the window program that start leaves in the install dir
    with open(d.boot, "a") as f:
        f.write("sh /data/other_tool.sh &\n")
    with open(J(d.wd, "dropcache_picker.dex"), "w") as f:
        f.write("dex\n")
    r = d.ctl("uninstall")
    left = sorted(f for f in os.listdir(d.wd) if f.startswith("dropcache"))
    check("C6 uninstall: copy stopped, nothing left in the install dir, the other boot line kept, user folder kept" + sfx,
          r.returncode == 0 and left == [] and d.pid() is None and read(d.boot) == "sh /data/other_tool.sh &\n"
          and "uninstalled" in d.status() and os.path.exists(J(d.user, "dropcache_body.sh")),
          f"left={left} boot={read(d.boot)!r} rc={r.returncode} err={r.stderr.strip()[:80]}")
    d.close()

    # C7 a broken copy of the folder: start fails with a clear status instead of half an install
    d = Device(shell)
    os.remove(J(d.user, "dropcache_tuning.sh"))
    r = d.ctl("start")
    check("C7 folder without the tuning file: start fails and says so, nothing is running" + sfx,
          r.returncode == 1 and "start failed: could not copy" in d.status() and d.pid() is None,
          f"rc={r.returncode} status={d.status().splitlines()[1:2]}")
    r = d.ctl("frobnicate")
    check("C8 unknown command: usage text" + sfx, "usage:" in r.stdout, f"out={r.stdout.strip()[:50]}")
    d.close()

    # C9 apps: a stand-in 'pm' lists the installed apps; they are written out sorted
    d = Device(shell)
    tmpbin = tempfile.mkdtemp(prefix="ddpm_")
    with open(J(tmpbin, "pm"), "w") as f:
        f.write('#!/bin/sh\n'
                '[ "$3" = -3 ] || exit 1\n'
                'printf "package:org.example.tool\\r\\npackage:com.winlator\\npackage:com.droiddeck.launcher\\n"\n')
    os.chmod(J(tmpbin, "pm"), 0o755)
    env = dict(d.env, PATH=tmpbin + os.pathsep + d.env["PATH"])
    run_ctl = lambda: subprocess.run([d.sh, J(d.user, "dropcache_ctl.sh"), "apps"], env=env,
                                     stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    r = run_ctl()
    out = read(J(d.user, "dropcache_apps.txt"))
    listed = out.split("The apps you installed, by package name:")[-1].split()
    check("C9 apps: the installed apps, sorted, with how to put them into dropcache.conf" + sfx,
          r.returncode == 0 and listed == ["com.droiddeck.launcher", "com.winlator", "org.example.tool"]
          and "APPS=com.droiddeck.launcher,another.package.name" in out
          and "app list written" in d.status() and not r.stderr.strip(),
          f"rc={r.returncode} listed={listed} err={r.stderr.strip()[:60]}")
    # without 'pm' the app data folders are read. A 'pm' that fails stands in for a missing
    # one, so that the test also holds where a real 'pm' exists (on a device)
    with open(J(tmpbin, "pm"), "w") as f:
        f.write('#!/bin/sh\nexit 1\n')
    os.makedirs(J(d.wd, "data_data", "org.example.tool"))
    os.makedirs(J(d.wd, "data_data", "com.android.chrome"))
    r = run_ctl()
    out = read(J(d.user, "dropcache_apps.txt"))
    check("C9b apps without pm: the app folders are listed instead" + sfx,
          r.returncode == 0 and out.split("All apps on this device, by package name:")[-1].split() == ["com.android.chrome", "org.example.tool"],
          f"rc={r.returncode} out={out[-120:]!r}")
    shutil.rmtree(J(d.wd, "data_data"))
    r = run_ctl()
    check("C9c apps with no way to list apps: says so, exit 1" + sfx,
          r.returncode == 1 and "apps failed" in d.status(), f"rc={r.returncode} status={d.status().splitlines()[1:2]}")
    shutil.rmtree(tmpbin, ignore_errors=True)
    d.close()

    # C10 the window at the start: a stand-in app_process prints what the window would answer.
    # Start writes the ticked apps and the autostart switch into dropcache.conf in the user
    # folder (the rest of that file stays) and starts the script; Cancel changes nothing.
    tmpbin = tempfile.mkdtemp(prefix="ddap_")
    with open(J(tmpbin, "app_process"), "w") as f:
        f.write('#!/bin/sh\necho "$*" > "$SIMDIR/picker_arg"; echo "$AYNRAM_OPTIONS" > "$SIMDIR/picker_options"\n'
                'printf "# a note\\n"\n'
                '[ "$PICKER_ANSWER" = HANG ] && exec sleep 60\n'
                'printf "%s\\n" "$PICKER_ANSWER"\n')
    os.chmod(J(tmpbin, "app_process"), 0o755)

    def start(d, answer, window=True):
        open(J(d.user, "dropcache_picker.dex"), "w").write("dex\n035\n")
        path = (tmpbin + os.pathsep if window else "") + d.env["PATH"]
        env = dict(d.env, PATH=path, PICKER_ANSWER=answer)
        return subprocess.run([d.sh, J(d.user, "dropcache_ctl.sh"), "start", "plus"], env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)

    uconf = lambda d: read(J(d.user, "dropcache.conf"))
    d = Device(shell)
    r = start(d, "APPS com.winlator,com.droiddeck.launcher")
    check("C10 window, no dropcache.conf yet: written with the ticked apps, DroidDeck ticked at first, started" + sfx,
          r.returncode == 0 and uconf(d) == "APPS=com.winlator,com.droiddeck.launcher\n"
          and d.f("picker_arg").strip().endswith("Picker com.droiddeck.launcher off  plus " + ver(d)) and d.f("dropcache_picker.dex") == "dex\n035\n"
          and d.pid() and f"running (pid {d.pid()}), plus. Watching com.winlator com.droiddeck.launcher, autostart off" in d.status()
          and d.f("dropcache.conf") == uconf(d) and not r.stderr.strip(),
          f"rc={r.returncode} conf={uconf(d)!r} arg={d.f('picker_arg').strip()[-40:]} status={d.status().splitlines()[1:2]} err={r.stderr.strip()[:60]}")
    d.close()

    d = Device(shell, conf="# my settings\r\nAPPS = old.app , other.app\r\nLOW_MB=2000\n#APPS=com.droiddeck.launcher,com.example.other\n")
    r = start(d, "APPS a.b")
    pid1 = d.pid()
    check("C10b existing dropcache.conf: its apps are ticked; the APPS line is replaced, other lines stay" + sfx,
          r.returncode == 0 and d.f("picker_arg").strip().endswith("Picker old.app,other.app off  plus " + ver(d))
          and uconf(d) == "# my settings\nLOW_MB=2000\nAPPS=a.b\n" and pid1,
          f"arg={d.f('picker_arg').strip()[-40:]} conf={uconf(d)!r}")
    r = start(d, "CANCEL")
    check("C10c Cancel: nothing changes, the running copy stays" + sfx,
          r.returncode == 0 and uconf(d) == "# my settings\nLOW_MB=2000\nAPPS=a.b\n" and d.pid() == pid1
          and f"menu closed, nothing changed. Still running (pid {pid1}), plus. Watching a.b, autostart off" in d.status(),
          f"pid={pid1}->{d.pid()} status={d.status().splitlines()[1:2]}")
    marker = J(d.wd, "picked_marker")
    r = start(d, f"APPS a.b;touch {marker}")
    check("C10d an answer that is not package names: refused, nothing written, run or restarted" + sfx,
          uconf(d).endswith("APPS=a.b\n") and not os.path.exists(marker) and d.pid() == pid1
          and "start failed: the menu gave back" in d.status(), f"status={d.status().splitlines()[1:2]}")
    r = start(d, "APPS")
    pid2 = d.pid()
    check("C10e nothing ticked: the APPS line goes, so the default applies; restarted" + sfx,
          r.returncode == 0 and "APPS=" not in uconf(d).replace("#APPS=", "") and pid2 and pid2 != pid1
          and "Watching com.droiddeck.launcher, autostart off" in d.status(), f"conf={uconf(d)!r}")
    d.close()

    # C10x what is behind Experimental in the menu
    shown = lambda d: d.f("picker_options").strip()
    d = Device(shell, conf="APPS=a.b\nMORE_ZRAM=off\n#EARLY_ROOM=off\n")
    r = start(d, "CANCEL")
    without = shown(d)
    open(J(d.wd, "lru_gen"), "w").write("0x0000\n")
    r = start(d, "EXPERIMENTAL EARLY_ROOM=on MORE_ZRAM=off MGLRU=off\nAPPS a.b")
    check("C10x Experimental: the menu gets the settings as they are, MGLRU only with a kernel that leaves it off; nothing changed, nothing written" + sfx,
          without == "EARLY_ROOM=on MORE_ZRAM=off" and shown(d) == "EARLY_ROOM=on MORE_ZRAM=off MGLRU=off"
          and uconf(d) == "MORE_ZRAM=off\n#EARLY_ROOM=off\nAPPS=a.b\n", f"{without!r} {shown(d)!r} conf={uconf(d)!r}")
    r = start(d, "EXPERIMENTAL EARLY_ROOM=off MORE_ZRAM=on MGLRU=on\nAPPS a.b")
    changed = uconf(d)
    r = start(d, "CANCEL")
    check("C10y Experimental: changes go into dropcache.conf, a default takes the line out, and the menu shows them the next time" + sfx,
          changed == "EARLY_ROOM=off\nAPPS=a.b\nMGLRU=on\n" and d.f("dropcache.conf") == changed
          and shown(d) == "EARLY_ROOM=off MORE_ZRAM=on MGLRU=on" and "ignored" not in d.f("dropcache_log.txt"), f"conf={changed!r} {shown(d)!r}")
    marker = J(d.wd, "marker")
    r = start(d, f"EXPERIMENTAL EARLY_ROOM=;touch {marker} LOW_MB=1 MGLRU=maybe * MGLRU=off\nAPPS a.b")
    check("C10z Experimental: only the known settings and on or off are taken" + sfx,
          uconf(d) == "EARLY_ROOM=off\nAPPS=a.b\n" and not os.path.exists(marker), f"conf={uconf(d)!r}")
    open(J(d.wd, "lmkd"), "w").write("x com.android.launcher3 x")
    r = start(d, "EXPERIMENTAL EARLY_ROOM=on MORE_ZRAM=on HOLD_CACHE=off MGLRU=off\nAPPS a.b")
    first, off = shown(d), uconf(d)
    r = start(d, "EXPERIMENTAL EARLY_ROOM=on MORE_ZRAM=on HOLD_CACHE=on MGLRU=off\nAPPS a.b")
    check("C10w Experimental: holding the file cache is shown where the low memory killer has that rule" + sfx,
          first == "EARLY_ROOM=off MORE_ZRAM=on HOLD_CACHE=on MGLRU=off" and sorted(off.split()) == ["APPS=a.b", "HOLD_CACHE=off"]
          and shown(d) == "EARLY_ROOM=on MORE_ZRAM=on HOLD_CACHE=off MGLRU=off" and uconf(d) == "APPS=a.b\n", f"{first!r} {off!r} {shown(d)!r} {uconf(d)!r}")
    d.close()

    d = Device(shell)
    r = start(d, "AUTOSTART on\nAPPS com.winlator")
    on_conf, on_boot = uconf(d), read(d.boot)
    r2 = start(d, "AUTOSTART off\nAPPS com.winlator")
    check("C10f the autostart switch: on goes into dropcache.conf and adds the boot line, off takes it out" + sfx,
          r.returncode == 0 and r2.returncode == 0 and on_conf == "APPS=com.winlator\nAUTOSTART=on\n"
          and "dropcache_body.sh plus" in on_boot and d.f("picker_arg").strip().endswith("Picker com.winlator on plus plus " + ver(d))
          and uconf(d) == "APPS=com.winlator\nAUTOSTART=off\n" and "dropcache_body" not in read(d.boot)
          and "autostart off" in d.status(),
          f"conf on={on_conf!r} boot on={on_boot!r} conf off={uconf(d)!r} boot off={read(d.boot)!r}")
    d.close()

    d = Device(shell, conf="AUTOSTART=on\n")
    r = start(d, "", window=False)
    check("C10g no window on the device: starts anyway and follows AUTOSTART from dropcache.conf" + sfx,
          r.returncode == 0 and d.pid() and "dropcache_body.sh plus" in read(d.boot)
          and f"running (pid {d.pid()}), plus" in d.status() and "Watching" not in d.status(),
          f"rc={r.returncode} boot={read(d.boot)!r} status={d.status().splitlines()[1:2]}")
    d.close()

    # C10h the window program failed on the device (as on an Android 15 handheld): it answers
    # ERROR, the script starts anyway, and what the window said goes into the log
    d = Device(shell)
    os.makedirs(J(d.wd, "data_data", "com.example.game"))
    r = start(d, "ERROR")
    log = d.f("dropcache_log.txt")
    check("C10h window answers ERROR: started anyway, app list written, the window's notes in the log" + sfx,
          r.returncode == 0 and d.pid() and f"running (pid {d.pid()}), plus" in d.status()
          and os.path.exists(J(d.user, "dropcache_apps.txt")) and "no menu (ERROR)" in log and "  a note" in log,
          f"rc={r.returncode} status={d.status().splitlines()[1:2]} log={log[-200:]!r}")
    d.close()

    # C10j only the .sh files were copied: no menu, the script starts anyway, and the log says why
    d = Device(shell)
    r = d.ctl("start", "plus")
    log = d.f("dropcache_log.txt")
    check("C10j no dropcache_picker.dex in the folder: started without the menu, the log says it is missing" + sfx,
          r.returncode == 0 and d.pid() and "no menu: dropcache_picker.dex is missing in " in log,
          f"rc={r.returncode} log={log[-160:]!r}")
    d.close()

    # C10i a window that never answers is stopped after PICKER_WAIT seconds, then it starts anyway
    d = Device(shell, overrides={"PICKER_WAIT": "2"})
    t = time.time()
    r = start(d, "HANG")
    took = time.time() - t
    check("C10i window that hangs: stopped after PICKER_WAIT, started anyway" + sfx,
          r.returncode == 0 and took < 20 and d.pid() and "no menu (no answer)" in d.f("dropcache_log.txt"),
          f"rc={r.returncode} took={took:.1f}s status={d.status().splitlines()[1:2]}")
    d.close()

    # C11 a start by path (another app, adb) uses that folder: it never switches to another
    # copy on the storage, not even a newer one
    def copy_with(d, where, version):
        folder = J(d.wd, "media0", where)
        os.makedirs(folder)
        if not os.path.exists(J(d.wd, "sdcard")):
            os.symlink(J(d.wd, "media0"), J(d.wd, "sdcard"))   # /sdcard is the same storage
        open(J(folder, "dropcache_body.sh"), "w").write(f"VERSION={version}\n")
        open(J(folder, "dropcache_ctl.sh"), "w").write('echo "$0 $*" > "$SIMDIR/newer_called"\n')
        return folder
    d = Device(shell)
    copy_with(d, "Download/old/AYNRAMSCRIPT", "8.1")
    copy_with(d, "Documents/deep/er/AYNRAMSCRIPT", "99.0")
    r = start(d, "APPS a.b")
    check("C11 start by path: this folder's copy starts, a newer copy elsewhere is not run" + sfx,
          r.returncode == 0 and not os.path.exists(J(d.wd, "newer_called")) and d.pid()
          and f"start v{VERSION} " in last_start(d.f("dropcache_log.txt")) and "running (pid" in d.status(),
          f"status={d.status().splitlines()[1:2]} called={os.path.exists(J(d.wd, 'newer_called'))}")
    d.close()
    shutil.rmtree(tmpbin, ignore_errors=True)
    control_nowindow(shell, sfx)
    control_notify(shell, sfx)
    control_edges(shell, sfx)


def control_nowindow(shell, sfx):
    # C12 WINDOW=off in dropcache.conf: no window, the apps set there are watched, the conf
    # stays as it is, and the status line lists them as after the window
    tmpbin = tempfile.mkdtemp(prefix="ddnw_")
    with open(J(tmpbin, "app_process"), "w") as f:
        f.write('#!/bin/sh\necho "$*" > "$SIMDIR/picker_arg"\nprintf "APPS x.y\\n"\n')
    os.chmod(J(tmpbin, "app_process"), 0o755)
    def run(d, *args):
        open(J(d.user, "dropcache_picker.dex"), "w").write("dex\n035\n")
        env = dict(d.env, PATH=tmpbin + os.pathsep + d.env["PATH"])
        return subprocess.run([d.sh, J(d.user, "dropcache_ctl.sh"), "start", *args], env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
    conf = "APPS=a.b,c.d\nAUTOSTART=off\nWINDOW=off\n"
    d = Device(shell, conf=conf)
    r = run(d, "plus")
    check("C12 WINDOW=off: no window, the apps from dropcache.conf, conf unchanged, status lists them" + sfx,
          r.returncode == 0 and not os.path.exists(J(d.wd, "picker_arg")) and d.pid()
          and read(J(d.user, "dropcache.conf")) == conf
          and f"running (pid {d.pid()}), plus. Watching a.b c.d, autostart off" in d.status()
          and "ignored" not in d.f("dropcache_log.txt")
          and not r.stderr.strip(),
          f"rc={r.returncode} picker={os.path.exists(J(d.wd, 'picker_arg'))} status={d.status().splitlines()[1:2]} err={r.stderr.strip()[:60]}")
    d.close()
    # C12b "start plus nowindow" (for another app that starts the script): the same, and
    # "start nowindow" alone starts basic
    d = Device(shell, conf="APPS=a.b\n")
    r = run(d, "plus", "nowindow")
    ok1 = (r.returncode == 0 and not os.path.exists(J(d.wd, "picker_arg"))
           and f"running (pid {d.pid()}), plus. Watching a.b, autostart off" in d.status())
    r = run(d, "nowindow")
    ok2 = (r.returncode == 0 and not os.path.exists(J(d.wd, "picker_arg"))
           and f"running (pid {d.pid()}), basic. Watching a.b, autostart off" in d.status())
    check("C12b start plus nowindow / start nowindow: no window, plus or basic" + sfx,
          ok1 and ok2 and not r.stderr.strip(), f"ok1={ok1} ok2={ok2} status={d.status().splitlines()[1:2]}")
    d.close()
    # C12c WINDOW=on (or no line): the window still opens
    d = Device(shell, conf="APPS=a.b\nWINDOW=on\n")
    r = run(d, "plus")
    check("C12c WINDOW=on: the window opens as before" + sfx,
          r.returncode == 0 and os.path.exists(J(d.wd, "picker_arg")) and "Watching x.y" in d.status(),
          f"picker={os.path.exists(J(d.wd, 'picker_arg'))} status={d.status().splitlines()[1:2]}")
    d.close()
    shutil.rmtree(tmpbin, ignore_errors=True)



def control_notify(shell, sfx):
    """The dot and Stop in the window, and the notification: posted when the script starts,
    a tap (reason 1 in Android's event log) opens the window, a swipe (reason 2) stops it."""
    tmpbin = tempfile.mkdtemp(prefix="ddnt_")
    with open(J(tmpbin, "app_process"), "w") as f:     # the window: answers what picker_answer says
        f.write('#!/bin/sh\necho "$*" >> "$SIMDIR/picker_args"\n'
                'cat "$SIMDIR/picker_answer"\n')
    os.chmod(J(tmpbin, "app_process"), 0o755)
    def env_of(d):
        return dict(d.env, PATH=tmpbin + os.pathsep + d.env["PATH"], SIMNOTE="1")
    def start(d, answer, *args):
        open(J(d.user, "dropcache_picker.dex"), "w").write("dex\n035\n")
        open(J(d.wd, "picker_answer"), "w").write(answer + "\n")
        return subprocess.run([d.sh, J(d.user, "dropcache_ctl.sh"), "start", "plus", *args], env=env_of(d),
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
    def wait_for(test, seconds=8):
        end = time.time() + seconds
        while time.time() < end:
            if test():
                return True
            time.sleep(0.2)
        return test()
    def event(d, reason):
        with open(J(d.wd, "note_events"), "a") as f:
            f.write(f"12-10 05:19:48.303  2202  2202 I notification_canceled: [0|android|7008|null|1000,{reason},4289,4289,3447,3,4,NULL]\n")
    calls = lambda d: d.f("note_calls").split("\n")
    args = lambda d: [l.strip() for l in d.f("picker_args").strip().splitlines()]

    # C13 the window gets how the script runs (the dot), and Stop in it stops the script
    d = Device(shell)
    r = start(d, "APPS a.b")
    pid1 = d.pid()
    r2 = start(d, "STOP")
    a = args(d)
    check("C13 window: nothing running = no state, running = plus; Stop stops it" + sfx,
          r.returncode == 0 and pid1 and a[0].endswith("Picker com.droiddeck.launcher off  plus " + ver(d))
          and a[1].endswith("Picker a.b off plus plus " + ver(d)) and r2.returncode == 0 and not d.pid()
          and "stopped. Tap the notification to start again." in d.status(),
          f"args={a} pid={d.pid()} status={d.status().splitlines()[1:2]}")
    d.close()

    # C14 the notification is posted at the start; a swipe stops the script at once (the
    # 30 s sleep is cut short) and the status file says why
    d = Device(shell)
    start(d, "APPS a.b")
    posted = wait_for(lambda: "post plus" in calls(d))
    time.sleep(1)                                 # the watcher is reading the log by now
    t0 = time.time()
    event(d, 2)
    gone = wait_for(lambda: not d.pid(), 10)
    took = time.time() - t0
    check("C14 notification: posted at the start; a swipe stops the script within seconds, status says so" + sfx,
          posted and gone and took < 6 and "closed (notification swiped away)" in d.f("dropcache_log.txt")
          and "closed (notification swiped away)" in d.status(),
          f"posted={posted} gone={gone} took={took:.1f}s calls={calls(d)} status={d.status().splitlines()[1:2]}")
    d.close()

    # C14b a tap opens the window (with the running state); Cancel leaves the script running
    # and puts the notification back; another app's notification in the log changes nothing
    d = Device(shell)
    start(d, "APPS a.b")
    pid1 = d.pid()
    wait_for(lambda: "post plus" in calls(d))
    open(J(d.wd, "picker_answer"), "w").write("CANCEL\n")
    with open(J(d.wd, "note_events"), "a") as f:
        f.write("12-10 05:19:48.303  2202  2202 I notification_canceled: [0|com.other|7008|null|10100,2,1,1,1,3,4,NULL]\n")
    event(d, 1)
    back = wait_for(lambda: calls(d).count("post plus") >= 2, 10)
    check("C14b tap: the window opens with the state, Cancel keeps the script and the notification comes back" + sfx,
          back and d.pid() == pid1 and len(args(d)) == 2 and args(d)[1].endswith("Picker a.b off plus plus " + ver(d)),
          f"back={back} pid={pid1}->{d.pid()} args={args(d)} calls={calls(d)}")
    # C14c a tap, then Stop in the window: stopped, the notification is removed
    open(J(d.wd, "picker_answer"), "w").write("STOP\n")
    event(d, 1)
    stopped = wait_for(lambda: not d.pid(), 10)
    check("C14c tap, then Stop: the script stops and its notification goes" + sfx,
          stopped and calls(d)[-2:] == ["cancel", ""],
          f"stopped={stopped} calls={calls(d)}")
    d.close()

    # C16 Stop in the window leaves a standby: the notification says off, the script is gone
    def standby(d):
        p = d.f("dropcache.standby").strip()
        return bool(p) and os.path.exists(f"/proc/{p}") and "standby" in read(f"/proc/{p}/cmdline")
    d = Device(shell)
    start(d, "APPS a.b")
    wait_for(lambda: "post plus" in calls(d))
    time.sleep(1)
    open(J(d.wd, "picker_answer"), "w").write("STOP\n")
    event(d, 1)
    ok = wait_for(lambda: not d.pid() and standby(d) and "post stopped" in calls(d), 12)
    check("C16 tap, then Stop: the script stops, a standby shows the off notification" + sfx,
          ok and "stopped. Tap the notification to start again." in d.status(),
          f"pid={d.pid()} standby={standby(d)} calls={calls(d)} status={d.status().splitlines()[1:2]}")
    # C16b a tap on the off notification, Cancel: still off, the notification comes back
    time.sleep(1)
    open(J(d.wd, "picker_answer"), "w").write("CANCEL\n")
    event(d, 1)
    ok = wait_for(lambda: calls(d).count("post stopped") >= 2, 10)
    check("C16b off notification, tap, Cancel: still off, the standby stays, the notification comes back" + sfx,
          ok and standby(d) and not d.pid() and args(d)[-1].endswith("Picker a.b off  plus " + ver(d)),
          f"calls={calls(d)} standby={standby(d)} args={args(d)[-1:]}")
    # C16c a tap on the off notification, Start: running again, the standby is gone
    time.sleep(1)
    open(J(d.wd, "picker_answer"), "w").write("APPS a.b\n")
    event(d, 1)
    ok = wait_for(lambda: d.pid() and not standby(d) and calls(d)[-2:] == ["post plus", ""], 15)
    check("C16c off notification, tap, Start: running again, the standby has gone" + sfx,
          ok, f"pid={d.pid()} standby={standby(d)} calls={calls(d)}")
    # C16d Stop again, then a swipe on the off notification: nothing is left
    time.sleep(1)
    open(J(d.wd, "picker_answer"), "w").write("STOP\n")
    event(d, 1)
    wait_for(lambda: standby(d), 12)
    time.sleep(1)
    event(d, 2)
    ok = wait_for(lambda: not standby(d) and not os.path.exists(J(d.wd, "dropcache.standby")), 10)
    check("C16d off notification swiped away: the standby ends, nothing runs" + sfx,
          ok and not d.pid() and calls(d)[-2:] == ["cancel", ""], f"standby={standby(d)} calls={calls(d)}")
    # C16e the stop file while only the standby is there: it ends, status says stopped
    open(J(d.wd, "picker_answer"), "w").write("APPS a.b\n")
    start(d, "APPS a.b")
    open(J(d.wd, "picker_answer"), "w").write("STOP\n")
    start(d, "STOP")
    wait_for(lambda: standby(d), 8)
    r = d.ctl("stop")
    check("C16e dropcache_stop.sh with only the standby left: it ends too" + sfx,
          r.returncode == 0 and not standby(d) and d.status().splitlines()[1].endswith("stopped"),
          f"standby={standby(d)} status={d.status().splitlines()[1:2]}")
    d.close()

    # C15 the Basic / Plus switch: MODE basic from plus's start file starts basic, and the
    # window after that gets basic both as the state and for the switch
    d = Device(shell)
    r = start(d, "MODE basic\nAUTOSTART off\nAPPS a.b")
    st1 = d.status().splitlines()[1]
    r2 = start(d, "CANCEL")
    check("C15 Basic / Plus switch: MODE basic starts basic; next time the switch and the dot say basic" + sfx,
          r.returncode == 0 and f"running (pid {d.pid()}), basic. Watching a.b" in st1
          and d.f("dropcache.mode").strip() == "basic" and args(d)[-1].endswith("Picker a.b off basic basic " + ver(d)),
          f"status={st1} mode={d.f('dropcache.mode').strip()} args={args(d)}")
    d.close()

    # C14d NOTIFY=off: no notification, nothing watches the event log
    d = Device(shell, conf="APPS=a.b\nNOTIFY=off\n")
    start(d, "APPS a.b")
    time.sleep(2)
    check("C14d NOTIFY=off: no notification, no watcher" + sfx,
          d.pid() and d.f("note_calls") == "" and not os.path.exists(J(d.wd, "note_events"))
          and "ignored" not in d.f("dropcache_log.txt"),
          f"calls={calls(d)} events={os.path.exists(J(d.wd, 'note_events'))}")
    d.close()

    # C14e notifications switched off by the user: at most 5 tries, the script keeps running
    d = Device(shell, overrides={"IDLE_POLL": "1"})
    open(J(d.wd, "note_blocked"), "w").write("")
    start(d, "APPS a.b")
    time.sleep(9)
    check("C14e notification never shows: 5 tries, then it stops trying; the script runs on" + sfx,
          d.pid() and calls(d).count("post plus") == 5, f"calls={calls(d)}")
    d.close()
    shutil.rmtree(tmpbin, ignore_errors=True)


def control_edges(shell, sfx):
    """Corner cases of dropcache_ctl.sh: a boot file that cannot be rewritten, settings files
    with odd lines, a first start by autostart, what uninstall removes, and a tap on the
    notification when there is no menu to open."""
    tmpbin = tempfile.mkdtemp(prefix="dded_")
    with open(J(tmpbin, "app_process"), "w") as f:     # the window: answers what picker_answer says
        f.write('#!/bin/sh\necho "$*" >> "$SIMDIR/picker_args"\ncat "$SIMDIR/picker_answer"\n')
    os.chmod(J(tmpbin, "app_process"), 0o755)
    def start(d, answer, *args):
        open(J(d.user, "dropcache_picker.dex"), "w").write("dex\n035\n")
        open(J(d.wd, "picker_answer"), "w").write(answer + "\n")
        env = dict(d.env, PATH=tmpbin + os.pathsep + d.env["PATH"], SIMNOTE="1")
        return subprocess.run([d.sh, J(d.user, "dropcache_ctl.sh"), "start", "plus", *args], env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
    def wait_for(test, seconds=8):
        end = time.time() + seconds
        while time.time() < end:
            if test():
                return True
            time.sleep(0.2)
        return test()
    def tap(d):
        with open(J(d.wd, "note_events"), "a") as f:
            f.write("12-10 05:19:48.303  2202  2202 I notification_canceled: [0|android|7008|null|1000,1,4289,4289,3447,3,4,NULL]\n")
    calls = lambda d: d.f("note_calls").split("\n")
    line = lambda d: d.status().splitlines()[1:2]

    # C17 autostart off when the working copy of the boot file cannot be made: the boot file,
    # which other tools share, stays as it is, and the status says that nothing changed.
    # Something in the way of the working copy is cleared away first.
    two = "sh /data/other_tool.sh &\nsh /data/local/tmp/dropcache_body.sh plus > /dev/null 2>&1 &\n"
    d = Device(shell, boot=two)
    os.makedirs(J(d.wd, "dropcache_boot.tmp"))
    r = d.ctl("autostart", "off")
    in_the_way = (r.returncode, read(d.boot))
    d.close()
    d = Device(shell)
    other = tempfile.mkdtemp(prefix="ddboot_")
    d.boot = J(other, "boot_start.sh")
    d.env["SIMBOOT"] = d.boot
    open(d.boot, "w").write(two)
    os.chmod(d.wd, 0o555)
    r = d.ctl("autostart", "off")
    os.chmod(d.wd, 0o755)
    check("C17 autostart off, working copy cannot be written: the shared boot file is left alone, exit 1" + sfx,
          in_the_way == (0, "sh /data/other_tool.sh &\n") and r.returncode == 1 and read(d.boot) == two
          and "nothing changed" in d.status(),
          f"in the way={in_the_way!r} | rc={r.returncode} boot={read(d.boot)!r} status={line(d)}")
    d.close()
    shutil.rmtree(other, ignore_errors=True)

    # C18 the status file, the report and the script itself read the same apps out of
    # dropcache.conf: the last line that is valid, with or without spaces in front
    d = Device(shell, conf="APPS=com.one\nAPPS=bad name!\n")
    d.ctl("start", "nowindow")
    st1, log1 = d.status(), d.f("dropcache_log.txt")
    d.ctl("report")
    rep = read(J(d.user, "dropcache_report.txt"))
    d.close()
    d = Device(shell, conf=" APPS = x.y , z.w\nWINDOW=off\n")
    d.ctl("start")
    check("C18 status, report and script agree on the apps in dropcache.conf" + sfx,
          "Watching com.one," in st1 and "apps com.one\n" in log1 and "-- com.one\n" in rep and "com.onebad" not in rep
          and "Watching x.y z.w," in d.status() and "apps x.y z.w\n" in d.f("dropcache_log.txt"),
          f"status={st1.splitlines()[1:2]} / {line(d)} report apps={re.findall(r'^-- (.*)$', rep, re.M)}")
    d.close()

    # C19 autostart switched on before the script was ever started: the boot line starts it
    # with plus, and the menu and the status say plus too
    d = Device(shell)
    d.ctl("autostart", "on")
    subprocess.run([d.sh, d.boot], env=d.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    wait_for(lambda: d.pid())
    start(d, "CANCEL")
    check("C19 first start by autostart: runs with plus, and the menu and the status say plus" + sfx,
          "plus=1" in last_start(d.f("dropcache_log.txt"))
          and d.f("picker_args").strip().endswith("Picker com.droiddeck.launcher on plus plus " + ver(d))
          and f"Still running (pid {d.pid()}), plus." in d.status(),
          f"log={last_start(d.f('dropcache_log.txt'))[15:45]} menu={d.f('picker_args').strip()[-30:]!r} status={line(d)}")
    d.close()

    # C20 uninstall also removes what a start that was cut short can leave behind
    d = Device(shell)
    d.ctl("start", "nowindow")
    for name in ("dropcache.newer", "dropcache_picker.dex.new", "dropcache_boot.tmp"):
        open(J(d.wd, name), "w").write("x\n")
    r = d.ctl("uninstall")
    left = sorted(f for f in os.listdir(d.wd) if f.startswith("dropcache"))
    check("C20 uninstall: files of an interrupted start are removed too" + sfx,
          r.returncode == 0 and left == [] and "uninstalled" in d.status(), f"left={left} status={line(d)}")
    d.close()

    # C21 a tap on the notification when the folder the script was started from is gone: there
    # is no menu to open, so the script puts its notification back itself
    d = Device(shell)
    start(d, "APPS a.b")
    pid1 = d.pid()
    wait_for(lambda: "post plus" in calls(d))
    time.sleep(1)
    os.rename(d.user, d.user + "_moved")
    tap(d)
    back = wait_for(lambda: calls(d).count("post plus") >= 2, 10)
    os.rename(d.user + "_moved", d.user)
    check("C21 tap with the folder gone: the script keeps running and its notification comes back" + sfx,
          back and d.pid() == pid1, f"back={back} pid={pid1}->{d.pid()} calls={calls(d)}")
    d.close()

    # C22 a tap, then Start in the menu, but a file of the folder is gone: the tap runs the
    # installed copy, which does not take a changed folder it cannot check; the installed
    # version starts again, the log says why, and the notification comes back
    d = Device(shell)
    start(d, "APPS a.b")
    pid1 = d.pid()
    body = d.f("dropcache_body.sh")
    wait_for(lambda: "post plus" in calls(d))
    time.sleep(1)
    os.remove(J(d.user, "dropcache_tuning.sh"))
    tap(d)
    ok = wait_for(lambda: d.pid() and d.pid() != pid1 and calls(d).count("post plus") >= 2, 15)
    log = d.f("dropcache_log.txt")
    check("C22 tap, Start with a file of the folder gone: the installed version starts again, the log says why" + sfx,
          ok and d.f("dropcache_body.sh") == body and f"not using the copy in {d.user}: it has no package" in log
          and "The installed version runs on." in log,
          f"ok={ok} pid={pid1}->{d.pid()} status={line(d)} log={log[-300:]!r}")
    d.close()

    # C23 the menu was up and then failed (it answers CANCEL and says why): nothing is started,
    # and what it said goes into the log
    d = Device(shell)
    start(d, "# +5 ms crash: java.lang.NullPointerException\n#   at some.Place\nCANCEL")
    check("C23 menu closed by an error of its own: nothing started, its notes are in the log" + sfx,
          not d.pid() and "menu closed, nothing changed" in d.status()
          and "crash: java.lang.NullPointerException" in d.f("dropcache_log.txt"),
          f"pid={d.pid()} status={line(d)} log={d.f('dropcache_log.txt')[-120:]!r}")
    d.close()
    shutil.rmtree(tmpbin, ignore_errors=True)


def to_sdcard(d, where="Download/AYNRAMSCRIPT"):
    """Moves a Device's user folder onto the simulated internal storage: media0 is its own
    layer, sdcard the same storage as apps see it."""
    media = J(d.wd, "media0")
    os.makedirs(J(media, os.path.dirname(where)), exist_ok=True)
    if not os.path.exists(J(d.wd, "sdcard")):
        os.symlink(media, J(d.wd, "sdcard"))
    shutil.move(d.user, J(media, where))
    d.user = J(d.wd, "sdcard", where)
    d.low = J(media, where)
    return d


def release_copy(d, where, change=None):
    """A copy of the release a Device's fake GitHub has, unpacked somewhere on the storage."""
    folder = J(d.wd, "media0", where)
    os.makedirs(os.path.dirname(folder), exist_ok=True)
    if not os.path.exists(J(d.wd, "sdcard")):
        os.symlink(J(d.wd, "media0"), J(d.wd, "sdcard"))
    shutil.copytree(d.rel, folder)
    if change:
        with open(J(folder, change), "a") as f:
            f.write("# changed by some app\n")
    return J(d.wd, "sdcard", where)


def install_tests(shell):
    """The installed copy, other copies on the storage, and the lock of the folder (9.4)."""
    sfx = f" ({PKG}, {shell})"
    curls = lambda d: d.f("curl_calls").splitlines()

    # I1 a start by path installs this file too, with the sha256 of what runs as root
    d = Device(shell, conf="APPS=a.b\n")
    d.ctl("start", "plus", "nowindow")
    inst = d.f("dropcache.installed")
    names = sorted(l.split("  ")[1] for l in inst.splitlines())
    sums_ok = all(hashlib.sha256(open(J(d.user, n), "rb").read()).hexdigest() == l.split("  ")[0]
                  for l, n in zip(inst.splitlines(), [l.split("  ")[1] for l in inst.splitlines()]))
    check("I1 start by path: dropcache_ctl.sh installed too, the sha256 of the script's files noted, the folder noted" + sfx,
          d.f("dropcache_ctl.sh") == read(J(d.user, "dropcache_ctl.sh")) and sums_ok
          and names == ["dropcache_body.sh", "dropcache_ctl.sh", "dropcache_tuning.sh"]
          and d.f("dropcache.folder").strip() == d.user and not os.path.exists(J(d.wd, "dropcache_stage")),
          f"installed={inst!r} folder={d.f('dropcache.folder').strip()}")

    # I2 the installed copy, nothing changed: its own files start again, without the network
    pid1 = d.pid()
    r = d.ictl("start", "plus", "nowindow")
    check("I2 installed copy, folder unchanged: starts again from its own files, status into the folder" + sfx,
          r.returncode == 0 and d.pid() and d.pid() != pid1 and f"running (pid {d.pid()}), plus. Watching a.b" in d.status()
          and not r.stderr.strip(), f"rc={r.returncode} status={d.status().splitlines()[1:2]} err={r.stderr.strip()[:80]}")

    # I3 its folder changed (an app wrote into the script): not used, the installed one runs on
    body = d.f("dropcache_body.sh")
    with open(J(d.user, "dropcache_body.sh"), "a") as f:
        f.write("echo pwned\n")
    r = d.ictl("start", "plus", "nowindow")
    log = d.f("dropcache_log.txt")
    check("I3 installed copy, a file in its folder changed: not taken (no network to check), the installed version runs" + sfx,
          r.returncode == 0 and d.pid() and d.f("dropcache_body.sh") == body
          and f"not using the copy in {d.user} yet: GitHub could not be reached" in log and "The installed version runs on." in log,
          f"log={log[-250:]!r}")
    d.close()

    # I4 a newer copy elsewhere that is the release: checked on GitHub, its files installed
    #    from the release zip, and that version runs
    d = update_device(shell, conf="APPS=a.b\n")
    d.ctl("start", "plus", "nowindow")
    newer = release_copy(d, "Documents/new/AYNRAMSCRIPT")
    r = d.ictl("start", "plus", "nowindow")
    log = d.f("dropcache_log.txt")
    check("I4 a newer copy that is the release: checked against the zip on GitHub, taken, the new version runs" + sfx,
          r.returncode == 0 and d.pid() and f"start v{NEW} " in last_start(log) and f"VERSION={NEW}" in d.f("dropcache_body.sh")
          and d.f("dropcache.folder").strip() == newer and f"took the copy in {newer} (version {NEW}): the release, checked on GitHub" in log
          and curls(d) == [f"https://github.com/asa07-salihg/AynRamScript/releases/download/{NEW}/AynRamScript-{PKG}.zip"]
          and f"running (pid {d.pid()}), plus" in read(J(newer, "dropcache_status.txt")),
          f"rc={r.returncode} log={log[-300:]!r} curls={curls(d)} err={r.stderr.strip()[:80]}")
    d.close()

    # I5 a newer copy that is not quite the release (one start file changed): not taken, noted,
    #    not downloaded again the next time
    d = update_device(shell, conf="APPS=a.b\n")
    d.ctl("start", "plus", "nowindow")
    bad = release_copy(d, "Download/x/AYNRAMSCRIPT", change="dropcache_run_plus.sh")
    d.ictl("start", "plus", "nowindow")
    n1 = len(curls(d))
    r = d.ictl("start", "plus", "nowindow")
    log = d.f("dropcache_log.txt")
    check("I5 a newer copy with a changed start file: not taken, the reason logged, not downloaded twice" + sfx,
          r.returncode == 0 and d.pid() and f"start v{VERSION} " in last_start(log)
          and f"not using the copy in {bad}: its dropcache_run_plus.sh is not the one of release {NEW}" in log
          and f"not using the copy in {bad}: it is not the release (found before)" in log
          and n1 == 1 and len(curls(d)) == 1 and d.f("dropcache.folder").strip() == d.user,
          f"curls={curls(d)} log={log[-300:]!r}")
    d.close()

    # I6 a newer copy that claims a version GitHub never released: not taken
    d = update_device(shell, conf="APPS=a.b\n")
    d.ctl("start", "plus", "nowindow")
    fake = J(d.wd, "media0", "Download", "fake", "AYNRAMSCRIPT")
    os.makedirs(fake)
    os.symlink(J(d.wd, "media0"), J(d.wd, "sdcard"))
    shutil.copy(J(d.user, "dropcache_ctl.sh"), fake)
    shutil.copy(J(d.user, "dropcache_tuning.sh"), fake)
    open(J(fake, "dropcache_body.sh"), "w").write("VERSION=100.0\necho pwned > \"$SIMDIR/pwned\"\n")
    r = d.ictl("start", "plus", "nowindow")
    log = d.f("dropcache_log.txt")
    check("I6 a copy with a version that was never released: not taken, nothing of it runs" + sfx,
          r.returncode == 0 and d.pid() and not os.path.exists(J(d.wd, "pwned"))
          and "100.0 is not a release on GitHub" in log and f"start v{VERSION} " in last_start(log),
          f"log={log[-250:]!r}")
    d.close()

    # I7 the folder it came from is gone (deleted for an update by hand), one copy left, no
    #    network: that copy is taken, as the only one
    d = update_device(shell, conf="APPS=a.b\n")
    d.ctl("start", "plus", "nowindow")
    only = release_copy(d, "Download/AYNRAMSCRIPT")
    shutil.rmtree(d.user)
    open(J(d.wd, "offline"), "w").close()
    r = d.ictl("start", "plus", "nowindow")
    log = d.f("dropcache_log.txt")
    check("I7 its folder gone, one copy left, offline: that copy is taken as the only one" + sfx,
          r.returncode == 0 and d.pid() and f"start v{NEW} " in last_start(log) and d.f("dropcache.folder").strip() == only
          and f"took the copy in {only} (version {NEW}): the only copy on the storage, not checked" in log,
          f"log={log[-300:]!r}")
    d.close()

    # I8 the folder gone, two copies, offline: neither is taken, the installed version runs on
    d = update_device(shell, conf="APPS=a.b\n")
    d.ctl("start", "plus", "nowindow")
    one = release_copy(d, "Download/AYNRAMSCRIPT")
    two = release_copy(d, "Download/other/AYNRAMSCRIPT")
    shutil.rmtree(d.user)
    open(J(d.wd, "offline"), "w").close()
    r = d.ictl("start", "plus", "nowindow")
    log = d.f("dropcache_log.txt")
    check("I8 its folder gone, two copies, offline: neither taken, the installed version runs on" + sfx,
          r.returncode == 0 and d.pid() and f"start v{VERSION} " in last_start(log)
          and "not using the copy in" in log and "yet: GitHub could not be reached" in log,
          f"log={log[-300:]!r}")
    d.close()

    # I9 with the window: the search for a newer copy runs alongside it. When it is too late to
    #    close the window, the answer given there stands (here Check for updates, which runs),
    #    and why the copy was not taken is in the log
    d = update_device(shell, conf="APPS=a.b\n")
    open(J(d.wd, "server_latest"), "w").write(d.own + "\n")
    d.ctl("start", "plus", "nowindow")
    bad = release_copy(d, "Download/x/AYNRAMSCRIPT", change="dropcache_run_plus.sh")
    tmpbin = tempfile.mkdtemp(prefix="ddi9_")
    with open(J(tmpbin, "app_process"), "w") as f:      # the window: waits for the search, then answers
        f.write('#!/bin/sh\nprintf "%s\\n" "$*" >> "$SIMDIR/picker_args"\nsleep 3\n'
                'head -n 1 "$SIMDIR/picker_answers"; sed -i 1d "$SIMDIR/picker_answers"\n')
    os.chmod(J(tmpbin, "app_process"), 0o755)
    open(J(d.wd, "picker_answers"), "w").write("UPDATE\nCANCEL\n")
    env = dict(d.env, PATH=tmpbin + os.pathsep + d.env["PATH"])
    r = subprocess.run([d.sh, J(d.wd, "dropcache_ctl.sh"), "start", "plus"], env=env,
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    log = d.f("dropcache_log.txt")
    args = d.f("picker_args").strip().splitlines()
    check("I9 window and a newer copy found while it is open: the answer stands, the reason is logged" + sfx,
          r.returncode == 0 and f"not using the copy in {bad}" in log and any(c.endswith("/releases/latest") for c in curls(d))
          and len(args) == 2 and "up to date" in args[1],
          f"rc={r.returncode} args={[a[-60:] for a in args]} curls={curls(d)} log={log[-200:]!r}")
    shutil.rmtree(tmpbin, ignore_errors=True)
    d.close()

    # I10 GitHub answers with an error once (503): the copy is not held against, and is taken at
    #     the next start
    d = update_device(shell, conf="APPS=a.b\n")
    d.ctl("start", "plus", "nowindow")
    newer = release_copy(d, "Documents/new/AYNRAMSCRIPT")
    open(J(d.wd, "server_error"), "w").write("503")
    d.ictl("start", "plus", "nowindow")
    first = d.f("dropcache_log.txt")
    os.remove(J(d.wd, "server_error"))
    d.ictl("start", "plus", "nowindow")
    log = d.f("dropcache_log.txt")
    check("I10 GitHub answers 503 once: not taken then, taken at the next start" + sfx,
          f"not using the copy in {newer} yet: GitHub answered with error 503" in first and f"start v{NEW} " not in first
          and f"took the copy in {newer}" in log and f"start v{NEW} " in last_start(log), f"log={log[-300:]!r}")
    d.close()

    # I11 the release with one more file in it: refused, and taken once that file is gone
    d = update_device(shell, conf="APPS=a.b\n")
    d.ctl("start", "plus", "nowindow")
    newer = release_copy(d, "Documents/new/AYNRAMSCRIPT")
    extra = J(d.wd, "media0/Documents/new/AYNRAMSCRIPT/notes.txt")
    open(extra, "w").write("mine\n")
    d.ictl("start", "plus", "nowindow")
    first = d.f("dropcache_log.txt")
    os.remove(extra)
    d.ictl("start", "plus", "nowindow")
    log = d.f("dropcache_log.txt")
    check("I11 a file too many in a newer copy: refused, looked at again and taken once it is gone" + sfx,
          f"not using the copy in {newer}: notes.txt is not part of release {NEW}" in first and "found before" not in log
          and f"start v{NEW} " in last_start(log), f"log={log[-300:]!r}")
    d.close()

    # I12 a version GitHub does not have: remembered for the day only
    d = update_device(shell, conf="APPS=a.b\n")
    d.ctl("start", "plus", "nowindow")
    newer = release_copy(d, "Documents/new/AYNRAMSCRIPT")
    server = J(d.wd, "server", NEW)
    os.rename(server, server + "_later")
    d.ictl("start", "plus", "nowindow")
    d.ictl("start", "plus", "nowindow")
    n = len(curls(d))
    os.rename(server + "_later", server)
    rej = J(d.wd, "dropcache.rejected")
    text = read(rej)
    open(rej, "w").write(re.sub(r"(?m)^\d{4}-\d\d-\d\d ", "2020-01-01 ", text))      # as if that was long ago
    d.ictl("start", "plus", "nowindow")
    log = d.f("dropcache_log.txt")
    check("I12 a version that is no release yet: asked once a day, taken once it is one" + sfx,
          n == 1 and f"{NEW} is not a release on GitHub" in log and "found before" in log and re.match(r"\d{4}-\d\d-\d\d ", text)
          and f"start v{NEW} " in last_start(log), f"asked={n} rejected={text!r} log={log[-200:]!r}")
    d.close()

    # I13 the installed version does not know one of the files in its folder (9.4 took a newer
    #     copy and installed only the files it knew): its folder is checked and installed again
    d = update_device(shell, conf="APPS=a.b\n")
    d.ctl("start", "plus", "nowindow")
    newer = release_copy(d, "Documents/new/AYNRAMSCRIPT")
    d.ictl("start", "plus", "nowindow")
    os.remove(J(d.wd, "dropcache_picker.dex"))
    inst = J(d.wd, "dropcache.installed")
    open(inst, "w").write("".join(l + "\n" for l in read(inst).splitlines() if "dropcache_picker.dex" not in l))
    d.ictl("start", "plus", "nowindow")
    check("I13 a file of the script that is in the folder but not installed: checked and installed" + sfx,
          os.path.exists(J(d.wd, "dropcache_picker.dex")) and "dropcache_picker.dex" in read(inst) and d.pid(),
          f"installed={read(inst)!r}")
    d.close()

    # H1 started from inside the folder ("sh dropcache_ctl.sh start"): its full path is kept
    d = to_sdcard(Device(shell, conf="APPS=a.b\n"))
    subprocess.run([d.sh, "dropcache_ctl.sh", "start", "plus", "nowindow", "lock"], env=d.env, cwd=d.low,
                   stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
    check("H1 started from inside the folder: the folder is kept by its full path, and locked" + sfx,
          d.f("dropcache.folder").strip() == d.user and d.f("dropcache.locked").splitlines()[0].endswith(" " + d.user) and d.pid(),
          f"folder={d.f('dropcache.folder')!r} log={d.f('dropcache_log.txt')[-150:]!r}")

    # H2 the same folder by its other name (/storage/emulated/0/...): known as the locked one
    os.symlink(J(d.wd, "media0"), J(d.wd, "emulated0"))
    os.remove(J(d.low, "dropcache_status.txt"))
    subprocess.run([d.sh, J(d.wd, "emulated0", "Download/AYNRAMSCRIPT", "dropcache_ctl.sh"), "report"], env=d.env,
                   stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
    rep = read(J(d.low, "dropcache_report.txt"))
    check("H2 the folder by its /storage/emulated/0 name: known as the locked folder" + sfx,
          f"from: {d.user}, locked: {d.user}" in rep, f"{[l for l in rep.splitlines() if l.startswith('from:')]}")
    d.close()

    # L7 a folder whose files are not the installed ones is not locked with them in it
    d = to_sdcard(Device(shell, conf="APPS=a.b\n"))
    d.ctl("start", "plus", "nowindow")
    with open(J(d.low, "dropcache_body.sh"), "a") as f:
        f.write("echo pwned\n")
    d.ictl("start", "plus", "nowindow", "lock")
    log = d.f("dropcache_log.txt")
    check("L7 changed files in the folder: the installed version runs, the folder is not locked, the log says why" + sfx,
          d.pid() and not os.path.exists(J(d.wd, "dropcache.locked")) and "folder not locked: its files are not the installed ones" in log
          and "The installed version runs on." in log, f"log={log[-250:]!r}")
    d.close()

    # L1 the lock: a start from the start files (lock) on the internal storage. The files get
    #    444, the folder 555, dropcache.conf is made and stays the user's; how it was is noted
    d = to_sdcard(Device(shell))
    open(J(d.low, "dropcache.conf.example"), "w").write("#APPS=x\n")
    before = {n: oct(os.stat(J(d.low, n)).st_mode & 0o777) for n in os.listdir(d.low)}
    r = d.ctl("start", "plus", "nowindow", "lock")
    calls = d.f("lock_calls").splitlines()
    locked = d.f("dropcache.locked").splitlines()
    files = sorted(n for n in os.listdir(d.low) if n not in ("dropcache.conf", "dropcache_status.txt"))
    check("L1 start with lock: every file 444, the folder 555, dropcache.conf made from the example and left to the user" + sfx,
          r.returncode == 0 and d.pid() and all(f"lock 444 {J(d.low, n)}" in calls for n in files)
          and f"lock 555 {d.low}" in calls and not any("dropcache.conf " in c + " " and c.startswith("lock") for c in calls)
          and any(c.startswith("unlock") and c.endswith(" 660 " + J(d.low, "dropcache.conf")) for c in calls)
          and read(J(d.low, "dropcache.conf")) == "#APPS=x\n" and locked[0].endswith(" " + d.user)
          and all(oct(os.stat(J(d.low, n)).st_mode & 0o777) == "0o444" for n in files)
          and "running (pid" in read(J(d.low, "dropcache_status.txt")),
          f"rc={r.returncode} calls={calls[:4]}... locked={locked[:2]} err={r.stderr.strip()[:80]}")

    # L2 the report says so; a later start by the installed copy keeps the lock
    d.ctl("report")
    rep = read(J(d.low, "dropcache_report.txt"))
    open(J(d.wd, "lock_calls"), "w").close()
    d.ictl("start", "plus", "nowindow")
    check("L2 report shows the lock; the installed copy keeps it" + sfx,
          f"from: {d.user}, locked: {d.user}" in rep and f"lock 555 {d.low}" in d.f("lock_calls"),
          f"report={[l for l in rep.splitlines() if l.startswith('from:')]} calls={d.f('lock_calls')[:120]!r}")

    # L3 dropcache.conf cannot take the lock off (any app can write that file); "unlock", run
    #    as root, puts every file back as it was, and a start without lock leaves it open
    with open(J(d.low, "dropcache.conf"), "a") as f:
        f.write("LOCK=off\n")
    d.ictl("start", "plus", "nowindow")
    still = os.path.exists(J(d.wd, "dropcache.locked")) and oct(os.stat(J(d.low, "dropcache_ctl.sh")).st_mode & 0o777) == "0o444"
    r = d.ictl("unlock")
    said = read(J(d.low, "dropcache_status.txt")).split("\n")[1]
    after = {n: oct(os.stat(J(d.low, n)).st_mode & 0o777) for n in before}
    d.ictl("start", "plus", "nowindow")
    check("L3 a line in dropcache.conf does not unlock; unlock does, and the files get their modes back" + sfx,
          still and r.returncode == 0 and after == before and not os.path.exists(J(d.wd, "dropcache.locked"))
          and f"unlocked: {d.user}" in said and f"folder unlocked: {d.user}" in d.f("dropcache_log.txt") and d.pid(),
          f"still={still} said={said!r} before={before} after={after}")
    d.close()

    # L4 uninstall unlocks, then removes everything in the install dir, the copy of this file too
    d = to_sdcard(Device(shell))
    d.ctl("start", "plus", "nowindow", "lock")
    r = d.ictl("uninstall")
    left = sorted(f for f in os.listdir(d.wd) if f.startswith("dropcache"))
    check("L4 uninstall from the installed copy: the folder unlocked, nothing left in the install dir" + sfx,
          r.returncode == 0 and left == [] and d.pid() is None
          and oct(os.stat(J(d.low, "dropcache_ctl.sh")).st_mode & 0o777) != "0o444"
          and "uninstalled" in read(J(d.low, "dropcache_status.txt")),
          f"left={left} status={read(J(d.low, 'dropcache_status.txt')).splitlines()[1:2]}")
    d.close()

    # L5 a folder outside the internal storage (an SD card): not locked, it starts anyway
    d = Device(shell)
    r = d.ctl("start", "plus", "nowindow", "lock")
    check("L5 lock asked for, folder not on the internal storage: not locked, started anyway, the log says why" + sfx,
          r.returncode == 0 and d.pid() and not os.path.exists(J(d.wd, "dropcache.locked"))
          and "is not on the internal storage" in d.f("dropcache_log.txt"),
          f"log={d.f('dropcache_log.txt')[-160:]!r}")
    d.close()

    # L6 an update of a locked folder: the new files written, and locked as well
    d = update_device(shell)
    to_sdcard(d)
    d.ctl("start", "plus", "nowindow", "lock")
    open(J(d.wd, "lock_calls"), "w").close()
    r = d.ictl("update")
    calls = d.f("lock_calls")
    check("L6 update of a locked folder: new version in the folder, running, its files locked again" + sfx,
          r.returncode == 0 and f"VERSION={NEW}" in read(J(d.low, "dropcache_body.sh")) and d.pid()
          and f"lock 444 {J(d.low, 'dropcache_body.sh')}" in calls and os.path.exists(J(d.wd, "dropcache.locked"))
          and f"updated from {d.own} to {NEW} and started again" in read(J(d.low, "dropcache_status.txt")),
          f"rc={r.returncode} status={read(J(d.low, 'dropcache_status.txt')).splitlines()[1:2]} calls={calls[:100]!r}")
    d.close()


FIND_CTL = ('sh "$(ls /data/local/tmp/dropcache_ctl.sh 2>/dev/null || '
            'find /sdcard/ -path \'*/Android\' -prune -o -name dropcache_ctl.sh -exec ls -t {} + 2>/dev/null | head -n 1)"')


CURL_STUB = r"""#!/bin/sh
# curl for the update tests: GitHub as files under $SIMDIR. releases/latest answers with a
# redirect to $SIMDIR/server_latest, a release zip comes from $SIMDIR/server/<tag>/<zip>.
head=; out=; url=
while [ $# -gt 0 ]; do
  case $1 in -o) out=$2; shift ;; --max-time) shift ;; -w) code=1; shift ;; -*I*) head=1 ;; -*) ;; *) url=$1 ;; esac
  shift
done
echo "$url" >> "$SIMDIR/curl_calls"
[ -f "$SIMDIR/offline" ] && { echo "curl: (6) Could not resolve host" >&2; exit 6; }
if [ -n "$head" ]; then
  printf 'HTTP/1.1 302 Found\r\nLocation: https://github.com/asa07-salihg/AynRamScript/releases/tag/%s\r\n\r\n' "$(cat "$SIMDIR/server_latest")"
  exit 0
fi
f=$SIMDIR/server/${url##*/releases/download/}
if [ -f "$SIMDIR/server_error" ]; then       # GitHub is down, or had too many requests
  [ -n "$code" ] && cat "$SIMDIR/server_error"
  echo "curl: (22) The requested URL returned an error" >&2; exit 22
fi
[ -f "$f" ] || { [ -n "$code" ] && printf 404; echo "curl: (22) The requested URL returned error: 404" >&2; exit 22; }
cp "$f" "$out"
[ -n "$code" ] && printf 200
exit 0
"""

NEW = "99.0"   # the version the update tests release


def update_device(shell, latest=NEW, tamper=None, conf="APPS=no.such.app.here\n"):
    """A Device with a curl stub and a release of version 'latest' on the fake GitHub. Its
    files are this package, hooked like the Device's own, with VERSION set to 'latest'.
    tamper: what is wrong with the release (None: nothing)."""
    d = Device(shell, conf=conf)
    own = re.search(r"^VERSION=(\S+)", read(J(d.user, "dropcache_body.sh")), re.M).group(1)
    shutil.copy(J(PACKAGES[PKG], "dropcache_picker.dex"), d.user)
    bin_dir = J(d.wd, "bin")
    os.makedirs(bin_dir)
    open(J(bin_dir, "curl"), "w").write(CURL_STUB)
    os.chmod(J(bin_dir, "curl"), 0o755)
    d.env["PATH"] = bin_dir + os.pathsep + d.env["PATH"]
    open(J(d.wd, "server_latest"), "w").write(latest + "\n")
    rel = J(d.wd, "release")
    os.makedirs(rel)
    for n in os.listdir(PACKAGES[PKG]):
        if n != "dropcache_files.txt":
            shutil.copy(J(PACKAGES[PKG], n), rel)
    instrument(PACKAGES[PKG], rel, overrides={"APPS": "no.such.app.here", "VERSION": latest},
               keep=("nap", "drop", "stamp", "findapp", "now"))
    if tamper == "syntax":
        with open(J(rel, "dropcache_stop.sh"), "a") as f:
            f.write("if then fi (\n")
    names = sorted(os.listdir(rel))
    sums = [f"{hashlib.sha256(open(J(rel, n), 'rb').read()).hexdigest()}  {n}" for n in names]
    if tamper == "badname":
        sums.append("0" * 64 + "  ../escape.sh")
    open(J(rel, "dropcache_files.txt"), "w").write(f"# AynRamScript files, package {PKG}, version {latest}\n" + "\n".join(sums) + "\n")
    if tamper == "hash":
        with open(J(rel, "dropcache_ctl.sh"), "a") as f:
            f.write("# changed after the list was made\n")
    if tamper == "missing":
        os.remove(J(rel, "dropcache_tuning.sh"))
    if tamper != "nozip":
        os.makedirs(J(d.wd, "server", latest))
        with zipfile.ZipFile(J(d.wd, "server", latest, f"AynRamScript-{PKG}.zip"), "w") as z:
            for n in sorted(os.listdir(rel)):
                z.write(J(rel, n), "AYNRAMSCRIPT/" + n)
    d.own, d.rel = own, rel
    return d


def folder(d):
    """The user folder, file by file (the status file aside)."""
    return {n: open(J(d.user, n), "rb").read() for n in os.listdir(d.user) if n != "dropcache_status.txt"}


def update_tests(shell):
    """dropcache_ctl.sh update: the newest release from GitHub, checked before anything changes."""
    sfx = f" ({PKG}, {shell})"

    # U1 already the newest: only the redirect is asked for, nothing is downloaded or changed
    d = update_device(shell)
    open(J(d.wd, "server_latest"), "w").write(d.own + "\n")
    before = folder(d)
    r = d.ctl("update")
    calls = d.f("curl_calls").splitlines()
    check("U1 update when already the newest: says so, one request, nothing changed" + sfx,
          r.returncode == 0 and f"up to date: this is {d.own} and the newest release is {d.own}" in d.status()
          and len(calls) == 1 and calls[0].endswith("/releases/latest") and folder(d) == before and not r.stderr.strip(),
          f"rc={r.returncode} status={d.status().splitlines()[1:2]} calls={calls} err={r.stderr.strip()[:80]}")
    d.close()

    # U2 a newer release while the script runs: every file replaced, dropcache.conf kept, the
    #    new version runs, the same way (plus), and nothing is left in the download folder
    d = update_device(shell)
    d.ctl("start", "plus", "nowindow")
    pid1 = d.pid()
    conf = read(J(d.user, "dropcache.conf"))
    r = d.ctl("update")
    pid2 = d.pid()
    same = all(open(J(d.user, n), "rb").read() == open(J(d.rel, n), "rb").read() for n in os.listdir(d.rel))
    check("U2 update with a newer release: all files replaced, conf kept, started again in plus as the new version" + sfx,
          r.returncode == 0 and pid1 and pid2 and pid1 != pid2 and same and read(J(d.user, "dropcache.conf")) == conf
          and f"updated from {d.own} to {NEW} and started again (pid {pid2}), plus" in d.status()
          and f"start v{NEW} " in last_start(d.f("dropcache_log.txt")) and f"VERSION={NEW}" in d.f("dropcache_body.sh")
          and d.f("dropcache.mode").strip() == "plus" and not os.path.exists(J(d.wd, "dropcache_update"))
          and calls_ok(d) and not r.stderr.strip(),
          f"rc={r.returncode} pids={pid1},{pid2} same={same} status={d.status().splitlines()[1:2]} err={r.stderr.strip()[:80]}")
    d.close()

    # U3 a release that is wrong in some way: the folder and the running copy stay as they were
    for tamper, says in (("hash", "dropcache_ctl.sh did not match its sha256"),
                         ("syntax", "dropcache_stop.sh did not pass sh -n"),
                         ("missing", "dropcache_tuning.sh is not in"),
                         ("badname", 'the file list names "../escape.sh"'),
                         ("nozip", f"could not download AynRamScript-{PKG}.zip of {NEW}"),
                         ("offline", "could not reach GitHub")):
        d = update_device(shell, tamper=tamper)
        if tamper == "offline":
            open(J(d.wd, "offline"), "w").close()
        d.ctl("start", "plus", "nowindow")
        pid1 = d.pid()
        before = folder(d)
        body = d.f("dropcache_body.sh")
        r = d.ctl("update")
        check(f"U3 update refused ({tamper}): says why, nothing in the folder or the running copy changed" + sfx,
              r.returncode == 1 and f"update failed: {says}" in d.status() and "Nothing was changed." in d.status()
              and folder(d) == before and d.pid() == pid1 and d.f("dropcache_body.sh") == body
              and not os.path.exists(J(d.wd, "escape.sh")) and not os.path.exists(J(d.wd, "dropcache_update")),
              f"rc={r.returncode} status={d.status().splitlines()[1:2]} pid={pid1}->{d.pid()} err={r.stderr.strip()[:80]}")
        d.close()

    # U4 not running, autostart on: the files the boot line starts are the new ones, nothing starts now
    d = update_device(shell)
    d.ctl("autostart", "on")
    r = d.ctl("update")
    check("U4 update while stopped with autostart on: the boot line starts the new version, nothing runs now" + sfx,
          r.returncode == 0 and d.pid() is None and f"VERSION={NEW}" in d.f("dropcache_body.sh")
          and "dropcache_body" in read(d.boot) and "Autostart starts the new version at the next boot" in d.status(),
          f"rc={r.returncode} status={d.status().splitlines()[1:2]} boot={read(d.boot)!r}")
    d.close()

    menu_update_tests(shell, sfx)

    # U5 not running, no autostart: the folder is updated, nothing else
    d = update_device(shell)
    r = d.ctl("update")
    check("U5 update while stopped, no autostart: the folder is new, nothing installed or started" + sfx,
          r.returncode == 0 and d.pid() is None and f"VERSION={NEW}" in read(J(d.user, "dropcache_body.sh"))
          and not os.path.exists(J(d.wd, "dropcache_body.sh")) and "Pick dropcache_run_plus.sh to start it" in d.status(),
          f"rc={r.returncode} status={d.status().splitlines()[1:2]}")
    d.close()


def menu_update_tests(shell, sfx):
    """Check for updates in the window: the update runs, then the window opens again and says
    at the top what the update said, with the version that is in the folder now."""
    tmpbin = tempfile.mkdtemp(prefix="ddmu_")
    with open(J(tmpbin, "app_process"), "w") as f:     # the window: answers the next line of picker_answers
        f.write('#!/bin/sh\nprintf "%s\\n" "$*" >> "$SIMDIR/picker_args"\n'
                'head -n 1 "$SIMDIR/picker_answers"; sed -i 1d "$SIMDIR/picker_answers"\n')
    os.chmod(J(tmpbin, "app_process"), 0o755)
    def menu(d, *answers):
        open(J(d.user, "dropcache_picker.dex"), "w").write("dex\n035\n")
        open(J(d.wd, "picker_answers"), "w").write("\n".join(answers) + "\n")
        env = dict(d.env, PATH=tmpbin + os.pathsep + d.env["PATH"])
        return subprocess.run([d.sh, J(d.user, "dropcache_ctl.sh"), "start", "plus"], env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)

    # M1 the newest already: the window comes back with "up to date" and the same version
    d = update_device(shell)
    open(J(d.wd, "server_latest"), "w").write(d.own + "\n")
    d.ctl("start", "plus", "nowindow")
    pid1 = d.pid()
    r = menu(d, "UPDATE", "CANCEL")
    a = [x.strip() for x in d.f("picker_args").strip().splitlines()]
    check("M1 Check for updates, already the newest: the window opens again saying so, nothing changed" + sfx,
          r.returncode == 0 and len(a) == 2 and a[0].endswith(f" plus plus {d.own}")
          and a[1].endswith(f" plus plus {d.own} up to date: this is {d.own} and the newest release is {d.own}")
          and d.pid() == pid1 and not r.stderr.strip(),
          f"rc={r.returncode} args={[x[-70:] for x in a]} err={r.stderr.strip()[:80]}")
    d.close()

    # M2 a newer release: updated and started again, then the new version's window says so
    d = update_device(shell)
    d.ctl("start", "plus", "nowindow")
    pid1 = d.pid()
    r = menu(d, "UPDATE", "CANCEL")
    a = [x.strip() for x in d.f("picker_args").strip().splitlines()]
    pid2 = d.pid()
    check("M2 Check for updates with a newer release: updated, running the new version, the window says so" + sfx,
          r.returncode == 0 and len(a) == 2 and pid2 and pid2 != pid1
          and a[1].endswith(f" plus plus {NEW} updated from {d.own} to {NEW} and started again (pid {pid2}), plus")
          and f"VERSION={NEW}" in read(J(d.user, "dropcache_body.sh")) and not r.stderr.strip(),
          f"rc={r.returncode} args={[x[-90:] for x in a]} pids={pid1},{pid2} err={r.stderr.strip()[:80]}")
    d.close()
    shutil.rmtree(tmpbin, ignore_errors=True)


def calls_ok(d):
    """The update asked for releases/latest, then for the zip of this package, nothing else."""
    calls = d.f("curl_calls").splitlines()
    return (len(calls) == 2 and calls[0].endswith("/releases/latest")
            and calls[1].endswith(f"/releases/download/{NEW}/AynRamScript-{PKG}.zip"))


def package_tests():
    """The packages must stay the same script with different tuning, and the launchers must
    fit what 'Run script as Root' can run."""
    base = PACKAGES["16gb"]
    names = sorted(os.listdir(base))
    shared = [n for n in names if n != "dropcache_tuning.sh"]
    raw = lambda path: open(path, "rb").read()
    differ = [f"{p}/{n}" for p in PACKAGES for n in shared if raw(J(PACKAGES[p], n)) != raw(J(base, n))]
    check("P1 all packages hold the same files; all but dropcache_tuning.sh are identical",
          all(sorted(os.listdir(PACKAGES[p])) == names for p in PACKAGES) and not differ, f"differ: {differ}")
    L = {p: tuning_limits(p) for p in PACKAGES}
    ram_keys = ("HIGH_KB", "CAP_KB", "LOW_KB", "FLOOR_KB")
    other = [k for k in L["16gb"] if k not in ram_keys]
    auto_text = read(J(PACKAGES["auto"], "dropcache_tuning.sh"))
    in_auto = lambda p: "; ".join(f"{k}={L[p][k]}" for k in ram_keys) in auto_text
    check("P2 tuning: timings are the same everywhere; 12 and 8 GB limits are 3/4 and 1/2 of the 16 GB ones; auto holds all three sets",
          all(L[p][k] == L["16gb"][k] for p in PACKAGES for k in other)
          and all(L["12gb"][k] * 4 == L["16gb"][k] * 3 and L["8gb"][k] * 2 == L["16gb"][k] for k in ram_keys)
          and all(L["auto"][k] == L["16gb"][k] for k in ram_keys) and in_auto("12gb") and in_auto("8gb")
          and all(f"TUNING={p}\n" in read(J(PACKAGES[p], "dropcache_tuning.sh")) for p in PACKAGES),
          f"16gb={ {k: L['16gb'][k] // 1024 for k in ram_keys} } MB")
    launchers = [n for n in names if n.startswith("dropcache_") and n.endswith(".sh")
                 and n not in ("dropcache_body.sh", "dropcache_ctl.sh", "dropcache_tuning.sh")]
    bad = []
    for n in launchers:
        lines = read(J(base, n)).splitlines()
        cmds = [l for l in lines if l and not l.startswith("#")]
        # one command line, under 200 characters (the runner failed at 256), nothing in the
        # comment that a shell could act on, the installed copy first, else the same search
        if (len(cmds) != 1 or max(map(len, lines)) >= 200 or any(c in l for l in lines if l.startswith("#") for c in "<>&|;$`")
                or not cmds[0].startswith(FIND_CTL + " ") or not cmds[0].endswith(" > /dev/null 2>&1 &")):
            bad.append(n)
    starts = [n for n in launchers if " start" in read(J(base, n))]
    check("P3 launchers: 6 files, each one short command line that calls dropcache_ctl.sh in the background; the starts lock",
          len(launchers) == 6 and not bad and sorted(starts) == ["dropcache_run_basic.sh", "dropcache_run_plus.sh"]
          and all(" lock > /dev/null" in read(J(base, n)) for n in starts), f"launchers={len(launchers)} bad={bad}")

    # P8 the release zips: each holds its package in AYNRAMSCRIPT/ and a dropcache_files.txt that
    #    names every file with its sha256, for the update. The repo itself has no such file.
    bad8 = []
    if shutil.which("zip"):
        out = tempfile.mkdtemp(prefix="dddist_")
        subprocess.run(["sh", J(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "make_release.sh"), out],
                       capture_output=True, timeout=60)
        for p in PACKAGES:
            version = re.search(r"^VERSION=(\S+)", read(J(PACKAGES[p], "dropcache_body.sh")), re.M).group(1)
            try:
                z = zipfile.ZipFile(J(out, f"AynRamScript-{p}.zip"))
                files = {i.filename[13:]: z.read(i) for i in z.infolist() if i.filename.startswith("AYNRAMSCRIPT/") and not i.is_dir()}
            except (OSError, zipfile.BadZipFile):
                bad8.append(f"{p}: no zip"); continue
            lines = files.pop("dropcache_files.txt", b"").decode().splitlines()
            got = dict((l.split("  ", 1)[1], l.split("  ", 1)[0]) for l in lines[1:] if "  " in l)
            want = {n: hashlib.sha256(b).hexdigest() for n, b in files.items()}
            if (lines[:1] != [f"# AynRamScript files, package {p}, version {version}"] or got != want
                    or len(lines) != len(want) + 1 or sorted(files) != sorted(os.listdir(PACKAGES[p]))):
                bad8.append(p)
        shutil.rmtree(out, ignore_errors=True)
    else:
        bad8.append("no zip command here")
    check("P8 release zips: the package and a dropcache_files.txt with the sha256 of every file in it; none in the repo",
          not bad8 and not any(os.path.exists(J(PACKAGES[p], "dropcache_files.txt")) for p in PACKAGES), f"bad: {bad8}")

    # P6 the launchers find the folder where it ended up: in Download as it should be, one level
    # deeper (a zip unpacked into its own folder), at the top of the storage, renamed, or deep
    # in other folders; with an older copy elsewhere, the newest one is used
    stub = '#!/bin/sh\necho "$0 $*" >> "$(dirname "$0")/called"\n'
    wrong = []
    for where in ("Download/AYNRAMSCRIPT", "Download/AynRamScript-16gb/AYNRAMSCRIPT", "AYNRAMSCRIPT",
                  "Download/AYNRAMSCRIPT (1)", "Documents/Games/Tools/Old stuff/AYNRAMSCRIPT"):
        root = tempfile.mkdtemp(prefix="ddsd_")
        os.makedirs(J(root, "Download", "Other"))
        os.makedirs(J(root, "Android", "data", "some.app", "files", "AYNRAMSCRIPT"))
        open(J(root, "Android", "data", "some.app", "files", "AYNRAMSCRIPT", "dropcache_ctl.sh"), "w").write(stub)
        older = J(root, "Backup", "AYNRAMSCRIPT")
        os.makedirs(older)
        open(J(older, "dropcache_ctl.sh"), "w").write(stub)
        os.utime(J(older, "dropcache_ctl.sh"), (1000000000, 1000000000))
        folder = J(root, where)
        os.makedirs(folder, exist_ok=True)
        open(J(folder, "dropcache_ctl.sh"), "w").write(stub)
        os.makedirs(J(root, "tmp"))
        for n in launchers:
            cmd = [l for l in read(J(base, n)).splitlines() if l and not l.startswith("#")][0]
            cmd = cmd.replace("/sdcard/", root + "/").replace("/data/local/tmp/", J(root, "tmp") + "/").replace(" &", "")
            subprocess.run(["sh", "-c", cmd], timeout=20)
        called = read(J(folder, "called")).split("\n") if os.path.exists(J(folder, "called")) else []
        args = sorted(c.split("dropcache_ctl.sh ", 1)[1] for c in called if c)
        if args != sorted(["start plus lock", "start lock", "stop", "report", "uninstall", "update"]):
            wrong.append(f"{where}: {args}")
        shutil.rmtree(root, ignore_errors=True)
    check("P6 launchers, nothing installed yet: they find the newest copy anywhere on the storage outside Android/",
          not wrong, f"wrong={wrong}")

    # P9 once installed, the launchers run the installed copy and not any file on the storage,
    #    even one an app put there with a date in the future
    root = tempfile.mkdtemp(prefix="ddsd_")
    os.makedirs(J(root, "tmp"))
    open(J(root, "tmp", "dropcache_ctl.sh"), "w").write('echo "installed $*" >> "' + J(root, "called") + '"\n')
    planted = J(root, "Download", "x", "AYNRAMSCRIPT")
    os.makedirs(planted)
    open(J(planted, "dropcache_ctl.sh"), "w").write('echo "planted $*" >> "' + J(root, "called") + '"\n')
    os.utime(J(planted, "dropcache_ctl.sh"), (4102444800, 4102444800))     # 2100
    for n in launchers:
        cmd = [l for l in read(J(base, n)).splitlines() if l and not l.startswith("#")][0]
        cmd = cmd.replace("/sdcard/", root + "/").replace("/data/local/tmp/", J(root, "tmp") + "/").replace(" &", "")
        subprocess.run(["sh", "-c", cmd], timeout=20)
    ran = sorted(read(J(root, "called")).splitlines())
    check("P9 launchers, installed: the installed copy runs, a planted newer file on the storage does not",
          ran == sorted(["installed start plus lock", "installed start lock", "installed stop", "installed report",
                         "installed uninstall", "installed update"]), f"ran={ran}")
    shutil.rmtree(root, ignore_errors=True)

    # P7 no copy of the folder on the storage at all (only the picked file was copied, or the
    # folder sits on the SD card): the launcher runs nothing. It must not fall back on whatever
    # file happens to be in the folder it was started from.
    root = tempfile.mkdtemp(prefix="ddsd_")
    os.makedirs(J(root, "storage", "Download"))
    os.makedirs(J(root, "cwd"))
    open(J(root, "cwd", "a_file"), "w").write('echo "$0 $*" >> "$(dirname "$0")/called"\n')
    for n in launchers:
        cmd = [l for l in read(J(base, n)).splitlines() if l and not l.startswith("#")][0]
        cmd = cmd.replace("/sdcard/", J(root, "storage") + "/").replace("/data/local/tmp/", J(root, "cwd") + "/none/").replace(" &", "")
        subprocess.run(["sh", "-c", f'cd "{J(root, "cwd")}" && {cmd}'], timeout=20)
    ran = read(J(root, "cwd", "called"))
    check("P7 launchers with no copy on the storage: nothing is run", not ran, f"ran={ran!r}")
    shutil.rmtree(root, ignore_errors=True)
    crlf = [f"{p}/{n}" for p in PACKAGES for n in names
            if not n.endswith(".dex") and b"\r" in open(J(PACKAGES[p], n), "rb").read()]
    check("P4 no text file in the packages has Windows line endings", not crlf, f"{crlf}")
    dex = raw(J(base, "dropcache_picker.dex")) if os.path.exists(J(base, "dropcache_picker.dex")) else b""
    check("P5 the app window is in the package as a dex file", dex.startswith(b"dex\n"), f"{dex[:8]!r}")


def main():
    global PKG
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--shell", action="append", help="shell to test with (default: mksh)")
    ap.add_argument("--package", action="append", choices=sorted(PACKAGES), help="default: all")
    ap.add_argument("--only", choices=("loop", "pace", "limits", "lmkd", "settings", "pools", "zram", "lru", "hold", "room", "control", "packages"), help="one group of tests")
    a = ap.parse_args()
    groups = {"loop": loop_tests, "pace": pace_tests, "limits": limits_tests, "lmkd": lmkd_tests,
              "settings": settings_tests, "pools": pool_tests, "zram": zram_tests, "lru": lru_tests, "hold": hold_tests, "room": room_tests, "control": lambda sh: (control_tests(sh), update_tests(sh), install_tests(sh))}
    # the loop and pace tests are written in the 16 GB numbers, which is what the 16gb and
    # auto packages use on the simulated 16 GB device; limits_tests covers every package
    sixteen_only = ("loop", "pace", "lmkd")
    if a.only in (None, "packages"):
        package_tests()
    for shell in a.shell or ["mksh"]:
        for PKG in a.package or ["16gb", "12gb", "8gb", "auto"]:
            for name, fn in groups.items():
                if a.only not in (None, name) or (name in sixteen_only and PKG not in ("16gb", "auto")):
                    continue
                fn(shell)
    bad = [n for n, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} passed" + (f"; FAILED: {bad}" if bad else ""))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
