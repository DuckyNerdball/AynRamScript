"""Draws the charts in research/charts/ from the real logs in research/data/.

    python3 research/make_charts.py

Needs nothing but Python 3. Every number in a session chart is read from the log:

  in use      MemTotal - free - file cache, so everything that is neither free nor file cache
  file cache  what the script itself counts as cache: Active(file) + Inactive(file)
  drops       one tick per "drop(...)" line

The "hb" lines give one point a minute. A drop line gives two more, the values just
before and just after the drop, which is why the cache line looks like a saw.

The session charts count a GB as 1000^3 bytes, the way the "16 GB" on the box does, so the
RAM of the Thor Max comes out as 16.0 GB. The tables in FINDINGS.md are in MB of 1024 kB.

Two charts are about the memory blocks plus moves (8.2 and 8.3). They count a GB as 1024 MB,
so that one GB is 8 blocks of 128 MB and the numbers match sections 8 and 9 of FINDINGS.md:

  normal_zone_v82   the Normal zone in a game: Normal "managed" from the zoneinfo in the
                    report minus "normal_free" of each hb line and of each drop line (the
                    value just before the drop; the log has none for just after)
  restore_v83       the 24 blocks over one morning: how many are in Normal, counted from the
                    "started" and "closed" lines, and how many are parked (offline_blocks)
"""
import html
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

OUT = os.path.join(HERE, "charts")
GB = 1e9 / 1024          # kB in a GB of 1000^3 bytes (/proc/meminfo's kB are 1024 bytes)
TOTAL_KB = 15621188       # MemTotal of the Thor Max, from the "ram" line of the 8.0 log

# Without the script the game was closed when the RAM display in AYN's own panel showed
# about 11 GB in use. That is a reading by eye on the device, not a value from a log.
STOCK_CLOSED_GB = 11

# The session logs to draw: file, output name, title.
SESSIONS = [
    ("real_v7plus_1107.txt", "session_1128_v7", "AYN Thor Max 16 GB, 28 November, version 7 with plus"),
    ("real_v72_1201.txt", "session_1201_v72", "AYN Thor Max 16 GB, 1 December, version 7.2 with plus"),
    ("real_v80_1201.txt", "session_1201_v80", "AYN Thor Max 16 GB, 1 December, version 8.0 with plus and both options on"),
]

# Memory at a loading screen, in GB, as measured on the device (see REPORT.md, "Calibration").
LOADING_SCREEN = [("Shown as available", 6.7, False), ("File cache", 6.3, False), ("Actually free", 0.2, True)]

HB = re.compile(r"\d\d-\d\d (\d\d):(\d\d):(\d\d) hb free (\d+)kB filecache (\d+)kB")
DROP = re.compile(r"\d\d-\d\d (\d\d):(\d\d):(\d\d) drop\(\w+\): free (\d+)kB -> (\d+)kB\s+filecache (\d+)kB -> (\d+)kB")
BREAK = re.compile(r"\d\d-\d\d \d\d:\d\d:\d\d (start v|stopped|\S+ started \()")
GAP = 90                  # seconds without a line = the app was closed in between

STYLE = """
  text { font-family: system-ui, -apple-system, "Segoe UI", sans-serif; }
  .bg { fill: #ffffff; stroke: rgba(11,11,11,0.10); }
  .ink { fill: #191919; }
  .ink2 { fill: #666666; }
  .grid { stroke: #e7e7e7; }
  .axis { stroke: #c2c2c2; }
  .tick { stroke: #666666; }
  .use { stroke: #257de0; }
  .usefill { fill: #257de0; }
  .cache { stroke: #f47230; }
  .cachefill { fill: #f47230; }
  .ring { stroke: #ffffff; }
  .quiet { fill: #c2c2c2; }
  .halo { stroke: #ffffff; stroke-width: 5px; stroke-linejoin: round; paint-order: stroke; }
  @media (prefers-color-scheme: dark) {
    .bg { fill: #191919; stroke: rgba(255,255,255,0.10); }
    .ink { fill: #efefef; }
    .ink2 { fill: #9c9c9c; }
    .grid { stroke: #303030; }
    .axis { stroke: #474747; }
    .tick { stroke: #9c9c9c; }
    .use { stroke: #338ced; }
    .usefill { fill: #338ced; }
    .cache { stroke: #e76624; }
    .cachefill { fill: #e76624; }
    .ring { stroke: #191919; }
    .quiet { fill: #5c5c5c; }
    .halo { stroke: #191919; }
  }
"""


def read_log(path):
    """-> (segments, drop_times). A segment is a list of (seconds, free_kb, cache_kb) while the app was open."""
    segments, current, drops, last = [], [], [], None
    for line in open(path):
        hb, drop = HB.match(line), DROP.match(line)
        if not hb and not drop:
            if BREAK.match(line) and current:
                segments.append(current)
                current = []
            continue
        m = hb or drop
        t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        if current and last is not None and t - last > GAP:
            segments.append(current)
            current = []
        if hb:
            current.append((t, int(m.group(4)), int(m.group(5))))
        else:
            current.append((t, int(m.group(4)), int(m.group(6))))    # just before the drop
            current.append((t, int(m.group(5)), int(m.group(7))))    # just after
            drops.append(t)
        last = t
    if current:
        segments.append(current)
    return [s for s in segments if len(s) > 1], drops


# Who made the charts, for programs that read an SVG's metadata.
CREATOR = '<metadata>Author: asa07-salihg</metadata>'


def svg_page(width, height, label, body):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" role="img" aria-label="%s">\n'
            '%s\n'
            '<style>%s</style>\n'
            '<rect class="bg" x="0.5" y="0.5" width="%d" height="%d" rx="10"/>\n%s</svg>\n'
            % (width, height, html.escape(label, quote=True), CREATOR, STYLE, width - 1, height - 1, body))


def text(x, y, content, cls="ink2", size=13, anchor="start", weight=None):
    extra = ' font-weight="%s"' % weight if weight else ""
    return '<text class="%s" x="%.1f" y="%.1f" font-size="%d" text-anchor="%s"%s>%s</text>\n' % (
        cls, x, y, size, anchor, extra, html.escape(content))


def session_chart(log, title):
    segments, drops = read_log(log)
    width, height = 1000, 426
    left, right, top, bottom = 70, 968, 98, 346
    t0, t1 = segments[0][0][0], segments[-1][-1][0]

    def px(t):
        return left + (t - t0) / float(t1 - t0) * (right - left)

    def py(kb):
        return bottom - kb / float(TOTAL_KB) * (bottom - top)

    peak_t, peak_kb = max(((t, TOTAL_KB - free - cache) for s in segments for (t, free, cache) in s),
                          key=lambda p: p[1])

    out = text(32, 42, title, "ink", 19, weight=600)
    # legend
    out += '<line class="use" x1="32" x2="56" y1="66" y2="66" stroke-width="2" stroke-linecap="round"/>\n'
    out += text(64, 70.5, "in use (neither free nor file cache)", "ink", 13)
    out += '<line class="cache" x1="318" x2="342" y1="66" y2="66" stroke-width="2" stroke-linecap="round"/>\n'
    out += text(350, 70.5, "file cache", "ink", 13)
    out += '<line class="tick" x1="452" x2="452" y1="61" y2="71" stroke-width="1"/>\n'
    out += text(462, 70.5, "%d drops" % len(drops), "ink", 13)
    out += '<line class="tick" x1="566" x2="590" y1="66" y2="66" stroke-width="1.5" stroke-dasharray="6 5"/>\n'
    out += text(598, 70.5, "without the script: closed at about %d GB" % STOCK_CLOSED_GB, "ink", 13)

    # grid: every 4 GB, and the top edge is all the RAM there is
    for gb in (4, 8, 12):
        y = py(gb * GB)
        out += '<line class="grid" x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke-width="1"/>\n' % (left, right, y, y)
        out += text(left - 10, y + 4.5, "%d GB" % gb, "ink2", 13, "end")
    out += text(left - 10, bottom + 4.5, "0", "ink2", 13, "end")
    out += '<line class="axis" x1="%d" x2="%d" y1="%d" y2="%d" stroke-width="1"/>\n' % (left, right, top, top)
    out += text(right, top - 8, "all the RAM in the device, %.1f GB" % (TOTAL_KB / GB), "ink2", 12, "end")
    out += '<line class="axis" x1="%d" x2="%d" y1="%d" y2="%d" stroke-width="1"/>\n' % (left, right, bottom, bottom)

    # minutes since the first line of the log along the bottom
    span = (t1 - t0) / 60.0
    step = next(s for s in (1, 2, 5, 10, 20, 30, 60) if span / s <= 9)
    out += text(left - 10, bottom + 21, "min", "ink2", 12, "end")
    for minute in range(0, int(span) + 1, step):
        x = px(t0 + minute * 60)
        out += '<line class="axis" x1="%.1f" x2="%.1f" y1="%d" y2="%d" stroke-width="1"/>\n' % (x, x, bottom, bottom + 5)
        out += text(x, bottom + 21, "%d" % minute, "ink2", 13, "middle")

    # one tick per drop
    out += text(left - 10, bottom + 46, "drops", "ink2", 12, "end")
    for t in drops:
        out += '<line class="tick" x1="%.1f" x2="%.1f" y1="%d" y2="%d" stroke-width="1"/>\n' % (px(t), px(t), bottom + 36, bottom + 48)

    # the two lines, one piece per stretch the app was open
    for seg in segments:
        use = " ".join("%.1f,%.1f" % (px(t), py(TOTAL_KB - free - cache)) for (t, free, cache) in seg)
        cache_line = " ".join("%.1f,%.1f" % (px(t), py(cache)) for (t, free, cache) in seg)
        out += '<polygon class="usefill" opacity="0.10" points="%.1f,%d %s %.1f,%d"/>\n' % (
            px(seg[0][0]), bottom, use, px(seg[-1][0]), bottom)
        out += '<polyline class="cache" fill="none" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" points="%s"/>\n' % cache_line
        out += '<polyline class="use" fill="none" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" points="%s"/>\n' % use

    # where it ended without the script
    y = py(STOCK_CLOSED_GB * GB)
    out += '<line class="tick" x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke-width="1.5" stroke-dasharray="6 5"/>\n' % (left, right, y, y)

    # the highest point
    x, y = px(peak_t), py(peak_kb)
    out += '<circle class="usefill ring" cx="%.1f" cy="%.1f" r="5" stroke-width="2"/>\n' % (x, y)
    on_right = x > (left + right) / 2
    out += text(x - 12 if on_right else x + 12, y + 27, "highest: %.1f GB" % (peak_kb / GB), "ink", 13,
                "end" if on_right else "start", 600)
    label = "%s. Memory in use and file cache over time, %d cache drops." % (title, len(drops))
    return svg_page(width, height, label, out)


def loading_screen_chart():
    width, height = 1000, 210
    x0, per_gb, thick = 232, 86.0, 22
    out = text(32, 42, 'What "available" means at a loading screen', "ink", 19, weight=600)
    for row, (name, gb, strong) in enumerate(LOADING_SCREEN):
        y = 74 + row * 42
        w = max(gb * per_gb, 5)
        r = 4 if w > 8 else 2
        out += text(x0 - 12, y + 16, name, "ink", 14, "end")
        out += '<path class="%s" d="M%d,%d h%.1f a%d,%d 0 0 1 %d,%d v%d a%d,%d 0 0 1 -%d,%d h-%.1f z"/>\n' % (
            "usefill" if strong else "quiet", x0, y, w - r, r, r, r, r, thick - 2 * r, r, r, r, r, w - r)
        out += text(x0 + w + 10, y + 16, "%.1f GB" % gb, "ink", 14, weight=600)
    out += '<line class="axis" x1="%d" x2="%d" y1="66" y2="%d" stroke-width="1"/>\n' % (x0, x0, 74 + 2 * 42 + thick + 8)
    return svg_page(width, height, "Memory at a loading screen: 6.7 GB shown as available, 6.3 GB file cache, 0.2 GB free.", out)


GIB = 1048576.0            # kB in a GB of 1024 MB, for the two block charts
BLOCK_KB = 131072          # one memory block of the Thor Max, 128 MB
EXTRA_BLOCKS = 24          # the 3 GB plus moves to Normal on the Thor Max

# The game in data/real_v82_game_1206.txt: from the start of the script to the end of the log.
GAME_LOG = "real_v82_game_1206.txt"
GAME_FROM, GAME_TO = "22:27:40", "23:59:59"

# The morning in data/real_v83_1207.txt, from two minutes before the driver parked blocks
# again to the end of the log. At the start 2 of the 24 blocks are in Normal: the test in
# ramload/revert_try.sh had put 22 back in Movable (data/revert_1207.txt), which the script's
# own log can't show.
RESTORE_LOG = "real_v83_1207.txt"
RESTORE_FROM = "10:58:23"
RESTORE_START_NORMAL = 2
CLOSED_AT = "11:10:47"     # when DroidDeck was closed (FINDINGS.md, section 9); the log only has the restore
MOVABLE_POOL_BLOCKS = 32   # the Movable zone at boot, 4 GB: the lowest 8 blocks plus the 24 plus moves
TOTAL_BLOCKS = 128         # "memory blocks: 128" in the reports, 16 GB
V82_BACK = 3               # with 8.2, 3 of the 24 went back after a game (data/real_v82_revert_1207.txt)

NFREE = re.compile(r"\d\d-\d\d (\d\d:\d\d:\d\d) (?:hb|drop\(\w+\)).* normal_free (\d+)kB")
MANAGED = re.compile(r"^\s+managed\s+(\d+)")
STARTED = re.compile(r"\d\d-\d\d (\d\d:\d\d:\d\d) \S+ started \(pid \d+\): onlined (\d+) blocks as Normal "
                     r"and \d+ as Movable, moved (\d+) from Movable to Normal.*offline now (\d+)")
CLOSED = re.compile(r"\d\d-\d\d (\d\d:\d\d:\d\d) \S+ closed: put (\d+) blocks back in Movable")
OFFLINE = re.compile(r"\d\d-\d\d (\d\d:\d\d:\d\d) hb .* offline_blocks (\d+)")


def secs(hms):
    h, m, s = hms.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def frame(out, left, right, top, bottom, t0, t1, ymax, ystep, top_label, ticks_name, ticks):
    """Grid, axes, minutes and a row of ticks for the two block charts. ymax and ystep in GB."""
    def px(t):
        return left + (t - t0) / float(t1 - t0) * (right - left)

    def py(gb):
        return bottom - gb / float(ymax) * (bottom - top)

    gb = ystep
    while gb < ymax - 1e-9:
        y = py(gb)
        out += '<line class="grid" x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke-width="1"/>\n' % (left, right, y, y)
        out += text(left - 10, y + 4.5, "%g GB" % gb, "ink2", 13, "end")
        gb += ystep
    out += text(left - 10, bottom + 4.5, "0", "ink2", 13, "end")
    out += '<line class="axis" x1="%d" x2="%d" y1="%d" y2="%d" stroke-width="1"/>\n' % (left, right, top, top)
    out += text(right, top - 8, top_label, "ink2", 12, "end")
    out += '<line class="axis" x1="%d" x2="%d" y1="%d" y2="%d" stroke-width="1"/>\n' % (left, right, bottom, bottom)
    span = (t1 - t0) / 60.0
    step = next(s for s in (1, 2, 3, 5, 10, 20, 30, 60) if span / s <= 7)
    out += text(left - 10, bottom + 21, "min", "ink2", 12, "end")
    for minute in range(0, int(span) + 1, step):
        x = px(t0 + minute * 60)
        out += '<line class="axis" x1="%.1f" x2="%.1f" y1="%d" y2="%d" stroke-width="1"/>\n' % (x, x, bottom, bottom + 5)
        out += text(x, bottom + 21, "%d" % minute, "ink2", 13, "middle")
    out += text(left - 10, bottom + 46, ticks_name, "ink2", 12, "end")
    for t in ticks:
        out += '<line class="tick" x1="%.1f" x2="%.1f" y1="%d" y2="%d" stroke-width="1"/>\n' % (px(t), px(t), bottom + 36, bottom + 48)
    return out, px, py


def legend(items):
    """items: (kind, label) with kind use, cache, tick or dash, in one row."""
    out, x = "", 32
    for kind, label in items:
        if kind == "tick":
            out += '<line class="tick" x1="%d" x2="%d" y1="65" y2="75" stroke-width="1"/>\n' % (x + 12, x + 12)
            x += 20
        elif kind == "dash":
            out += '<line class="tick" x1="%d" x2="%d" y1="70" y2="70" stroke-width="1.5" stroke-dasharray="6 5"/>\n' % (x, x + 24)
            x += 32
        else:
            out += '<line class="%s" x1="%d" x2="%d" y1="70" y2="70" stroke-width="2" stroke-linecap="round"/>\n' % (kind, x, x + 24)
            x += 32
        out += text(x, 74.5, label, "ink", 13)
        x += int(len(label) * 7.4) + 40
    return out


def dot(x, y, cls):
    return '<circle class="%s ring" cx="%.1f" cy="%.1f" r="5" stroke-width="2"/>\n' % (cls, x, y)


def line(points, cls, px, py):
    return ('<polyline class="%s" fill="none" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" points="%s"/>\n'
            % (cls, " ".join("%.1f,%.1f" % (px(t), py(v)) for (t, v) in points)))


def area(points, px, py, bottom, opacity):
    return '<polygon class="usefill" opacity="%.2f" points="%.1f,%d %s %.1f,%d"/>\n' % (
        opacity, px(points[0][0]), bottom, " ".join("%.1f,%.1f" % (px(t), py(v)) for (t, v) in points),
        px(points[-1][0]), bottom)


def normal_zone_chart(log):
    managed_kb, used, free, drops, zone = None, [], [], [], None
    t_from, t_to = secs(GAME_FROM), secs(GAME_TO)
    for row in open(log):
        if row.startswith("Node "):
            zone = row.split()[-1]
        m = MANAGED.match(row)
        if m and zone == "Normal" and managed_kb is None:
            managed_kb = int(m.group(1)) * 4
        m = NFREE.match(row)
        if m and t_from <= secs(m.group(1)) <= t_to:
            t, nf = secs(m.group(1)), int(m.group(2))
            used.append((t, (managed_kb - nf) / GIB))
            free.append((t, nf / GIB))
            if " drop(" in row:
                drops.append(t)
    zone_gb = managed_kb / GIB
    old_gb = (managed_kb - EXTRA_BLOCKS * BLOCK_KB) / GIB          # the Normal zone without the move
    width, height = 1000, 440
    left, right, top, bottom = 70, 968, 112, 360
    t0, t1 = used[0][0], used[-1][0]

    out = text(32, 42, "8.3 vs 8.1: GPU-usable RAM (+%.1f GB)" % (zone_gb - old_gb), "ink", 19, weight=600)
    out += legend([("use", "Normal in use"), ("cache", "Normal free"), ("tick", "cache drop"),
                   ("dash", "8.1 limit (%.1f GB)" % old_gb)])
    out, px, py = frame(out, left, right, top, bottom, t0, t1, 16, 4,
                        "%.1f GB total RAM" % (TOTAL_BLOCKS * BLOCK_KB / GIB), "drops", drops)
    out += area([(t0, zone_gb), (t1, zone_gb)], px, py, bottom, 0.07)
    out += area(used, px, py, bottom, 0.10)
    y = py(zone_gb)
    out += '<line class="use" x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke-width="2"/>\n' % (left, right, y, y)
    out += text(right - 16, y - 12, "8.2/8.3: %.1f GB (+%.1f GB)" % (zone_gb, zone_gb - old_gb), "ink", 13, "end", 600)
    y = py(old_gb)
    out += '<line class="tick" x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke-width="1.5" stroke-dasharray="6 5"/>\n' % (left, right, y, y)
    out += text(right - 16, y + 34, "8.1: %.1f GB" % old_gb, "ink2", 13, "end")
    out += line(free, "cache", px, py)
    out += line(used, "use", px, py)
    peak_t, peak_gb = max(used, key=lambda p: p[1])
    x, y = px(peak_t), py(peak_gb)
    out += dot(x, y, "usefill")
    out += text(x + 12, y + 24, "peak: %.1f GB" % peak_gb, "ink", 13, "start", 600)
    label = ("8.3 vs 8.1: the Normal zone, the RAM the GPU can use, is %.1f GB instead of %.1f GB."
             " Normal in use and free in one game session, peak %.1f GB." % (zone_gb, old_gb, peak_gb))
    return svg_page(width, height, label, out)


def restore_chart(log):
    t_from = secs(RESTORE_FROM)
    normal, parked = RESTORE_START_NORMAL, 0
    states, events = [], []
    for row in open(log):
        m = STARTED.match(row) or CLOSED.match(row) or OFFLINE.match(row)
        if not m or not row.startswith("12-07") or secs(m.group(1)) < t_from:
            continue
        t = secs(m.group(1))
        if m.re is STARTED:
            normal += int(m.group(2)) + int(m.group(3))
            parked = int(m.group(4))
            if int(m.group(2)) + int(m.group(3)):
                events.append((t, "started", normal))
        elif m.re is CLOSED:
            normal -= int(m.group(2))
            events.append((t, "closed", int(m.group(2))))
        else:
            parked = int(m.group(2))
        states.append((t, normal, parked))
    gb = BLOCK_KB / GIB
    pool = MOVABLE_POOL_BLOCKS * gb

    def steps(value):
        pts, last = [], None
        for st in states:
            if last is not None:
                pts.append((st[0], last))
            last = value(st)
            pts.append((st[0], last))
        return pts

    movable = steps(lambda st: (MOVABLE_POOL_BLOCKS - st[1]) * gb)
    parked_pts = steps(lambda st: st[2] * gb)
    stuck_gb = (MOVABLE_POOL_BLOCKS - EXTRA_BLOCKS + V82_BACK) * gb
    width, height = 1000, 440
    left, right, top, bottom = 70, 968, 112, 360
    t0, t1 = states[0][0], states[-1][0]

    out = text(32, 42, "8.3 vs 8.2: Movable RAM restore after exit", "ink", 19, weight=600)
    out += legend([("use", "Movable RAM"), ("cache", "parked"), ("dash", "8.2 stuck (%.2f GB)" % stuck_gb)])
    out, px, py = frame(out, left, right, top, bottom, t0, t1, pool, 1,
                        "%.1f GB Movable pool" % pool, "events", [t for (t, _, _) in events])
    out += area(movable, px, py, bottom, 0.10)
    y = py(stuck_gb)
    out += '<line class="tick" x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke-width="1.5" stroke-dasharray="6 5"/>\n' % (left, right, y, y)
    out += text(left + 16, y - 10, "8.2: %.2f GB (0 parked)" % stuck_gb, "ink2", 13)
    out += line(parked_pts, "cache", px, py)
    out += line(movable, "use", px, py)

    top_parked = max(st[2] for st in states)
    t_parked = next(st[0] for st in states if st[2] == top_parked)
    x, y = px(t_parked), py(top_parked * gb)
    out += dot(x, y, "cachefill")
    out += text(x, y - 14, "%d parked (%.1f GB)" % (top_parked, top_parked * gb), "ink", 13, "middle", 600)
    for (t, kind, n) in events:
        if kind == "closed":
            x, y = px(t), py((MOVABLE_POOL_BLOCKS - next(st[1] for st in states if st[0] == t)) * gb)
            out += dot(x, y, "usefill")
            out += text(x - 12, y + 28, "%d/%d restored (+%ds)" % (n, EXTRA_BLOCKS, t - secs(CLOSED_AT)),
                        "ink", 13, "end", 600)
    first = events[0]
    out += text(px(first[0]) + 12, py((MOVABLE_POOL_BLOCKS - first[2]) * gb) + 22,
                "8.3 running: %.1f GB in Normal" % (first[2] * gb), "ink2", 13)
    out += text(px(events[-1][0]) - 10, bottom - 12, "next start", "ink2", 13, "end")
    label = ("8.3 vs 8.2: Movable RAM and parked RAM over one morning. %d of %d blocks went back to Movable"
             " after DroidDeck was closed; with 8.2 the Movable zone stayed at %.2f GB." % (
                 events[1][2] if len(events) > 1 else 0, EXTRA_BLOCKS, stuck_gb))
    return svg_page(width, height, label, out)


# ---- The runs of section 13 (9.5) ------------------------------------------------------------
# One dot is one run, read from the tables in data/. A row names its runs, so that a chart shows
# exactly the ones the text talks about.
BOTW = ("botw_8gb_1223.txt", "botw_8gb_1224.txt", "botw_8gb_1225.txt")
UNBEATABLE = ("unbeatable_12gb.txt",)
RUNS_95 = "XP_5 XP_6 XP_7 XP_8 XP_9 XP_10 XP_11 XP_12 XP_13"
SAME_NIGHT = [("No script", "N_17 N_18 N_19 N_20 N_21 N_22 N_23r N_24"), ("9.4", "P94_10 P94_11 P94_12 P94_13 P94_14 P94_15 P94_16 P94_17"), ("9.5 (default)", RUNS_95)]
UNBEATABLE_ROWS = [("No script", "V0_1 V0_2 V0_3 V0_4 V0_6 V0_7 V0_8"), ("9.5 (default)", "VP_2 VP_3 VP_5 VP_6 VP_7 VP_8 VP_9")]
TURN_ROWS = [
    ("No script", "N N100"), ("9.4", "P94"), ("9.5 before HOLD_CACHE", "D R K98 F100 H101"),
    ("the same with MGLRU=on", "M AGE Klru G101"), ("cache held 15 s at a time", "G T"),
    ("the same with MGLRU=on", "TM"), ("held until the turn, first tries", "X XW"), ("9.5 (default)", "XP"), ("the same with MGLRU=on", "MW Y W"),
    ("other settings", "A00 A01 A10 B C CK E J K MO PP Q S XO")]
MOMENT = "botw_moment_1225.txt"
TRIED = [       # name, runs, where the label goes (dx, dy, anchor)
    ("No script", "N_17 N_18 N_19 N_20 N_21 N_22 N_23r N_24", (14, 5, "start")), ("9.4", "P94_10 P94_11 P94_12 P94_13 P94_14 P94_15 P94_16 P94_17", (14, 5, "start")), ("9.5 (default)", RUNS_95, (14, 5, "start")),
    ("9.5 with MGLRU=on", "MW_1 MW_2 MW_3", (-6, -15, "start")),
    ("zram with lz4", "Ulz4_1", (-12, 5, "end")), ("zram with zstd", "Uzstd_1", (0, -14, "middle")), ("8 GB of zram", "Ulzo8_1", (13, 5, "start")),
    ("8 GB of zram with zstd", "Uzstd8_1", (0, -14, "middle")), ("swap file on the storage", "Khyb_1", (-12, 5, "end")), ("swappiness 200", "S_1 S_1r", (0, -15, "middle"))]


def label_on(x, y, content, cls="ink", size=13, anchor="start", weight=None):
    """Text with a rim in the colour of the page, for labels that may lie on a line of the grid"""
    return text(x, y, content, cls + " halo", size, anchor, weight)


def run_table(names):
    """-> {run: {column: value}}, from the lines "run  hh:mm:ss  numbers..." under a header line"""
    runs = {}
    for name in names:
        head = []
        for row in open(os.path.join(HERE, "data", name)):
            cells = row.split()
            if cells[:1] == ["run"]:
                head = cells
            elif len(cells) == len(head) and len(cells) > 3 and re.match(r"\d\d:\d\d:\d\d$", cells[1]):
                runs[cells[0]] = {k: (None if v == "-" else float(v)) for k, v in zip(head[2:], cells[2:])}
    return runs


def strip(rows, key, left, right, top, gap, lo, hi, step, unit, early=None, strong="9.5 (default)"):
    """Rows of dots on one scale. rows: (name, [run, ...]). The line is the average."""
    def px(v):
        return left + (v - lo) / float(hi - lo) * (right - left)

    out, bottom = "", top + gap * len(rows) - 8
    v = lo
    while v <= hi + 1e-9:
        out += '<line class="grid" x1="%.1f" x2="%.1f" y1="%d" y2="%d" stroke-width="1"/>\n' % (px(v), px(v), top - 14, bottom)
        out += text(px(v), bottom + 20, "%g%s" % (v, unit if v == hi else ""), "ink2", 13, "middle")
        v += step
    for i, (name, runs) in enumerate(rows):
        y = top + gap * i + 8
        cls = "usefill" if name == strong or early is not None else "quiet"
        values = [r[key] for r in runs]
        if early is None:
            mean = sum(values) / len(values)
            out += '<line class="tick" x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" stroke-width="2"/>\n' % (px(mean), px(mean), y - 13, y + 13)
        placed = []
        for r in sorted(runs, key=lambda r: r[key]):
            c, x = "cachefill" if early is not None and r["adj"] == 50 else cls, px(r[key])
            dy = next(d for d in (0, -9, 9, -18, 18, 27) if early is None or all(abs(x - a) > 8 or d != b for a, b in placed))
            placed.append((x, dy))
            out += '<circle class="%s ring" cx="%.1f" cy="%.1f" r="6" stroke-width="1.5"/>\n' % (c, x, y + dy)
    return out, px


def runs_chart(rows, tables, title, scales, label):
    """Two panels, stall and the RAM that could still be taken away, a dot for each run."""
    runs = run_table(tables)
    rows = [(n, [runs[r] for r in l.split()]) for n, l in rows]
    gap, top = 50, 122
    width, height = 1000, top + gap * len(rows) + 46
    out = text(32, 42, title, "ink", 19, weight=600)
    for (name, l) in rows:
        out += text(112, top + gap * [n for n, _ in rows].index(name) + 13, name, "ink", 14, "end", 600 if name.endswith("(default)") else None)
    for key, head, left, right, scale in (("total", "Stall, less is better", 136, 490, scales[0]), ("taken", "RAM that could still be taken away, more is better", 600, 930, scales[1])):
        out += text(left, top - 32, head, "ink", 13)
        o, px = strip(rows, key, left, right, top, gap, *scale)
        out += o
        for i, (name, l) in enumerate(rows):
            mean = sum(r[key] for r in l) / len(l)
            out += label_on(px(mean), top + gap * i - 9, ("%.1f s" if key == "total" else "%.0f MB") % mean, "ink", 12, "middle", 600)
    return svg_page(width, height, label, out)


def turn_chart():
    """What was available when the low memory killer got to the home screen, run by run."""
    runs = run_table(BOTW)
    rows = []
    for name, groups in TURN_ROWS:
        hits = [r for n, r in runs.items() if n.rsplit("_", 1)[0] in groups.split() and r["turn"] and n != "G_1"]
        rows.append((name, hits))
    gap, top, left, right = 46, 106, 236, 950
    width, height = 1000, top + gap * len(rows) + 66
    n = sum(len(l) for _, l in rows)
    out = text(32, 42, "RAM available when the low memory killer gets to the home screen", "ink", 19, weight=600)
    o, px = strip(rows, "turn", left, right, top, gap, 100, 550, 50, " MB", early=True)
    out += '<rect class="cachefill" opacity="0.12" x="%d" y="%d" width="%.1f" height="%d"/>\n' % (left, top - 14, px(200) - left, gap * len(rows) + 6)
    out += o
    out += '<line class="cache" x1="%.1f" x2="%.1f" y1="%d" y2="%d" stroke-width="2" stroke-dasharray="6 5"/>\n' % (px(200), px(200), top - 14, top + gap * len(rows) - 8)
    out += text(px(200) - 8, top - 22, "game closed early", "ink", 13, "end") + text(px(200) + 8, top - 22, "game stays open, further right is safer", "ink", 13)
    out += text(right, top + gap * len(rows) + 36, "RAM available at that moment, more is better", "ink2", 13, "end")
    for i, (name, l) in enumerate(rows):
        out += text(left - 14, top + gap * i + 13, name, "ink", 14, "end", 600 if name.endswith("(default)") else None)
    return svg_page(width, height, "MB available at the launcher's turn in %d runs. Every run with 200 MB or less was closed early, all others were not." % n, out)


def moment_chart():
    """Free memory and stall of three runs, second by second."""
    series, name = [], None
    for row in open(os.path.join(HERE, "data", MOMENT)):
        head = re.match(r"(.+) \((\S+)\)$", row.strip())
        point = re.match(r"\s*(\d+) free\s+(\d+) cache\s+(\d+) stall\s+(\d+)", row)
        if point:
            series[-1][1].append(tuple(int(x) for x in point.groups()))
        elif head:
            series.append((head.group(1), []))
    end, left, right = 100, 70, 850
    width, height = 1000, 536
    look = {"No script": ("tick", "ink2"), "9.4": ("cache", "ink"), "9.5": ("use", "ink")}
    out = text(32, 42, "The moment the game asks for 4 GB", "ink", 19, weight=600)

    def px(t):
        return left + t / float(end) * (right - left)
    for col, top, bottom, hi, step, unit, head, nudge in (
            (1, 92, 262, 5000, 1000, "GB", "Free memory", {"No script": 0, "9.4": -16, "9.5": 0}),
            (3, 320, 480, 5000, 1000, "s", "Everything stood still, added up", {})):
        def py(v, top=top, bottom=bottom, hi=hi):
            return bottom - v / float(hi) * (bottom - top)
        out += text(left, top - 16, head, "ink", 13)
        for v in range(step, hi + 1, step):
            out += '<line class="grid" x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke-width="1"/>\n' % (left, right, py(v), py(v))
            out += text(left - 10, py(v) + 4.5, "%d%s" % (v // 1000, " " + unit if v == hi else ""), "ink2", 13, "end")
        out += text(left - 10, bottom + 4.5, "0", "ink2", 13, "end")
        out += '<line class="axis" x1="%d" x2="%d" y1="%d" y2="%d" stroke-width="1"/>\n' % (left, right, bottom, bottom)
        last = []
        for name, points in series:
            pts = [(p[0], p[col] * (1000 / 1024.0 if col == 1 else 1)) for p in points if p[0] <= end]
            out += line(pts, look[name][0], px, py)
            last.append((py(pts[-1][1]), name, pts[-1][1]))
        if col == 3:
            for y, name, v in last:
                out += text(right + 12, y + 4.5, name, "ink", 13)
                out += text(980, y + 4.5, "%.1f s" % (v / 1000.0), "ink", 13, "end", 600)
    for t in range(0, end + 1, 20):
        out += text(px(t), 501, "%d" % t, "ink2", 13, "middle")
    out += text(right, 521, "seconds after Eden was opened", "ink2", 12, "end")
    x = 560
    for name, _ in series:
        out += '<line class="%s" x1="%d" x2="%d" y1="72" y2="72" stroke-width="2" stroke-linecap="round"/>\n' % (look[name][0], x, x + 24)
        out += text(x + 32, 76.5, name + (" (default)" if name == "9.5" else ""), "ink", 13)
        x += 56 + int(len(name) * 7.4)
    return svg_page(width, height, "Free memory and stall while Breath of the Wild starts, without the script, with 9.4 and with 9.5.", out)


def gain_chart():
    """The averages as bars, for the README: what 9.5 is good for."""
    botw, unb = run_table(BOTW), run_table(UNBEATABLE)
    games = [("Breath of the Wild on 8 GB", botw, SAME_NIGHT), ("UNBEATABLE on 12 GB", unb, UNBEATABLE_ROWS)]
    width, left, bar, gap = 1000, 128, 24, 34
    cols = (("total", "Time everything stood still, less is better", left, 300.0, 4.5), ("taken", "Extra RAM before the game was closed, more is better", 580, 260.0, 4200.0))
    out = text(32, 42, "What 9.5 changes in two heavy games", "ink", 19, weight=600)
    for key, head, x0, span, top in cols:
        out += text(x0, 78, head, "ink", 13)
    y = 112
    for game, runs, rows in games:
        out += text(32, y, game, "ink", 14, weight=600)
        y += 16
        first = {}
        for name, l in rows:
            strong = name.endswith("(default)")
            label = "9.5" if strong else name
            out += text(left - 14, y + 17, label, "ink", 14, "end", 600 if strong else None)
            for key, head, x0, span, top in cols:
                values = [runs[r][key] for r in l.split()]
                mean = sum(values) / len(values)
                first.setdefault(key, mean)
                w = mean / top * span
                out += '<path class="%s" d="M%d %d h%.1f a4 4 0 0 1 4 4 v%d a4 4 0 0 1 -4 4 h-%.1f z"/>\n' % ("usefill" if strong else "quiet", x0, y, w - 4, bar - 8, w - 4)
                shown = "%.1f s" % mean if key == "total" else "%.1f GB" % (mean / 1024.0)
                out += text(x0 + w + 10, y + 17, shown, "ink", 14, weight=600)
                if strong:
                    more = "%.0f %% less" % (100 - 100 * mean / first[key]) if key == "total" else "%.0f MB more" % (round((mean - first[key]) / 10.0) * 10)
                    out += text(x0 + w + 10 + (46 if key == "total" else 62), y + 17, more, "usefill", 14, weight=600)
            y += gap
        y += 26
    return svg_page(width, y - 16, "Averages of all runs. With 9.5 everything stood still for less time, and more RAM could be used before Android closed the game.", out)


def tried_chart():
    """Stall against room, the average of every setting."""
    runs = run_table(BOTW)
    left, right, top, bottom = 90, 950, 86, 416
    width, height = 1000, 476

    def px(v):
        return left + (v - 1) / 7.5 * (right - left)

    def py(v):
        return bottom - (v - 2000) / 1500.0 * (bottom - top)
    out = text(32, 42, "What was tried on 8 GB", "ink", 19, weight=600)
    for v in range(2000, 3501, 500):
        out += '<line class="grid" x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke-width="1"/>\n' % (left, right, py(v), py(v))
        out += text(left - 10, py(v) + 4.5, "%d" % v, "ink2", 13, "end")
    out += text(left, top - 14, "MB that could still be taken away, more is better", "ink", 13)
    for v in range(1, 9):
        out += text(px(v), bottom + 22, "%d s" % v, "ink2", 13, "middle")
    out += text(right, bottom + 44, "stall, less is better", "ink2", 13, "end")
    out += '<line class="axis" x1="%d" x2="%d" y1="%d" y2="%d" stroke-width="1"/>\n' % (left, right, bottom, bottom)
    for name, l, (dx, dy, anchor) in TRIED:
        rs = [runs[r] for r in l.split()]
        x, y = px(sum(r["total"] for r in rs) / len(rs)), py(sum(r["taken"] for r in rs) / len(rs))
        if len(rs) == 1:
            out += '<circle class="tick" fill="none" cx="%.1f" cy="%.1f" r="6" stroke-width="2"/>\n' % (x, y)
        else:
            out += '<circle class="%s ring" cx="%.1f" cy="%.1f" r="8" stroke-width="2"/>\n' % ("usefill" if name == "9.5 (default)" else "quiet", x, y)
        out += label_on(x + dx, y + dy, name, "ink", 13, anchor, 600 if name == "9.5 (default)" else None)
    return svg_page(width, height, "Stall and room of every setting that was tried in Breath of the Wild.", out)


def main():
    if not os.path.isdir(OUT):
        os.makedirs(OUT)
    charts = [("loading_screen", loading_screen_chart())]
    for log, name, title in SESSIONS:
        charts.append((name, session_chart(os.path.join(HERE, "data", log), title)))
    charts.append(("normal_zone_v82", normal_zone_chart(os.path.join(HERE, "data", GAME_LOG))))
    charts.append(("restore_v83", restore_chart(os.path.join(HERE, "data", RESTORE_LOG))))
    charts.append(("runs_v95", runs_chart(SAME_NIGHT, BOTW, "Breath of the Wild on 8 GB",
                                          ((0, 5, 1, " s"), (1500, 3500, 500, " MB")),
                                          "Stall and room of every run, without the script, with 9.4 and with 9.5.")))
    charts.append(("gain_v95", gain_chart()))
    charts.append(("moment_v95", moment_chart()))
    charts.append(("turn_v95", turn_chart()))
    charts.append(("tried_v95", tried_chart()))
    charts.append(("unbeatable_v95", runs_chart(UNBEATABLE_ROWS, UNBEATABLE, "UNBEATABLE on 12 GB",
                                                ((0, 4, 1, " s"), (2500, 4500, 500, " MB")),
                                                "Stall and room of every run of UNBEATABLE, without the script and with 9.5.")))
    for name, svg in charts:
        with open(os.path.join(OUT, name + ".svg"), "w", newline="\n") as f:
            f.write(svg)
        print("wrote research/charts/%s.svg" % name)


if __name__ == "__main__":
    main()
