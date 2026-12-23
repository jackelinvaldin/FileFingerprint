package cn.fileprint.app;

import android.content.Context;
import android.os.Build;
import android.os.StatFs;
import android.os.storage.StorageManager;
import android.os.storage.StorageVolume;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructStat;

import org.json.JSONObject;

import java.io.File;
import java.io.FileDescriptor;
import java.io.FileInputStream;
import java.io.IOException;
import java.nio.file.DirectoryStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/** Every path the app touches passes through here first. */
final class Fs {
    private Fs() {}

    static final String BIN = ".filefingerprint-bin";
    static final String MARKER = ".filefingerprint";
    static final Set<String> SKIP = Set.of(BIN, "$recycle.bin", "system volume information", "lost.dir");
    private static final int CHUNK = 512 * 1024;
    private static final ThreadLocal<byte[][]> BUFFERS = ThreadLocal.withInitial(() -> new byte[2][]);

    static final class Volume {
        String path, label;
        boolean removable;
        long total, free;
        long used() { return Math.max(0, total - free); }
    }

    /** What identifies the state of a file. Inode numbers of a mounted SD card are made up
     *  by the kernel, so they are kept for information only. */
    static final class Sig {
        long dev, ino, size, mtime, blocks, links;
        int mode;
        boolean dir() { return OsConstants.S_ISDIR(mode); }
        boolean file() { return OsConstants.S_ISREG(mode); }
        boolean link() { return OsConstants.S_ISLNK(mode); }
    }

    private static volatile List<Volume> volumes = List.of();
    static String own = "";

    /**
     * The names in a folder, or null where it cannot be read. File.list() ends the whole
     * process on names that are not valid UTF-8, for example from an old archive. Here
     * they arrive with a replacement character and simply fail to open.
     */
    static String[] list(String folder) {
        List<String> out = new ArrayList<>();
        try (DirectoryStream<Path> all = Files.newDirectoryStream(Paths.get(folder))) {
            for (Path p : all) out.add(p.getFileName().toString());
        } catch (IOException | RuntimeException e) {
            return null;
        }
        return out.toArray(new String[0]);
    }

    static void init(Context c) {
        own = c.getApplicationInfo().dataDir;
        refresh(c);
    }

    static synchronized List<Volume> refresh(Context c) {
        List<Volume> found = new ArrayList<>();
        File[] mine = Build.VERSION.SDK_INT < 30 ? c.getExternalFilesDirs(null) : null;
        StorageManager sm = c.getSystemService(StorageManager.class);
        for (StorageVolume v : sm.getStorageVolumes()) {
            String state = v.getState();
            if (!"mounted".equals(state) && !"mounted_ro".equals(state)) continue;
            String path = null;
            if (Build.VERSION.SDK_INT >= 30) {
                File dir = v.getDirectory();
                if (dir != null) path = dir.getPath();
            } else {
                for (File f : mine) {
                    int at = f == null ? -1 : f.getPath().indexOf("/Android/");
                    if (at < 0) continue;
                    String p = f.getPath().substring(0, at);
                    if (v.isPrimary() == p.startsWith("/storage/emulated/")
                            && (v.isPrimary() || p.endsWith(String.valueOf(v.getUuid())))) path = p;
                }
            }
            if (path == null) continue;
            Volume x = new Volume();
            x.path = path;
            x.removable = v.isRemovable();
            x.label = v.isPrimary() ? "内部存储" : v.getDescription(c);
            try {
                StatFs s = new StatFs(path);
                x.total = s.getTotalBytes();
                x.free = s.getAvailableBytes();
                if (v.isPrimary()) {
                    // The advertised size includes the system, which is what the phone itself shows.
                    var stats = c.getSystemService(android.app.usage.StorageStatsManager.class);
                    x.total = Math.max(x.total, stats.getTotalBytes(StorageManager.UUID_DEFAULT));
                }
            } catch (Exception ignored) {
                if (x.total == 0) continue;
            }
            found.add(x);
        }
        volumes = found;
        return found;
    }

    static List<Volume> volumes() { return volumes; }

    static Volume volumeOf(String path) {
        for (Volume v : volumes) if (inside(path, v.path)) return v;
        return null;
    }

    static boolean isVolume(String path) {
        for (Volume v : volumes) if (v.path.equals(path)) return true;
        return false;
    }

    static boolean inside(String path, String root) {
        return path.equals(root) || path.startsWith(root) && path.length() > root.length()
                && (root.endsWith("/") || path.charAt(root.length()) == '/');
    }

    static boolean insideAny(String path, List<String> roots) {
        for (String r : roots) if (inside(path, r)) return true;
        return false;
    }

    static String name(String path) { return path.substring(path.lastIndexOf('/') + 1); }

    static String parent(String path) {
        int at = path.lastIndexOf('/');
        return at <= 0 ? "/" : path.substring(0, at);
    }

    static String suffix(String name) {
        int dot = name.lastIndexOf('.');
        return dot <= 0 ? "" : name.substring(dot + 1).toLowerCase(Locale.ROOT);
    }

    /** Folders where Android keeps the private data of other apps. */
    static List<String> appData() {
        List<String> out = new ArrayList<>();
        for (Volume v : volumes) {
            out.add(v.path + "/Android/data");
            out.add(v.path + "/Android/obb");
        }
        return out;
    }

    static boolean skipped(String path) {
        for (String part : path.split("/")) if (SKIP.contains(part.toLowerCase(Locale.ROOT))) return true;
        return false;
    }

    /** A full, link-free path on a mounted volume. */
    static String safe(String value, boolean directory) throws IOException {
        if (value == null || !value.startsWith("/") || value.indexOf('\0') >= 0) throw new U.Bad("请使用完整的本机路径");
        if (value.contains("//") || value.contains("/./") || value.contains("/../") || value.endsWith("/.") || value.endsWith("/.."))
            throw new U.Bad("请使用完整的本机路径");
        String path = value.length() > 1 && value.endsWith("/") ? value.substring(0, value.length() - 1) : value;
        for (String alias : new String[]{"/sdcard", "/mnt/sdcard", "/storage/self/primary"})
            if (inside(path, alias))
                for (Volume v : volumes) if (!v.removable) { path = v.path + path.substring(alias.length()); break; }
        Volume volume = volumeOf(path);
        if (volume == null) throw new U.Bad("请选择手机存储或存储卡中的文件夹");
        // The chain of parents first: a link below must not be followed to find out.
        for (int at = volume.path.length(); at >= 0 && at < path.length(); ) {
            int next = path.indexOf('/', at + 1);
            String part = next < 0 ? path : path.substring(0, next);
            try {
                if (stat(part).link()) throw new U.Bad("路径包含符号链接");
            } catch (Missing e) {
                break;
            }
            at = next;
        }
        if (directory) {
            Sig s = find(path);
            if (s == null || !s.dir()) throw new U.Bad("文件夹不存在");
        }
        return path;
    }

    static final class Missing extends IOException {
        Missing() { super("文件不存在"); }
    }

    static IOException explain(ErrnoException e) {
        int n = e.errno;
        if (n == OsConstants.ENOENT || n == OsConstants.ENOTDIR) return new Missing();
        String m = n == OsConstants.EACCES || n == OsConstants.EPERM ? "没有访问权限"
                : n == OsConstants.ENOSPC ? "存储空间不足"
                : n == OsConstants.EXDEV ? "目标不在同一存储卷"
                : n == OsConstants.EROFS ? "存储卡为只读"
                : n == OsConstants.EBUSY ? "文件正被占用"
                : n == OsConstants.EIO ? "存储设备读取失败" : "文件操作失败（" + OsConstants.errnoName(n) + "）";
        return new IOException(m, e);
    }

    private static Sig from(StructStat s) {
        Sig x = new Sig();
        x.dev = s.st_dev;
        x.ino = s.st_ino;
        x.size = s.st_size;
        x.mode = s.st_mode;
        x.blocks = s.st_blocks;
        x.links = s.st_nlink;
        x.mtime = Build.VERSION.SDK_INT >= 27 ? s.st_mtim.tv_sec * 1_000_000_000L + s.st_mtim.tv_nsec : s.st_mtime * 1_000_000_000L;
        return x;
    }

    static Sig stat(String path) throws IOException {
        try {
            return from(Os.lstat(path));
        } catch (ErrnoException e) {
            throw explain(e);
        }
    }

    /** Null when there is nothing at the path. */
    static Sig find(String path) throws IOException {
        try {
            return stat(path);
        } catch (Missing e) {
            return null;
        }
    }

    static boolean exists(String path) throws IOException { return find(path) != null; }

    static Sig stat(FileInputStream in) throws IOException {
        try {
            return from(Os.fstat(in.getFD()));
        } catch (ErrnoException e) {
            throw explain(e);
        }
    }

    static void check(Sig s, long size, long mtime) {
        if (s.size != size || s.mtime != mtime) throw new U.Bad("文件已变化，请重新扫描");
        if (!s.file() || s.links > 1) throw new U.Bad("仅处理普通文件");
    }

    static void check(Sig s, JSONObject row) {
        check(s, row.optLong("size"), Long.parseLong(row.optString("mtime")));
    }

    static FileInputStream open(String path) throws IOException {
        try {
            FileDescriptor fd = Os.open(path, OsConstants.O_RDONLY | OsConstants.O_NOFOLLOW, 0);
            return new Owned(fd);
        } catch (ErrnoException e) {
            if (e.errno == OsConstants.ELOOP) throw new U.Bad("跳过链接文件");
            throw explain(e);
        }
    }

    /** A stream that closes the descriptor it was given. */
    private static final class Owned extends FileInputStream {
        private final FileDescriptor fd;
        private boolean closed;
        Owned(FileDescriptor fd) { super(fd); this.fd = fd; }
        @Override public void close() throws IOException {
            synchronized (this) { if (closed) return; closed = true; }
            super.close();
            try { if (fd.valid()) Os.close(fd); } catch (ErrnoException ignored) { }
        }
    }

    static void rewind(FileInputStream in) throws IOException {
        try {
            Os.lseek(in.getFD(), 0, OsConstants.SEEK_SET);
        } catch (ErrnoException e) {
            throw explain(e);
        }
    }

    private static byte[] buffer(int i) {
        byte[][] b = BUFFERS.get();
        if (b[i] == null) b[i] = new byte[CHUNK];
        return b[i];
    }

    static String digest(FileInputStream in, U.Count read, U.Stop stop) throws IOException {
        rewind(in);
        MessageDigest h;
        try {
            h = MessageDigest.getInstance("SHA-256");
        } catch (java.security.NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
        byte[] b = buffer(0);
        while (true) {
            if (stop != null && stop.now()) throw new U.Stopped();
            int n = in.read(b);
            if (n < 0) return U.hex(h.digest());
            h.update(b, 0, n);
            if (read != null) read.add(n);
        }
    }

    private static int fill(FileInputStream in, byte[] b) throws IOException {
        int at = 0;
        while (at < b.length) {
            int n = in.read(b, at, b.length - at);
            if (n < 0) break;
            at += n;
        }
        return at;
    }

    static boolean equal(FileInputStream a, FileInputStream b, U.Count read, U.Stop stop) throws IOException {
        rewind(a);
        rewind(b);
        byte[] x = buffer(0), y = buffer(1);
        while (true) {
            if (stop != null && stop.now()) throw new U.Stopped();
            int n = fill(a, x), m = fill(b, y);
            if (read != null) read.add(n + m);
            if (n != m) return false;
            if (n == 0) return true;
            if (n == x.length ? !java.util.Arrays.equals(x, y)
                    : java.nio.ByteBuffer.wrap(x, 0, n).compareTo(java.nio.ByteBuffer.wrap(y, 0, n)) != 0) return false;
        }
    }

    /** rename() replaces what is there, so the new name is claimed first with an empty file
     *  that can only be created when the name is free. */
    static void move(String source, String target) throws IOException {
        safe(target, false);
        FileDescriptor claim;
        try {
            claim = Os.open(target, OsConstants.O_WRONLY | OsConstants.O_CREAT | OsConstants.O_EXCL, 0660);
        } catch (ErrnoException e) {
            if (e.errno == OsConstants.EEXIST) throw new IOException("目标已存在，不会覆盖");
            throw explain(e);
        }
        try { Os.close(claim); } catch (ErrnoException ignored) { }
        try {
            Os.rename(source, target);
        } catch (ErrnoException e) {
            Sig left = find(target);
            if (left != null && left.file() && left.size == 0 && exists(source)) new File(target).delete();
            throw explain(e);
        }
    }

    static String binFolder(String root) throws IOException {
        String folder = safe(root + "/" + BIN, false);
        File dir = new File(folder);
        if (dir.mkdir()) {
            new File(dir, MARKER).createNewFile();
            new File(dir, ".nomedia").createNewFile();
        } else {
            Sig s = find(folder);
            if (s == null) throw new IOException("这个文件夹不能写入");
            if (!s.dir() || !new File(dir, MARKER).isFile()) throw new U.Bad("目录下有同名文件夹，无法建立软件回收站");
        }
        return folder;
    }

    /** A new name on every move, so an older confirmation can never match. */
    static String binTarget(String source, List<String> roots) throws IOException {
        for (String root : roots)
            if (inside(source, root)) {
                String folder = binFolder(root);
                if (stat(source).dev != stat(folder).dev) throw new U.Bad("源文件和软件回收站不在同一存储卷，已停止移动");
                return folder + "/" + U.id() + ".bin";
            }
        throw new U.Bad("路径超出扫描范围");
    }

    /** Where a single file goes: the analysed folder, a bin already above it, or the volume. */
    static String[] binNear(String source, List<String> roots) throws IOException {
        Volume volume = volumeOf(source);
        if (volume == null) throw new U.Bad("请选择手机存储或存储卡中的文件");
        List<String> above = new ArrayList<>();
        for (String p = parent(source); inside(p, volume.path); p = parent(p)) above.add(0, p);
        List<String> order = new ArrayList<>();
        for (String p : above) if (roots.contains(p)) order.add(p);
        for (String p : above) if (new File(p + "/" + BIN, MARKER).isFile()) order.add(p);
        order.addAll(above);
        Exception problem = null;
        for (String root : order) {
            try {
                return new String[]{root, binTarget(source, List.of(root))};
            } catch (IOException | U.Bad e) {
                problem = e;
            }
        }
        throw new IOException(U.msg(problem));
    }
}
