// The window that opens when the script is started: the apps on the handheld with a tick
// box each, the Basic / Plus and Autostart switches, and the version with a button that
// checks for an update.
// dropcache_ctl.sh runs it as root with app_process, so nothing is installed and no
// permission is asked for:
//   CLASSPATH=dropcache_picker.dex app_process /system/bin Picker pkg,pkg,... on|off [plus|basic] [plus|basic] [version] [message]
// The packages given are ticked at the start, and the autostart switch is set to the second
// argument. The third says how the script runs now (empty = not running): a green dot with
// On or a red one with Off shows it, and while it runs there is a Stop button and Start reads
// Update. The fourth sets the Basic / Plus switch (plus if not given). The fifth is the version,
// shown at the top, and the sixth a line shown under it (what the last update check said).
// It answers and exits:
//   MODE plus|basic, AUTOSTART on|off, EXPERIMENTAL KEY=on|off ... (only if it was opened with
//   settings to show), then APPS pkg,pkg,...  after Start or Update (or the controller's Start button)
//   STOP                                      after Stop
//   UPDATE                                    after Check for updates (the choices in the
//                                             window are not saved; it opens again afterwards)
//   CANCEL                                    after Cancel, Back or B, after 3 minutes without a touch
//                                             or a key, or when the program fails with its window up
// With a controller, Y flips Basic / Plus and X flips Autostart.
//   ERROR                                     when no window could be shown, and no layer either
// Lines starting with "# " say what happened along the way.
//
// A process started this way is not an app, and a few things Android does for apps have to
// be done here by hand: loading the system fonts, getting at the settings provider, and
// finding a window type that gets key and keyboard focus. Where Android refuses every window
// type (Android 15 and later), the same views are drawn onto a layer of their own instead
// (Layer.kt), with a keyboard of the menu's own for the search bar. AYNRAM_MENU=layer in the
// environment goes straight to the layer, to try it where windows work. AYNRAM_OPTIONS holds
// the settings behind the Experimental button and how they are now (KEY=on KEY=off ...). Build
// it with tools/build_picker.sh.

import android.content.Context
import android.content.Intent
import android.content.pm.ResolveInfo
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.StateListDrawable
import android.media.AudioManager
import android.os.Binder
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.text.Editable
import android.text.TextWatcher
import android.view.ContextThemeWrapper
import android.view.FocusFinder
import android.view.Gravity
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import kotlin.system.exitProcess

object Picker {
    // info is null for a package that is ticked but is not among the apps on the handheld
    class App(val label: String, val pkg: String, val info: ResolveInfo?) {
        @Volatile var icon: Drawable? = null      // loaded in the background, after the names
    }

    // What the Experimental button shows: the key in dropcache.conf, a name and a line about it
    private class Option(val key: String, val title: String, val about: String)
    private val options = listOf(
        Option("EARLY_ROOM", "Make room when the game opens",
            "Compresses background apps and clears the file cache before the game asks for its memory. The handheld stands still less while it loads. Android may close some of those apps."),
        Option("MORE_ZRAM", "More compressed memory",
            "Adds a second space for compressed memory once the first one is half full, so the game has more room. It is in RAM and goes away after the game."),
        Option("HOLD_CACHE", "Hold the file cache",
            "When RAM is nearly used up, Android sometimes closes the game too early. This keeps the file cache until that moment has passed. In my tests it happened less often this way."),
        Option("MGLRU", "Multi-gen LRU",
            "A newer way for the kernel to find memory that is not in use. My test games loaded smoother with it, but Android closed one of them early more often. It is off by default."))

    private lateinit var wm: WindowManager
    private var root: View? = null
    private var layer: Layer? = null
    private var done = false
    @Volatile private var windowUp = false

    private val began = System.nanoTime()
    @Volatile private var lastUse = began           // the last touch or key, for the 3 minutes
    private var ownKeysNoted = 0

    // Keys Android would otherwise hand to its own fallback handling, which for these asks
    // for services a process started with app_process does not have. A volume key ended the
    // menu with an error that way, and the script was then started as if no menu could be
    // shown. They are taken here; the volume keys still change the volume where that works.
    private val ownKeys = setOf(
        KeyEvent.KEYCODE_VOLUME_UP, KeyEvent.KEYCODE_VOLUME_DOWN, KeyEvent.KEYCODE_VOLUME_MUTE, KeyEvent.KEYCODE_MUTE,
        KeyEvent.KEYCODE_HEADSETHOOK, KeyEvent.KEYCODE_MEDIA_PLAY, KeyEvent.KEYCODE_MEDIA_PAUSE,
        KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE, KeyEvent.KEYCODE_MEDIA_STOP, KeyEvent.KEYCODE_MEDIA_NEXT,
        KeyEvent.KEYCODE_MEDIA_PREVIOUS, KeyEvent.KEYCODE_MEDIA_REWIND, KeyEvent.KEYCODE_MEDIA_RECORD,
        KeyEvent.KEYCODE_MEDIA_FAST_FORWARD, KeyEvent.KEYCODE_MEDIA_AUDIO_TRACK, KeyEvent.KEYCODE_CALL,
        KeyEvent.KEYCODE_CAMERA, KeyEvent.KEYCODE_SEARCH)

    // Every note carries the time since main began, so dropcache_window.txt shows what is slow.
    private fun note(text: String) {
        println("# +${(System.nanoTime() - began) / 1_000_000} ms $text")
        System.out.flush()
    }

    private fun trace(what: String, t: Throwable) {
        note("$what: $t")
        t.stackTrace.take(20).forEach { note("  at $it") }
    }

    @Synchronized
    private fun finish(line: String) {
        if (done) return
        done = true
        try {
            root?.let { wm.removeViewImmediate(it) }
        } catch (t: Throwable) {
            note("remove: $t")
        }
        layer?.close()
        println(line)
        System.out.flush()
        exitProcess(0)
    }

    // Widgets read system settings through the settings provider. A process that is not an app
    // is refused it, so the provider is asked for the way the "content" shell command does it,
    // and handed to the settings classes.
    private fun fixSettings() {
        val provider = try {
            val am = Class.forName("android.app.ActivityManager").getMethod("getService").invoke(null)
            val get = am.javaClass.getMethod("getContentProviderExternal",
                String::class.java, Int::class.javaPrimitiveType, IBinder::class.java, String::class.java)
            val holder = get.invoke(am, "settings", 0, Binder(), "aynramscript")
            holder.javaClass.getField("provider").get(holder)
        } catch (t: Throwable) {
            trace("settings provider", t)
            return
        }
        note("settings provider ${provider != null}")
        for (name in listOf("System", "Secure", "Global", "Config")) {
            try {
                val field = Class.forName("android.provider.Settings$$name").getDeclaredField("sProviderHolder")
                field.isAccessible = true
                val holder = field.get(null)
                val inner = holder.javaClass.getDeclaredField("mContentProvider")
                inner.isAccessible = true
                inner.set(holder, provider)
            } catch (t: Throwable) {
                note("settings holder $name: $t")
            }
        }
    }

    // A volume key while the menu is open: the volume is changed directly. If the audio
    // service refuses a process that is not an app, the key simply does nothing.
    private fun volumeKey(sys: Context, keyCode: Int) {
        val direction = when (keyCode) {
            KeyEvent.KEYCODE_VOLUME_UP -> AudioManager.ADJUST_RAISE
            KeyEvent.KEYCODE_VOLUME_DOWN -> AudioManager.ADJUST_LOWER
            KeyEvent.KEYCODE_VOLUME_MUTE -> AudioManager.ADJUST_TOGGLE_MUTE
            else -> return
        }
        try {
            (sys.getSystemService(Context.AUDIO_SERVICE) as AudioManager)
                .adjustSuggestedStreamVolume(direction, AudioManager.USE_DEFAULT_STREAM_TYPE, AudioManager.FLAG_SHOW_UI)
        } catch (t: Throwable) {
            note("volume key: $t")
        }
    }

    @JvmStatic
    fun main(args: Array<String>) {
        Thread.setDefaultUncaughtExceptionHandler { _, t ->
            trace("crash", t)
            // With the window up the user was choosing: that counts as Cancel, nothing changes.
            // ERROR is only for a window that never came, where the script starts without it.
            println(if (windowUp) "CANCEL" else "ERROR")
            System.out.flush()
            exitProcess(1)
        }
        // Started first, so that a step that hangs before the window is up is stopped too. Once
        // it is up, the 3 minutes count from the last touch or key, so that somebody who is
        // still going through the list is not cut off.
        Thread {
            while (true) {
                val left = 180_000 - (System.nanoTime() - lastUse) / 1_000_000
                if (left <= 0) break
                Thread.sleep(left)
            }
            note(if (windowUp) "no touch or key in 3 minutes" else "the window did not come up in 3 minutes")
            finish(if (windowUp) "CANCEL" else "ERROR")
        }.apply { isDaemon = true }.start()
        note("main, clock ${System.currentTimeMillis() % 100_000_000}")
        val ticked = LinkedHashSet<String>()
        args.getOrNull(0)?.split(",")?.map { it.trim() }?.filter { it.isNotEmpty() }?.let { ticked.addAll(it) }
        val autostartAtStart = args.getOrNull(1) == "on"
        val runningAs = args.getOrNull(2)?.trim().orEmpty()
        val plusAtStart = args.getOrNull(3)?.trim() != "basic"
        val version = args.getOrNull(4)?.trim().orEmpty()
        val message = args.getOrNull(5)?.trim().orEmpty()
        val optionsOn = LinkedHashMap<String, Boolean>()
        System.getenv("AYNRAM_OPTIONS")?.split(" ")?.forEach { pair ->
            val key = pair.substringBefore("=")
            if (options.any { it.key == key }) optionsOn[key] = pair.endsWith("=on")
        }

        Looper.prepareMainLooper()
        // app_process skips what zygote does for apps: loading the system fonts
        try {
            Typeface::class.java.getMethod("loadPreinstalledSystemFontMap").invoke(null)
            note("fonts loaded")
        } catch (t: Throwable) {
            trace("fonts", t)
        }
        val activityThread = Class.forName("android.app.ActivityThread")
        val thread = activityThread.getMethod("systemMain").invoke(null)
        val sys = activityThread.getMethod("getSystemContext").invoke(thread) as Context
        fixSettings()
        // Dark mode as the system has it now: the activity manager's own configuration, since this
        // process was not handed one the way apps are.
        val night = try {
            val am = Class.forName("android.app.ActivityManager").getMethod("getService").invoke(null)
            val conf = am.javaClass.getMethod("getConfiguration").invoke(am) as android.content.res.Configuration
            (conf.uiMode and android.content.res.Configuration.UI_MODE_NIGHT_MASK) ==
                android.content.res.Configuration.UI_MODE_NIGHT_YES
        } catch (t: Throwable) {
            trace("dark mode", t)
            false
        }
        note("dark mode $night")
        val ctx = ContextThemeWrapper(sys,
            if (night) android.R.style.Theme_DeviceDefault_Dialog else android.R.style.Theme_DeviceDefault_Light_Dialog)
        val fg = if (night) 0xFFE8E8E8.toInt() else 0xFF202020.toInt()      // text
        val fg2 = if (night) 0xFFA0A0A0.toInt() else 0xFF808080.toInt()     // package names
        val bg = if (night) 0xFF2B2B2B.toInt() else Color.WHITE
        val hl = if (night) 0x33FFFFFF else 0x22000000                       // a row under focus
        note("context ${sys.packageName}")

        val pm = sys.packageManager
        val launch = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val found = pm.queryIntentActivities(launch, 0)
            .distinctBy { it.activityInfo.packageName }
            .map { ri -> App(ri.loadLabel(pm).toString(), ri.activityInfo.packageName, ri) }
        // A package that is ticked but not among the apps (removed since, or written into
        // dropcache.conf by hand) gets a row as well. Without one it could not be seen or
        // unticked here, and Start wrote it back every time.
        val unknown = ticked.filter { pkg -> found.none { it.pkg == pkg } }.map { App(it, it, null) }
        val byTicked = compareBy<App> { it.pkg !in ticked }.thenBy { it.label.lowercase() }
        val all = (found + unknown).sortedWith(byTicked).toMutableList()
        note("${found.size} apps" + if (unknown.isEmpty()) "" else ", ${unknown.size} ticked but not among them")
        // The icons take longest to load, so the window does not wait for them: they are loaded
        // here in the list's order and put into the rows as they come.
        val ui = Handler(Looper.getMainLooper())
        val iconViews = HashMap<String, ImageView>()      // touched on the main thread only
        Thread {
            for (app in all) {
                val icon = try { app.info?.loadIcon(pm) } catch (t: Throwable) { null } ?: continue
                app.icon = icon
                ui.post { iconViews[app.pkg]?.setImageDrawable(icon) }
            }
            note("icons loaded")
        }.apply { isDaemon = true }.start()

        note("building the window")
        val metrics = sys.resources.displayMetrics
        val dp = metrics.density
        fun px(v: Int) = (v * dp).toInt()

        var startButton: Button? = null
        var listScroll: ScrollView? = null
        var listRows: LinearLayout? = null
        var modeSwitch: Switch? = null
        var autoSwitch: Switch? = null
        // On a layer: whether the menu's own keyboard is open, and closing it (B closes it first)
        var onLayer = false
        var keysOpen: () -> Boolean = { false }
        var closeKeys: () -> Unit = {}
        // Whether Experimental is open instead of the apps, and going back to them (B does that first)
        var experimental = false
        var closeExperimental: () -> Unit = {}
        // The controller: up from the top goes round to the buttons at the bottom, and down from
        // the bottom to the first app. Y flips Basic / Plus, X flips Autostart.
        val dim = object : FrameLayout(ctx) {
            override fun dispatchTouchEvent(e: MotionEvent): Boolean {
                lastUse = System.nanoTime()
                return super.dispatchTouchEvent(e)
            }

            override fun dispatchGenericMotionEvent(e: MotionEvent): Boolean {
                lastUse = System.nanoTime()
                return super.dispatchGenericMotionEvent(e)
            }

            override fun dispatchKeyEvent(e: KeyEvent): Boolean {
                lastUse = System.nanoTime()
                if (e.keyCode in ownKeys) {
                    if (e.action == KeyEvent.ACTION_DOWN) {
                        if (ownKeysNoted++ < 3) note("key ${e.keyCode} taken here, not handed on to Android")
                        volumeKey(sys, e.keyCode)
                    }
                    return true
                }
                val down = e.action == KeyEvent.ACTION_DOWN
                if (e.keyCode == KeyEvent.KEYCODE_DPAD_UP || e.keyCode == KeyEvent.KEYCODE_DPAD_DOWN) {
                    val up = e.keyCode == KeyEvent.KEYCODE_DPAD_UP
                    val focused = findFocus()
                    if (focused != null &&
                        FocusFinder.getInstance().findNextFocus(this, focused, if (up) View.FOCUS_UP else View.FOCUS_DOWN) == null) {
                        if (down) {
                            if (up) {
                                startButton?.requestFocus()
                            } else {
                                listScroll?.fullScroll(View.FOCUS_UP)
                                listRows?.getChildAt(0)?.requestFocus()
                            }
                        }
                        return true
                    }
                }
                if ((e.keyCode == KeyEvent.KEYCODE_BACK || e.keyCode == KeyEvent.KEYCODE_BUTTON_B) && keysOpen()) {
                    if (e.action == KeyEvent.ACTION_UP) closeKeys()
                    return true
                }
                if (e.keyCode == KeyEvent.KEYCODE_BACK || e.keyCode == KeyEvent.KEYCODE_BUTTON_B) {
                    if (e.action == KeyEvent.ACTION_UP) {
                        if (experimental) closeExperimental() else finish("CANCEL")
                    }
                    return true
                }
                val flip = when (e.keyCode) {
                    KeyEvent.KEYCODE_BUTTON_Y -> modeSwitch
                    KeyEvent.KEYCODE_BUTTON_X -> autoSwitch
                    else -> null
                }
                if (flip != null) {
                    if (e.action == KeyEvent.ACTION_UP) flip.isChecked = !flip.isChecked
                    return true
                }
                if (e.keyCode == KeyEvent.KEYCODE_BUTTON_START) {
                    if (e.action == KeyEvent.ACTION_UP) startButton?.performClick()
                    return true
                }
                return super.dispatchKeyEvent(e)
            }
        }
        dim.setBackgroundColor(0x99000000.toInt())

        val box = LinearLayout(ctx)
        box.orientation = LinearLayout.VERTICAL
        box.setPadding(px(12), px(12), px(12), px(12))
        box.background = GradientDrawable().apply {
            setColor(bg)
            cornerRadius = 12 * dp
        }
        val width = minOf((metrics.widthPixels * 0.82f).toInt(), px(620))
        val height = (metrics.heightPixels * 0.85f).toInt()
        dim.addView(box, FrameLayout.LayoutParams(width, height, Gravity.CENTER))

        // the search bar, whether the script runs now, and the version with Check for updates
        var search: EditText? = null
        var autostart: Switch? = null
        try {
            val state = TextView(ctx)
            state.text = if (runningAs.isEmpty()) "Off" else "On"
            state.setTextColor(fg)
            state.textSize = 14f
            state.compoundDrawablePadding = px(6)
            val dot = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(if (runningAs.isEmpty()) 0xFFD33A2C.toInt() else 0xFF2E9E44.toInt())
                // a little below the middle of the line, where it looks centred next to the word
                val down = (1.5f * dp).toInt()
                setBounds(0, down, px(10), px(10) + down)
            }
            state.setCompoundDrawablesRelative(dot, null, null, null)
            val field = EditText(ctx)
            field.hint = "Search"
            field.isSingleLine = true
            val ver = TextView(ctx)
            ver.text = if (version.isEmpty()) "" else "Version $version"
            ver.setTextColor(fg2)
            ver.textSize = 14f
            val check = Button(ctx, null, android.R.attr.borderlessButtonStyle)
            check.text = "Check for updates"
            check.setOnClickListener { finish("UPDATE") }
            // children line up on the baseline of their text, so the words sit on one line
            val top = LinearLayout(ctx)
            top.orientation = LinearLayout.HORIZONTAL
            top.isBaselineAligned = true
            top.addView(field, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            top.addView(state, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply {
                setMargins(px(12), 0, 0, 0)
            })
            top.addView(ver, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply {
                setMargins(px(16), 0, 0, 0)
            })
            top.addView(check, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply {
                setMargins(px(4), 0, 0, 0)
            })
            box.addView(top, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            if (message.isNotEmpty()) {
                box.addView(TextView(ctx).apply {
                    text = message
                    setTextColor(fg2)
                    textSize = 13f
                }, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply {
                    setMargins(px(8), px(2), px(8), px(4))
                })
            }
            search = field
            note("search bar ok")
        } catch (t: Throwable) {
            trace("no search bar", t)
        }

        // a plain scroll view: ListView reads system settings, which a process that is not an app may not
        val shown = ArrayList(all)
        // On a layer a touched row is pressed at once: the delay a scroll view puts before it
        // runs through the view's own queue, which a view in no window only empties after the
        // touch has moved on.
        val scroll = object : ScrollView(ctx) {
            override fun shouldDelayChildPressedState() = !onLayer
        }
        val rows = LinearLayout(ctx)
        rows.orientation = LinearLayout.VERTICAL
        scroll.addView(rows, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        listScroll = scroll
        listRows = rows
        box.addView(scroll, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))

        // An app ticked or unticked while searching: the search is done, so the whole list comes
        // back, ticked apps first again, from the top, with that app under focus. Set below,
        // once the search bar is there; the keyboard is closed by keysAway.
        var pickedInSearch: (String) -> Unit = {}
        var keysAway: () -> Unit = {}
        fun newRow() = LinearLayout(ctx).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(px(8), px(8), px(8), px(8))
            isFocusable = true
            isClickable = true
            background = StateListDrawable().apply {
                addState(intArrayOf(android.R.attr.state_focused), ColorDrawable(hl))
                addState(intArrayOf(android.R.attr.state_pressed), ColorDrawable(hl))
                addState(intArrayOf(), ColorDrawable(Color.TRANSPARENT))
            }
        }
        fun newTick(on: Boolean) = CheckBox(ctx).apply {
            isChecked = on
            isClickable = false
            isFocusable = false
        }
        fun fillExperimental() {
            for (option in options) {
                if (option.key !in optionsOn) continue
                val row = newRow()
                val tick = newTick(optionsOn[option.key] == true)
                row.addView(tick)
                val texts = LinearLayout(ctx)
                texts.orientation = LinearLayout.VERTICAL
                texts.addView(TextView(ctx).apply {
                    text = option.title
                    setTextColor(fg)
                    textSize = 16f
                })
                texts.addView(TextView(ctx).apply {
                    text = option.about
                    setTextColor(fg2)
                    textSize = 13f
                })
                row.addView(texts, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply {
                    setMargins(px(8), 0, px(8), 0)
                })
                row.setOnClickListener {
                    val on = optionsOn[option.key] != true
                    optionsOn[option.key] = on
                    tick.isChecked = on
                }
                rows.addView(row, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            }
        }
        fun fill() {
            rows.removeAllViews()
            iconViews.clear()
            if (experimental) return fillExperimental()
            for (app in shown) {
                val row = newRow()
                val tick = newTick(app.pkg in ticked)
                row.addView(tick)
                val image = ImageView(ctx)
                app.icon?.let { image.setImageDrawable(it) }
                iconViews[app.pkg] = image
                row.addView(image, LinearLayout.LayoutParams(px(36), px(36)).apply {
                    setMargins(px(8), 0, px(8), 0)
                })
                val texts = LinearLayout(ctx)
                texts.orientation = LinearLayout.VERTICAL
                texts.addView(TextView(ctx).apply {
                    text = app.label
                    setTextColor(fg)
                    textSize = 16f
                })
                texts.addView(TextView(ctx).apply {
                    text = if (app.info == null) "not among the apps on this handheld" else app.pkg
                    setTextColor(fg2)
                    textSize = 12f
                })
                row.addView(texts)
                row.setOnClickListener {
                    if (!ticked.remove(app.pkg)) ticked.add(app.pkg)
                    tick.isChecked = app.pkg in ticked
                    if (search?.text?.isNotEmpty() == true) pickedInSearch(app.pkg)
                }
                rows.addView(row, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            }
        }
        fill()
        note("list ok")

        pickedInSearch = { pkg ->
            keysAway()
            val sorted = all.sortedWith(byTicked)
            all.clear()
            all.addAll(sorted)
            search?.setText("")                 // the text watcher below fills the whole list
            scroll.scrollTo(0, 0)
            rows.getChildAt(shown.indexOfFirst { it.pkg == pkg })?.requestFocus()
        }
        search?.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
            override fun afterTextChanged(e: Editable) {
                val query = e.toString().trim().lowercase()
                shown.clear()
                shown.addAll(all.filter {
                    query.isEmpty() || query in it.label.lowercase() || query in it.pkg.lowercase()
                })
                fill()
            }
        })

        // Basic [switch] Plus, Autostart [switch] and Experimental on the left; Cancel, Stop (while
        // it runs) and Start or Update on the right
        val buttons = LinearLayout(ctx)
        buttons.orientation = LinearLayout.HORIZONTAL
        buttons.gravity = Gravity.CENTER_VERTICAL
        var plus: Switch? = null
        try {
            val sw = Switch(ctx)
            sw.isChecked = plusAtStart
            val basicLabel = TextView(ctx).apply { text = "Basic"; setTextColor(fg); textSize = 14f }
            val plusLabel = TextView(ctx).apply { text = "Plus"; setTextColor(fg); textSize = 14f }
            basicLabel.setOnClickListener { sw.isChecked = false }
            plusLabel.setOnClickListener { sw.isChecked = true }
            // a touch on a word sets the switch; with a controller the switch itself gets focus
            basicLabel.isFocusable = false
            plusLabel.isFocusable = false
            buttons.addView(basicLabel, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply {
                setMargins(px(8), 0, px(6), 0)
            })
            buttons.addView(sw)
            buttons.addView(plusLabel, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply {
                setMargins(px(6), 0, 0, 0)
            })
            plus = sw
            modeSwitch = sw
        } catch (t: Throwable) {
            trace("no mode switch", t)
        }
        try {
            val sw = Switch(ctx)
            sw.text = "Autostart"
            sw.setTextColor(fg)
            sw.isChecked = autostartAtStart
            buttons.addView(sw, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply {
                setMargins(px(20), 0, 0, 0)
            })
            autostart = sw
            autoSwitch = sw
        } catch (t: Throwable) {
            trace("no autostart switch", t)
        }
        if (optionsOn.isNotEmpty()) {
            val button = Button(ctx, null, android.R.attr.borderlessButtonStyle)
            button.isAllCaps = false
            button.maxLines = 1           // not isSingleLine: on a layer its text would not be drawn
            button.text = "Experimental"
            // The list shows those settings instead of the apps, and the same button goes back
            fun show(on: Boolean) {
                experimental = on
                keysAway()
                button.text = if (on) "Apps" else "Experimental"
                search?.visibility = if (on) View.INVISIBLE else View.VISIBLE
                fill()
                scroll.scrollTo(0, 0)
                button.requestFocus()
            }
            button.setOnClickListener { show(!experimental) }
            closeExperimental = { show(false) }
            buttons.addView(button, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply {
                setMargins(px(8), 0, 0, 0)
            })
        }
        buttons.addView(View(ctx), LinearLayout.LayoutParams(0, 0, 1f))
        val cancel = Button(ctx, null, android.R.attr.borderlessButtonStyle)
        cancel.text = "Cancel"
        buttons.addView(cancel)
        if (runningAs.isNotEmpty()) {
            val stop = Button(ctx, null, android.R.attr.borderlessButtonStyle)
            stop.text = "Stop"
            stop.setOnClickListener { finish("STOP") }
            buttons.addView(stop)
        }
        val start = Button(ctx, null, android.R.attr.borderlessButtonStyle)
        start.text = if (runningAs.isEmpty()) "Start" else "Update"
        startButton = start
        buttons.addView(start)
        // narrower than Android's buttons, so the two switches fit on the same line
        for (i in 0 until buttons.childCount) {
            (buttons.getChildAt(i) as? Button)?.takeIf { it !is Switch }?.let {
                it.minWidth = 0
                it.minimumWidth = 0
                it.setPadding(px(10), it.paddingTop, px(10), it.paddingBottom)
            }
        }
        box.addView(buttons, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        cancel.setOnClickListener { finish("CANCEL") }
        start.setOnClickListener {
            println("MODE " + if (plus?.isChecked ?: plusAtStart) "plus" else "basic")
            val on = autostart?.isChecked ?: autostartAtStart
            println("AUTOSTART " + if (on) "on" else "off")
            if (optionsOn.isNotEmpty()) {
                println("EXPERIMENTAL " + optionsOn.entries.joinToString(" ") { it.key + if (it.value) "=on" else "=off" })
            }
            finish("APPS " + ticked.joinToString(","))
        }
        note("views ready")

        val keyboard = sys.getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager?
        search?.let { field ->
            // Done on the keyboard: close it and go to the list. The text field would do this by
            // itself in an app, but not in a process started with app_process.
            field.imeOptions = EditorInfo.IME_ACTION_DONE
            field.setOnEditorActionListener { _, _, _ ->
                note("keyboard closed: ${keyboard?.hideSoftInputFromWindow(field.windowToken, 0)}")
                field.clearFocus()
                rows.getChildAt(0)?.requestFocus()
                true
            }
            field.setOnClickListener { note("keyboard asked: ${keyboard?.showSoftInput(field, 0)}") }
            keysAway = {
                keyboard?.hideSoftInputFromWindow(field.windowToken, 0)
                field.clearFocus()
            }
        }

        // Window types that may get focus (keys and keyboard), tried in turn. Each one is shown
        // for a moment; the first one that gets focus stays.
        val types = intArrayOf(2017 /* status bar sub panel */, 2020 /* volume overlay */, 2008 /* system dialog */,
            2003 /* system alert */, 2010 /* system error */, 2009 /* keyguard dialog */, 2014 /* status bar panel */,
            2024 /* navigation bar panel */, 2002 /* phone */, 2007 /* priority phone */)
        fun params(type: Int) = WindowManager.LayoutParams(MATCH_PARENT, MATCH_PARENT, type,
            WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN, PixelFormat.TRANSLUCENT).apply {
            softInputMode = WindowManager.LayoutParams.SOFT_INPUT_ADJUST_PAN or
                WindowManager.LayoutParams.SOFT_INPUT_STATE_UNCHANGED
            title = "AynRamScript"
        }
        val handler = Handler(Looper.getMainLooper())
        var next = 0
        var firstShown = -1
        // The views on a layer of their own, for when no window type can be shown.
        fun showLayer() {
            onLayer = true
            // after every key and touch on the layer; the keyboard below sets it
            var afterInput: (MotionEvent?) -> Unit = {}
            // Android's keyboard needs a window, so the search bar gets a keyboard of the menu's
            // own: it opens under the search bar when the bar is pressed (A or a touch).
            search?.let { field ->
                field.showSoftInputOnFocus = false
                field.isFocusableInTouchMode = false
                field.isCursorVisible = false
                val panel = LinearLayout(ctx)
                panel.orientation = LinearLayout.VERTICAL
                panel.visibility = View.GONE
                fun keyButton(label: String, action: () -> Unit) =
                    Button(ctx, null, android.R.attr.borderlessButtonStyle).apply {
                        text = label
                        isAllCaps = false
                        minWidth = 0; minimumWidth = 0; minHeight = 0; minimumHeight = 0
                        setPadding(0, px(6), 0, px(6))
                        setTextColor(fg)
                        textSize = 15f
                        setOnClickListener { action() }
                    }
                var first: View? = null
                for (line in listOf("1234567890", "qwertyuiop", "asdfghjkl'", "zxcvbnm.-_")) {
                    val r = LinearLayout(ctx)
                    r.orientation = LinearLayout.HORIZONTAL
                    for (ch in line) {
                        val b = keyButton(ch.toString()) { field.append(ch.toString()) }
                        if (first == null) first = b
                        r.addView(b, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
                    }
                    panel.addView(r, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
                }
                val last = LinearLayout(ctx)
                last.orientation = LinearLayout.HORIZONTAL
                last.addView(keyButton("Space") { field.append(" ") }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 4f))
                last.addView(keyButton("Delete") {
                    val t = field.text
                    if (t.isNotEmpty()) t.delete(t.length - 1, t.length)
                }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 2f))
                last.addView(keyButton("Clear") { field.setText("") }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 2f))
                last.addView(keyButton("Done") { closeKeys() }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 2f))
                panel.addView(last, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
                box.addView(panel, box.indexOfChild(scroll), LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
                keysOpen = { panel.visibility == View.VISIBLE }
                keysAway = { panel.visibility = View.GONE }
                closeKeys = {
                    panel.visibility = View.GONE
                    field.requestFocus()
                }
                field.setOnClickListener {
                    if (panel.visibility == View.VISIBLE) {
                        closeKeys()
                    } else {
                        panel.visibility = View.VISIBLE
                        first?.requestFocus()
                    }
                }
                // The keyboard goes away once the d-pad leaves it (and the search bar), or a touch
                // lands somewhere else.
                fun within(v: View, group: View): Boolean {
                    var p: View? = v
                    while (p != null) { if (p === group) return true; p = p.parent as? View }
                    return false
                }
                fun hit(v: View, e: MotionEvent): Boolean {
                    val r = android.graphics.Rect()
                    v.getDrawingRect(r)
                    dim.offsetDescendantRectToMyCoords(v, r)
                    return r.contains(e.x.toInt(), e.y.toInt())
                }
                afterInput = { e ->
                    if (panel.visibility == View.VISIBLE) {
                        if (e == null) {
                            val f = dim.findFocus()
                            if (f != null && f !== field && !within(f, panel)) panel.visibility = View.GONE
                        } else if (e.actionMasked == MotionEvent.ACTION_DOWN && !hit(panel, e) && !hit(field, e)) {
                            panel.visibility = View.GONE
                        }
                    }
                }
            }
            scroll.isSmoothScrollingEnabled = false   // nothing would drive the animation
            dim.alpha = 1f
            val l = Layer(dim, hl, { note(it) }, { lastUse = System.nanoTime() }, { start.requestFocus() }, { afterInput(it) })
            if (!l.show(sys)) {
                finish("ERROR")
                return
            }
            layer = l
            start.requestFocus()                       // as in the window: A starts right away
            lastUse = System.nanoTime()
            windowUp = true
            note("menu shown on a layer, waiting for an answer")
        }
        lateinit var tryNext: Runnable
        tryNext = Runnable {
            if (done) return@Runnable
            if (root != null && dim.hasWindowFocus()) {
                note("window type ${types[next - 1]} has focus, staying with it")
                start.requestFocus()             // A on a controller starts right away
                lastUse = System.nanoTime()
                windowUp = true
                note("waiting for an answer")
                return@Runnable
            }
            if (root != null) {
                note("window type ${types[next - 1]} got no focus")
                try { wm.removeViewImmediate(dim) } catch (t: Throwable) { note("remove: $t") }
                root = null
            }
            while (next < types.size) {
                val type = types[next++]
                try {
                    dim.alpha = 0f                   // fades in instead of popping up
                    wm.addView(dim, params(type))
                    dim.animate().alpha(1f).setDuration(150).start()
                    root = dim
                    if (firstShown < 0) firstShown = type
                    note("window type $type shown")
                    handler.postDelayed(tryNext, 1500)
                    return@Runnable
                } catch (t: Throwable) {
                    note("window type $type refused: $t")
                }
            }
            if (firstShown < 0) {
                note("no window type could be shown; drawing the menu on a layer instead")
                showLayer()
                return@Runnable
            }
            note("no type got focus; showing the first one that worked without focus")
            try {
                dim.animate().cancel()
                dim.alpha = 1f
                wm.addView(dim, params(firstShown))
                root = dim
            } catch (t: Throwable) {
                trace("show", t)
                finish("ERROR")
            }
            lastUse = System.nanoTime()
            windowUp = true
            note("waiting for an answer")
        }
        // The moment the window gets focus it stays, instead of waiting for the next look.
        dim.viewTreeObserver.addOnWindowFocusChangeListener { has ->
            note("window focus $has")
            if (has && !windowUp && root != null) {
                handler.removeCallbacks(tryNext)
                tryNext.run()
            }
        }
        wm = sys.getSystemService(Context.WINDOW_SERVICE) as WindowManager
        if (System.getenv("AYNRAM_MENU") == "layer") {
            note("AYNRAM_MENU=layer: no window tried")
            showLayer()
        } else {
            tryNext.run()
        }
        Looper.loop()
    }
}
