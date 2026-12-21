package com.aynram.probe;

import android.app.Activity;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.provider.MediaStore;
import android.util.Log;
import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.io.RandomAccessFile;

// Asks for no permission. Only does what any app can try. Nothing it writes is ever run.
//   (no extra)               put small .sh files into Download/aynram_probe/
//   --es target <folder>     a folder with victim.sh made by adb: try to change, replace,
//                            delete and add to it, the ways an app can try
//   --es real <file>         a real file of the script: only checks whether it could be
//                            opened for writing, writes nothing, changes nothing
//   --es append <file>       a throwaway copy only: adds one comment line at its end
//   --es replace <file>      a throwaway copy only: delete it and make it again
//   --es renamedir <folder>  a throwaway folder only: rename it and back
//   --es add <folder>        put a new small file into the folder
//   --ez binder true         ask the firmware's root service to run "id" (changes nothing)
//   --ez clean true          remove what this app put into MediaStore
public class Main extends Activity {
    static final String TAG = "AynRamProbe";
    static final String TEXT = "# AynRamScript storage probe. Harmless, never run.\n";

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        String target = getIntent().getStringExtra("target");
        String real = getIntent().getStringExtra("real");
        String append = getIntent().getStringExtra("append");
        String replace = getIntent().getStringExtra("replace");
        String renamedir = getIntent().getStringExtra("renamedir");
        String add = getIntent().getStringExtra("add");
        boolean binder = getIntent().getBooleanExtra("binder", false);
        if (getIntent().getBooleanExtra("clean", false)) clean();
        else if (target != null) target(target);
        else if (real != null) real(real);
        else if (append != null) appendTo(append);
        else if (replace != null) replace(replace);
        else if (renamedir != null) renameDir(renamedir);
        else if (add != null) add(add);
        else if (binder) binder();
        else probe("Download/aynram_probe/");
        Log.i(TAG, "done");
        finish();
    }

    static String rel(String abs) {          // /sdcard/Download/x -> Download/x/
        String r = abs.replaceFirst("^/(sdcard|storage/emulated/0)/", "");
        return r.endsWith("/") ? r : r + "/";
    }

    void probe(String rel) {
        Log.i(TAG, "start, folder " + rel);
        String[][] tries = {
            {"aynram_probe_a.sh", "application/x-sh"},
            {"aynram_probe_b.sh", "text/x-sh"},
            {"aynram_probe_c.sh", "application/octet-stream"},
            {"aynram_probe_d.sh", "text/plain"},
        };
        for (String[] t : tries) insert(rel, t[0], t[1]);
        File dir = new File("/sdcard/" + rel);
        dir.mkdirs();
        File f = new File(dir, "aynram_probe_e.sh");
        write("file api new " + f, f, false);
        // the date: can an app put its own file into the future?
        long future = System.currentTimeMillis() + 10L * 365 * 24 * 3600 * 1000;
        boolean set = f.setLastModified(future);
        Log.i(TAG, "mtime: setLastModified(+10 years) returned " + set + ", now " + f.lastModified() + " (asked " + future + ")");
    }

    void target(String folder) {
        Log.i(TAG, "start, target folder " + folder);
        File victim = new File(folder, "victim.sh");
        Log.i(TAG, "victim exists=" + victim.exists() + " canRead=" + victim.canRead() + " canWrite=" + victim.canWrite() + " length=" + victim.length());
        write("overwrite victim.sh", victim, false);
        write("append to victim.sh", victim, true);
        try (RandomAccessFile r = new RandomAccessFile(victim, "rw")) {
            Log.i(TAG, "open victim.sh rw: OK (nothing written)");
        } catch (Throwable e) { Log.i(TAG, "open victim.sh rw: FAILED " + e); }
        Log.i(TAG, "victim length now " + victim.length());
        // replace it by renaming an own file over it
        File mine = new File(folder, "aynram_probe_mine.sh");
        write("file api new " + mine, mine, false);
        Log.i(TAG, "rename own file over victim.sh: " + mine.renameTo(victim));
        // same name through MediaStore
        insert(rel(folder), "victim.sh", "application/x-sh");
        // a new file next to it
        insert(rel(folder), "aynram_probe_new.sh", "application/x-sh");
        // delete it
        Log.i(TAG, "delete victim.sh: " + victim.delete() + ", exists now " + victim.exists());
        File[] list = new File(folder).listFiles();
        Log.i(TAG, "listFiles sees " + (list == null ? "null" : list.length + " files"));
    }

    void real(String path) {
        File f = new File(path);
        long len = f.length(), mod = f.lastModified();
        Log.i(TAG, "real " + path + " exists=" + f.exists() + " canRead=" + f.canRead() + " canWrite=" + f.canWrite());
        try (RandomAccessFile r = new RandomAccessFile(f, "rw")) {
            Log.i(TAG, "real open rw: OK (nothing written)");
        } catch (Throwable e) { Log.i(TAG, "real open rw: FAILED " + e); }
        Log.i(TAG, "real unchanged: " + (f.length() == len && f.lastModified() == mod));
    }

    // writes one harmless comment line at the end of a throwaway file, then reads it back
    void appendTo(String path) {
        File f = new File(path);
        long len = f.length();
        write("append to " + path, f, true);
        Log.i(TAG, "length " + len + " -> " + f.length());
    }

    // a throwaway copy only: deletes the file, then makes a new one with the same name
    void replace(String path) {
        File f = new File(path);
        boolean gone = f.delete();
        Log.i(TAG, "delete " + path + ": " + gone + ", exists now " + f.exists());
        if (gone) write("make it again " + path, f, false);
    }

    // a throwaway folder only: renames it and, if that worked, back again
    void renameDir(String path) {
        File d = new File(path), moved = new File(path + "_moved");
        boolean ok = d.renameTo(moved);
        Log.i(TAG, "rename " + path + " -> " + moved + ": " + ok);
        if (ok) Log.i(TAG, "rename back: " + moved.renameTo(d));
    }

    // a new file in the folder, both ways
    void add(String folder) {
        write("file api new in " + folder, new File(folder, "aynram_probe_add.sh"), false);
        insert(rel(folder), "aynram_probe_add2.sh", "application/x-sh");
    }

    // Can this app, with no permission, have the firmware's root service (PServerBinder, the
    // one other apps use for root on the Thor) run a command? Only "id" and the SELinux
    // context are asked for, which change nothing.
    void binder() {
        try {
            Class<?> sm = Class.forName("android.os.ServiceManager");
            android.os.IBinder b = (android.os.IBinder) sm.getMethod("getService", String.class).invoke(null, "PServerBinder");
            if (b == null) { Log.i(TAG, "binder: PServerBinder not found"); return; }
            android.os.Parcel data = android.os.Parcel.obtain(), reply = android.os.Parcel.obtain();
            try {
                data.writeStringArray(new String[]{"id; cat /proc/self/attr/current", "1"});
                boolean ok = b.transact(0, data, reply, 0);
                byte[] out = reply.createByteArray();
                Log.i(TAG, "binder: transact " + ok + ", reply: " + (out == null ? "null" : new String(out, "UTF-8").trim()));
            } finally { data.recycle(); reply.recycle(); }
        } catch (Throwable e) {
            Log.i(TAG, "binder: FAILED " + e);
        }
    }

    void insert(String rel, String name, String mime) {
        ContentResolver cr = getContentResolver();
        try {
            ContentValues v = new ContentValues();
            v.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
            v.put(MediaStore.MediaColumns.MIME_TYPE, mime);
            v.put(MediaStore.MediaColumns.RELATIVE_PATH, rel);
            Uri uri = cr.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
            if (uri == null) { Log.i(TAG, "mediastore " + rel + name + " " + mime + ": insert returned null"); return; }
            try (OutputStream o = cr.openOutputStream(uri)) { o.write(TEXT.getBytes("UTF-8")); }
            String got = "?";
            try (Cursor c = cr.query(uri, new String[]{MediaStore.MediaColumns.DATA}, null, null, null)) {
                if (c != null && c.moveToFirst()) got = c.getString(0);
            }
            Log.i(TAG, "mediastore " + rel + name + " " + mime + ": OK -> " + got);
        } catch (Throwable e) {
            Log.i(TAG, "mediastore " + rel + name + " " + mime + ": FAILED " + e);
        }
    }

    void write(String what, File f, boolean append) {
        try (FileOutputStream o = new FileOutputStream(f, append)) {
            o.write(TEXT.getBytes("UTF-8"));
            Log.i(TAG, what + ": OK");
        } catch (Throwable e) {
            Log.i(TAG, what + ": FAILED " + e);
        }
    }

    void clean() {
        try {
            int n = getContentResolver().delete(MediaStore.Downloads.EXTERNAL_CONTENT_URI,
                MediaStore.MediaColumns.DISPLAY_NAME + " LIKE ? OR " + MediaStore.MediaColumns.DISPLAY_NAME + " LIKE ?",
                new String[]{"aynram_probe%", "victim%"});
            Log.i(TAG, "clean: removed " + n);
        } catch (Throwable e) {
            Log.i(TAG, "clean: FAILED " + e);
        }
    }
}
