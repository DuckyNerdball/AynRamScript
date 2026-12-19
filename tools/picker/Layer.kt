// The menu without a window, for firmware where Android refuses every window type to a
// process started with app_process (Android 15 and later: "Unknown pid", as the process is not
// one the activity manager started). The same views as in the window are drawn by hand onto a
// SurfaceFlinger layer of their own, on the main display's layer stack, above everything else.
// Nothing here goes through the window manager:
//   the controller  read from /dev/input and grabbed (EVIOCGRAB), so its buttons reach only
//                   the menu; the buttons are named by the same key layout file (.kl) Android
//                   uses for that controller
//   the touch screen  through a gesture monitor of the input manager (as the system UI uses for
//                   its gestures), which hands over touches in display coordinates; a touch is
//                   taken from the app below as it starts
// Closing the files gives the controller back. When the process ends, Android removes the
// layer and the monitor by itself.
// A view that is in no window keeps what it posts (a click after a touch, the next frame of a
// tick box's animation) in a queue of its own that nothing runs. Those queues are handed to the
// main thread after every touch, key and frame. Touch mode is kept here too: a touch hides the
// focus, and the next d-pad press brings it back where it was, as in a window.

import android.content.Context
import android.graphics.PixelFormat
import android.graphics.Point
import android.graphics.Paint
import android.graphics.PorterDuff
import android.graphics.Rect
import android.graphics.RectF
import android.os.Binder
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock
import android.view.Display
import android.view.InputChannel
import android.view.InputEvent
import android.view.InputEventReceiver
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.Surface
import android.view.SurfaceControl
import android.view.View
import android.view.ViewGroup
import java.io.File
import java.io.FileDescriptor
import java.io.FileInputStream

class Layer(private val root: View, private val focusColor: Int, private val note: (String) -> Unit,
            private val used: () -> Unit, private val refocus: () -> Unit,
            private val afterInput: (MotionEvent?) -> Unit) {
    private val ui = Handler(Looper.getMainLooper())
    private var sc: SurfaceControl? = null
    private var surface: Surface? = null
    private var w = 0
    private var h = 0
    private var hardware = true
    private val pads = ArrayList<FileInputStream>()
    private var monitor: Any? = null
    private var receiver: InputEventReceiver? = null
    @Volatile private var closed = false
    private var busyUntil = 0L
    private var pilferNoted = false

    // a controller: its device file and how its buttons and its d-pad are named
    private class Pad(val path: String, val name: String, val keys: Map<Int, Int>, val hatX: Int, val hatY: Int,
                      val stickX: Int, val stickY: Int, val ranges: Map<Int, IntArray>)

    // Puts the layer up and starts reading. False if the layer could not be made, or if there
    // is neither a controller nor a touch screen to answer with.
    fun show(sys: Context): Boolean {
        var stack = 0
        try {
            val dm = sys.getSystemService(android.hardware.display.DisplayManager::class.java)
            val d = dm.getDisplay(Display.DEFAULT_DISPLAY)
            val p = Point()
            d.getRealSize(p)
            w = p.x
            h = p.y
            try {
                val dic = Class.forName("android.view.DisplayInfo")
                val di = dic.getConstructor().newInstance()
                Display::class.java.getMethod("getDisplayInfo", dic).invoke(d, di)
                stack = dic.getField("layerStack").getInt(di)
            } catch (t: Throwable) {
                note("layer stack: $t, using 0")
            }
        } catch (t: Throwable) {
            note("layer: no display size: $t")
            return false
        }
        try {
            val b = try {
                val ss = Class.forName("android.view.SurfaceSession")
                SurfaceControl.Builder::class.java.getConstructor(ss).newInstance(ss.getConstructor().newInstance())
            } catch (t: Throwable) {
                SurfaceControl.Builder()
            }
            val made = b.setName("AynRamScript menu").setBufferSize(w, h).setFormat(PixelFormat.TRANSLUCENT).build()
            val tr = SurfaceControl.Transaction()
            SurfaceControl.Transaction::class.java.getMethod("setLayerStack", SurfaceControl::class.java,
                Int::class.javaPrimitiveType).invoke(tr, made, stack)
            tr.setLayer(made, 0x40000000)       // above the windows, as the boot animation is
            tr.setAlpha(made, 0f)               // faded in over the first frames, as the window is
            tr.setVisibility(made, true)
            tr.apply()
            sc = made
            surface = Surface(made)
            note("layer ${w}x$h on layer stack $stack")
        } catch (t: Throwable) {
            note("layer: could not be made: ${t.cause ?: t}")
            close()
            return false
        }
        val padCount = startPads()
        val touch = startTouch()
        if (padCount == 0 && !touch) {
            note("layer: no controller and no touch screen to answer with")
            close()
            return false
        }
        busyUntil = SystemClock.uptimeMillis() + 1500
        ui.post(frame)
        return true
    }

    // ---- what the views posted
    private val runQueue = try {
        View::class.java.getDeclaredField("mRunQueue").apply { isAccessible = true }
    } catch (t: Throwable) {
        note("layer: no run queue ($t), clicks by touch and animations may not work")
        null
    }
    private var runQueueExecute: java.lang.reflect.Method? = null
    private var runQueueNoted = false

    private fun drain(v: View) {
        val f = runQueue ?: return
        try {
            val q = f.get(v)
            if (q != null) {
                val m = runQueueExecute ?: q.javaClass.getMethod("executeActions", Handler::class.java).also { runQueueExecute = it }
                m.invoke(q, ui)
            }
        } catch (t: Throwable) {
            if (!runQueueNoted) { runQueueNoted = true; note("layer: run queue: ${t.cause ?: t}") }
            return
        }
        if (v is ViewGroup) for (i in 0 until v.childCount) drain(v.getChildAt(i))
    }

    // ---- touch mode
    private var touchMode = false
    private var lastFocus: View? = null
    private var swallow = 0

    private fun enterTouchMode() {
        if (touchMode) return
        touchMode = true
        val f = root.findFocus() ?: return
        lastFocus = f
        try {
            View::class.java.getDeclaredMethod("clearFocusInternal", View::class.java,
                Boolean::class.javaPrimitiveType, Boolean::class.javaPrimitiveType).apply { isAccessible = true }
                .invoke(f, null, true, false)
        } catch (t: Throwable) {
            note("layer: focus stays in touch mode (${t.cause ?: t})")
        }
    }

    fun close() {
        if (closed) return
        closed = true
        ui.removeCallbacks(frame)
        ui.removeCallbacks(repeat)
        for (p in pads) try { p.close() } catch (t: Throwable) { }
        try { receiver?.dispose() } catch (t: Throwable) { }
        try { monitor?.let { it.javaClass.getMethod("dispose").invoke(it) } } catch (t: Throwable) { }
        try {
            sc?.let {
                val tr = SurfaceControl.Transaction()
                tr.setVisibility(it, false)
                tr.apply()
                it.release()
            }
        } catch (t: Throwable) { }
        try { surface?.release() } catch (t: Throwable) { }
    }

    // ---- drawing: about 60 frames a second for 1.5 s after a touch or a key (scrolling,
    // pressed states), else 4 a second (icons that come in)
    private val frame = object : Runnable {
        override fun run() {
            if (closed) return
            draw()
            ui.postDelayed(this, if (SystemClock.uptimeMillis() < busyUntil) 16L else 250L)
        }
    }

    private fun busy() {
        val idle = SystemClock.uptimeMillis() >= busyUntil
        busyUntil = SystemClock.uptimeMillis() + 1500
        if (idle) {
            ui.removeCallbacks(frame)
            ui.post(frame)
        }
    }

    private var shownAt = 0L

    private fun draw() {
        drain(root)
        if (root.isLayoutRequested || root.width != w || root.height != h) {
            root.measure(View.MeasureSpec.makeMeasureSpec(w, View.MeasureSpec.EXACTLY),
                View.MeasureSpec.makeMeasureSpec(h, View.MeasureSpec.EXACTLY))
            root.layout(0, 0, w, h)
        }
        val s = surface ?: return
        val c = try {
            if (hardware) s.lockHardwareCanvas() else s.lockCanvas(null)
        } catch (t: Throwable) {
            if (!hardware) { note("layer: no canvas: $t"); return }
            note("layer: drawing without the GPU ($t)")
            hardware = false
            return
        }
        try {
            c.drawColor(0, PorterDuff.Mode.CLEAR)
            // A tick box or a switch changes at once: their animations are made for a window
            // and only came to their end with the next key.
            root.jumpDrawablesToCurrentState()
            root.draw(c)
            focusMark(c)
        } catch (t: Throwable) {
            if (hardware) {
                note("layer: drawing without the GPU ($t)")
                hardware = false
            } else {
                note("layer: draw: $t")
            }
        } finally {
            s.unlockCanvasAndPost(c)
        }
        // the fade in, 150 ms from the first frame
        val now = SystemClock.uptimeMillis()
        if (shownAt == 0L) shownAt = now
        val a = ((now - shownAt) / 150f).coerceIn(0f, 1f)
        if (shownAt > 0L && (a < 1f || now - shownAt < 200)) {
            try { sc?.let { SurfaceControl.Transaction().setAlpha(it, a).apply() } } catch (t: Throwable) { }
            if (a < 1f) busy()
        }
    }

    // A view whose background has no focused state (a switch) is marked by Android only in a
    // window, so on the layer the mark is drawn here: the same tint the rows use. Rows and
    // buttons mark themselves.
    private val markPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val markRect = Rect()
    private fun focusMark(c: android.graphics.Canvas) {
        if (touchMode) return
        val f = root.findFocus() ?: return
        val bg = f.background
        if (bg != null && bg.isStateful && (android.os.Build.VERSION.SDK_INT < 31 || bg.hasFocusStateSpecified())) return
        f.getDrawingRect(markRect)
        (root as? ViewGroup)?.offsetDescendantRectToMyCoords(f, markRect) ?: return
        markPaint.color = focusColor
        val r = 6 * root.resources.displayMetrics.density
        c.drawRoundRect(RectF(markRect), r, r, markPaint)
    }

    // ---- the controller
    private fun startPads(): Int {
        val all = try { File("/proc/bus/input/devices").readText() } catch (t: Throwable) {
            note("controller: ${t}")
            return 0
        }
        for (blk in all.split("\n\n")) {
            var name = ""; var ev: String? = null; var key = ""
            var vendor = "0000"; var product = "0000"; var version = "0000"
            for (l in blk.split("\n")) {
                when {
                    l.startsWith("N: Name=") -> name = l.substring(8).trim('"')
                    l.startsWith("H: Handlers=") -> l.substring(12).split(" ").firstOrNull { it.startsWith("event") }?.let { ev = it }
                    l.startsWith("B: KEY=") -> key = l.substring(7)
                    l.startsWith("I: ") -> for (part in l.substring(3).split(" ")) {
                        val kv = part.split("=")
                        if (kv.size == 2) when (kv[0]) {
                            "Vendor" -> vendor = kv[1]; "Product" -> product = kv[1]; "Version" -> version = kv[1]
                        }
                    }
                }
            }
            val e = ev ?: continue
            if (!bit(key, 304)) continue               // BTN_SOUTH (A): a controller
            val pad = layout("/dev/input/$e", name, vendor, product, version)
            try {
                val input = FileInputStream(pad.path)
                val grab = grab(input.fd)
                pads.add(input)
                note("controller $name (${pad.path}), ${pad.keys.size} buttons named, stick " +
                    (if (pad.ranges[pad.stickX] != null && pad.ranges[pad.stickY] != null) "read" else "not read") + ", grabbed: $grab")
                Thread { readPad(input, pad) }.apply { isDaemon = true }.start()
            } catch (t: Throwable) {
                note("controller $name (${pad.path}): $t")
            }
        }
        return pads.size
    }

    // The key layout file Android uses for this controller, looked for the way Android looks
    // for it, and Generic.kl when there is none.
    private fun layout(path: String, name: String, vendor: String, product: String, version: String): Pad {
        val dirs = listOf("/product/usr/keylayout", "/odm/usr/keylayout", "/vendor/usr/keylayout",
            "/system/usr/keylayout", "/data/system/devices/keylayout")
        val names = ArrayList<String>()
        if (vendor != "0000" || product != "0000") {
            if (version != "0000") names.add("Vendor_${vendor}_Product_${product}_Version_$version.kl")
            names.add("Vendor_${vendor}_Product_$product.kl")
        }
        names.add(name.map { if (it.isLetterOrDigit() || it == '-' || it == '_') it else '_' }.joinToString("") + ".kl")
        names.add("Generic.kl")
        var file: File? = null
        loop@ for (n in names) for (d in dirs) {
            val f = File(d, n)
            if (f.canRead()) { file = f; break@loop }
        }
        val keys = HashMap<Int, Int>()
        var stickX = 0x00
        var stickY = 0x01
        var hatX = 0x10
        var hatY = 0x11
        try {
            file?.forEachLine { line ->
                val t = line.substringBefore('#').trim().split(" ", "\t").filter { it.isNotEmpty() }
                if (t.size >= 3 && t[0] == "key" && t[1] != "usage") {
                    val code = try { Integer.decode(t[1]) } catch (e: Throwable) { return@forEachLine }
                    var kc = KeyEvent.keyCodeFromString(t[2])
                    if (kc <= 0) kc = try { KeyEvent::class.java.getField("KEYCODE_" + t[2]).getInt(null) } catch (e: Throwable) { 0 }
                    if (kc > 0) keys[code] = kc
                } else if (t.size >= 3 && t[0] == "axis") {
                    val code = try { Integer.decode(t[1]) } catch (e: Throwable) { return@forEachLine }
                    if (t[2] == "HAT_X") hatX = code
                    if (t[2] == "HAT_Y") hatY = code
                    if (t[2] == "X") stickX = code
                    if (t[2] == "Y") stickY = code
                }
            }
        } catch (t: Throwable) {
            note("controller layout ${file?.path}: $t")
        }
        // what Generic.kl says for the usual buttons, where the file says nothing
        val generic = mapOf(304 to KeyEvent.KEYCODE_BUTTON_A, 305 to KeyEvent.KEYCODE_BUTTON_B,
            307 to KeyEvent.KEYCODE_BUTTON_X, 308 to KeyEvent.KEYCODE_BUTTON_Y, 314 to KeyEvent.KEYCODE_BUTTON_SELECT,
            315 to KeyEvent.KEYCODE_BUTTON_START, 158 to KeyEvent.KEYCODE_BACK,
            544 to KeyEvent.KEYCODE_DPAD_UP, 545 to KeyEvent.KEYCODE_DPAD_DOWN,
            546 to KeyEvent.KEYCODE_DPAD_LEFT, 547 to KeyEvent.KEYCODE_DPAD_RIGHT)
        val fromFile = keys.size
        for ((code, kc) in generic) if (code !in keys) keys[code] = kc
        note("controller $name: $fromFile buttons named by ${file?.path ?: "no file"}, the others by their usual names")
        return Pad(path, name, keys, hatX, hatY, stickX, stickY, ranges(path))
    }

    // The range of each axis, as getevent shows it: "0000  : value 0, min -32768, max 32767"
    private fun ranges(path: String): Map<Int, IntArray> {
        val out = HashMap<Int, IntArray>()
        try {
            val p = ProcessBuilder("getevent", "-p", path).redirectErrorStream(true).start()
            val text = p.inputStream.bufferedReader().readText()
            p.waitFor()
            val m = java.util.regex.Pattern.compile("([0-9a-fA-F]{4})\\s*:\\s*value\\s+-?\\d+,\\s*min\\s+(-?\\d+),\\s*max\\s+(-?\\d+)").matcher(text)
            while (m.find()) out[Integer.parseInt(m.group(1), 16)] = intArrayOf(Integer.parseInt(m.group(2)), Integer.parseInt(m.group(3)))
        } catch (t: Throwable) {
            note("controller axes: $t")
        }
        return out
    }

    private fun readPad(input: FileInputStream, pad: Pad) {
        val b = ByteArray(24)                           // struct input_event on a 64-bit kernel
        var hx = 0
        var hy = 0
        var sx = 0
        var sy = 0
        val rx = pad.ranges[pad.stickX]
        val ry = pad.ranges[pad.stickY]
        // where the stick is, from -1 to 1: past half way it counts as the d-pad, as Android
        // makes of it for an app
        fun side(value: Int, r: IntArray?): Int {
            if (r == null || r[1] <= r[0]) return 0
            val f = (value - r[0]) * 2f / (r[1] - r[0]) - 1f
            return if (f <= -0.5f) -1 else if (f >= 0.5f) 1 else 0
        }
        fun move(horizontal: Boolean, old: Int, v: Int) {
            val (minus, plus) = if (horizontal) KeyEvent.KEYCODE_DPAD_LEFT to KeyEvent.KEYCODE_DPAD_RIGHT
                else KeyEvent.KEYCODE_DPAD_UP to KeyEvent.KEYCODE_DPAD_DOWN
            if (old != 0) { val k = if (old < 0) minus else plus; ui.post { key(k, false) } }
            if (v != 0) { val k = if (v < 0) minus else plus; ui.post { key(k, true) } }
        }
        try {
            while (!closed) {
                var n = 0
                while (n < 24) {
                    val r = input.read(b, n, 24 - n)
                    if (r < 0) return
                    n += r
                }
                val type = (b[16].toInt() and 0xff) or ((b[17].toInt() and 0xff) shl 8)
                val code = (b[18].toInt() and 0xff) or ((b[19].toInt() and 0xff) shl 8)
                val value = (b[20].toInt() and 0xff) or ((b[21].toInt() and 0xff) shl 8) or
                    ((b[22].toInt() and 0xff) shl 16) or ((b[23].toInt() and 0xff) shl 24)
                if (type == 1 && value != 2) {                         // EV_KEY, no kernel repeats
                    val kc = pad.keys[code] ?: continue
                    ui.post { key(kc, value == 1) }
                } else if (type == 3 && (code == pad.hatX || code == pad.hatY)) {   // EV_ABS, the d-pad
                    val v = if (value < 0) -1 else if (value > 0) 1 else 0
                    val horizontal = code == pad.hatX
                    val old = if (horizontal) hx else hy
                    if (v == old) continue
                    if (horizontal) hx = v else hy = v
                    move(horizontal, old, v)
                } else if (type == 3 && (code == pad.stickX || code == pad.stickY)) {   // the left stick
                    val horizontal = code == pad.stickX
                    val v = side(value, if (horizontal) rx else ry)
                    val old = if (horizontal) sx else sy
                    if (v == old) continue
                    if (horizontal) sx = v else sy = v
                    move(horizontal, old, v)
                }
            }
        } catch (t: Throwable) {
            if (!closed) note("controller ${pad.name}: $t")
        }
    }

    // A button as the menu expects it: A is the confirm key, as Android makes of it for an app.
    // A d-pad direction held down repeats.
    private var held = 0
    private var heldSince = 0L
    private var heldCount = 0
    private val repeat = object : Runnable {
        override fun run() {
            if (closed || held == 0) return
            heldCount++
            send(KeyEvent(heldSince, SystemClock.uptimeMillis(), KeyEvent.ACTION_DOWN, held, heldCount))
            ui.postDelayed(this, 80)
        }
    }

    private fun key(code: Int, down: Boolean) {
        if (closed) return
        val kc = if (code == KeyEvent.KEYCODE_BUTTON_A) KeyEvent.KEYCODE_DPAD_CENTER else code
        val now = SystemClock.uptimeMillis()
        val dpad = kc == KeyEvent.KEYCODE_DPAD_UP || kc == KeyEvent.KEYCODE_DPAD_DOWN ||
            kc == KeyEvent.KEYCODE_DPAD_LEFT || kc == KeyEvent.KEYCODE_DPAD_RIGHT
        // The first d-pad or A press after a touch only brings the focus back, as in a window.
        if (down && touchMode) {
            touchMode = false
            busy()
            if (root.findFocus() == null && (dpad || kc == KeyEvent.KEYCODE_DPAD_CENTER)) {
                val back = lastFocus
                if (back == null || !back.isShown || !back.requestFocus()) refocus()
                swallow = kc
                return
            }
        }
        if (swallow != 0 && kc == swallow) {
            if (!down) swallow = 0
            return
        }
        if (down) {
            if (dpad) {
                held = kc; heldSince = now; heldCount = 0
                ui.removeCallbacks(repeat)
                ui.postDelayed(repeat, 400)
            }
            send(KeyEvent(now, now, KeyEvent.ACTION_DOWN, kc, 0))
        } else {
            if (kc == held) { held = 0; ui.removeCallbacks(repeat) }
            send(KeyEvent(now, now, KeyEvent.ACTION_UP, kc, 0))
        }
    }

    // What a window does with a d-pad press no view takes: it moves the focus to the next view
    // that way. Only the list did this by itself (a scroll view moves within itself).
    private fun send(e: KeyEvent) {
        used()
        busy()
        val taken = try { root.dispatchKeyEvent(e) } catch (t: Throwable) { note("key ${e.keyCode}: $t"); true }
        if (!taken && e.action == KeyEvent.ACTION_DOWN) {
            val direction = when (e.keyCode) {
                KeyEvent.KEYCODE_DPAD_UP -> View.FOCUS_UP
                KeyEvent.KEYCODE_DPAD_DOWN -> View.FOCUS_DOWN
                KeyEvent.KEYCODE_DPAD_LEFT -> View.FOCUS_LEFT
                KeyEvent.KEYCODE_DPAD_RIGHT -> View.FOCUS_RIGHT
                else -> 0
            }
            if (direction != 0) {
                val focused = root.findFocus()
                if (focused == null) {
                    refocus()
                } else {
                    val next = android.view.FocusFinder.getInstance().findNextFocus(root as ViewGroup, focused, direction)
                    next?.requestFocus(direction)
                }
            }
        }
        drain(root)
        afterInput(null)
    }

    // EVIOCGRAB with any non-zero argument grabs; closing the file lets go.
    private fun grab(fd: FileDescriptor): String {
        val eviocgrab = 0x40044590
        val tried = StringBuilder()
        for (cn in arrayOf("android.system.Os", "libcore.io.Libcore")) {
            try {
                var target: Any? = null
                var c: Class<*> = Class.forName(cn)
                if (cn == "libcore.io.Libcore") { target = c.getField("os").get(null); c = target.javaClass }
                for (m in c.methods) {
                    if (m.name != "ioctlInt") continue
                    val p = m.parameterTypes
                    val a = arrayOfNulls<Any>(p.size)
                    a[0] = fd; a[1] = eviocgrab
                    if (p.size == 3) {
                        if (p[2].name.endsWith("Int32Ref") || p[2].name.endsWith("MutableInt"))
                            a[2] = p[2].getConstructor(Int::class.javaPrimitiveType).newInstance(1)
                        else continue
                    }
                    try {
                        m.invoke(target, *a)
                        return "yes"
                    } catch (t: Throwable) {
                        tried.append("${p.size}: ${t.cause ?: t}; ")
                    }
                }
            } catch (t: Throwable) {
                tried.append("$cn: $t; ")
            }
        }
        return "no ($tried)"
    }

    private fun bit(hex: String, n: Int): Boolean {
        val ws = hex.trim().split(" ").filter { it.isNotEmpty() }
        val pos = ws.size - 1 - n / 64
        if (pos < 0) return false
        val v = java.lang.Long.parseUnsignedLong(ws[pos], 16)
        return ((v ushr (n % 64)) and 1L) == 1L
    }

    // ---- the touch screen
    private fun startTouch(): Boolean {
        try {
            val b = Class.forName("android.os.ServiceManager").getMethod("getService", String::class.java)
                .invoke(null, "input") as IBinder
            val im = Class.forName("android.hardware.input.IInputManager\$Stub")
                .getMethod("asInterface", IBinder::class.java).invoke(null, b)
            var mon: Any? = null
            var why: Throwable? = null
            for (m in im.javaClass.methods) {
                if (m.name != "monitorGestureInput") continue
                val p = m.parameterTypes
                try {
                    mon = when {
                        p.size == 3 && p[0] == IBinder::class.java -> m.invoke(im, Binder(), "AynRamScript menu", Display.DEFAULT_DISPLAY)
                        p.size == 2 -> m.invoke(im, "AynRamScript menu", Display.DEFAULT_DISPLAY)
                        else -> null
                    }
                } catch (t: Throwable) {
                    why = t.cause ?: t
                }
                if (mon != null) break
            }
            if (mon == null) {
                note("touch screen: no gesture monitor (${why ?: "not offered"})")
                return false
            }
            val channel = mon.javaClass.getMethod("getInputChannel").invoke(mon) as InputChannel
            monitor = mon
            receiver = object : InputEventReceiver(channel, Looper.getMainLooper()) {
                override fun onInputEvent(event: InputEvent) {
                    var handled = false
                    try {
                        if (event is MotionEvent) {
                            touch(event)
                            handled = true
                        }
                    } catch (t: Throwable) {
                        note("touch: $t")
                    } finally {
                        finishInputEvent(event, handled)
                    }
                }
            }
            note("touch screen: through a gesture monitor")
            return true
        } catch (t: Throwable) {
            note("touch screen: ${t.cause ?: t}")
            return false
        }
    }

    private fun touch(e: MotionEvent) {
        if (closed) return
        if (e.actionMasked == MotionEvent.ACTION_DOWN) {
            // the app below gets the touch cancelled, so only the menu acts on it
            try {
                monitor?.let { it.javaClass.getMethod("pilferPointers").invoke(it) }
            } catch (t: Throwable) {
                if (!pilferNoted) { pilferNoted = true; note("touch: the app below keeps it (${t.cause ?: t})") }
            }
        }
        if (e.actionMasked == MotionEvent.ACTION_DOWN) enterTouchMode()
        used()
        busy()
        val copy = MotionEvent.obtain(e)       // display coordinates; the layer starts at 0,0
        try {
            root.dispatchTouchEvent(copy)
            drain(root)
            afterInput(copy)
        } finally {
            copy.recycle()
        }
    }
}
