// Unpacks a release zip for an update (dropcache_ctl.sh update), as Android has no unzip:
//   CLASSPATH=dropcache_picker.dex app_process /system/bin Unzip <zip> <folder>
// Only the files right inside AYNRAMSCRIPT/ in the zip are written, each under its own name,
// into <folder>. Anything else in the zip is left out, and so is a name that could point
// outside <folder>. Exit code 0 when at least one file was written, else 1, with the reason.

import java.io.File
import java.util.zip.ZipFile
import kotlin.system.exitProcess

object Unzip {
    private const val TOP = "AYNRAMSCRIPT/"

    // a plain file name: no folder, not hidden, nothing a shell or a path could act on
    private fun plain(name: String) =
        name.isNotEmpty() && name[0] != '.' && name[0] != '-' &&
            name.all { it in 'A'..'Z' || it in 'a'..'z' || it in '0'..'9' || it == '.' || it == '_' || it == '-' }

    @JvmStatic
    fun main(args: Array<String>) {
        if (args.size != 2) {
            println("# usage: Unzip <zip> <folder>")
            exitProcess(1)
        }
        val folder = File(args[1])
        var written = 0
        try {
            ZipFile(args[0]).use { zip ->
                for (entry in zip.entries()) {
                    val name = entry.name
                    if (entry.isDirectory || !name.startsWith(TOP)) continue
                    val file = name.substring(TOP.length)
                    if (!plain(file)) continue
                    zip.getInputStream(entry).use { input -> File(folder, file).outputStream().use { input.copyTo(it) } }
                    written++
                }
            }
        } catch (e: Exception) {
            println("# unzip failed: $e")
            exitProcess(1)
        }
        println("# $written files")
        exitProcess(if (written > 0) 0 else 1)
    }
}
