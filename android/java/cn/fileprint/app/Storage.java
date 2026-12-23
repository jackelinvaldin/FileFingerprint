package cn.fileprint.app;

import org.json.JSONObject;

import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/** Where the space goes. Reads folder entries only, never file contents. */
final class Storage {
    // The same groups and order as frontend/src/lib/fileTypes.js and space.js.
    private static final String[][] KINDS = {
            {"doc", "pdf doc docx xls xlsx ppt pptx txt csv md rtf odt ods odp wps et epub"},
            {"image", "jpg jpeg png gif bmp webp tif tiff heic heif avif svg ico raw dng"},
            {"video", "mp4 m4v mov mkv avi flv webm wmv mpg mpeg m2ts rmvb 3gp"},
            {"audio", "mp3 wav flac m4a aac ogg opus wma aiff ape amr mid"},
            {"archive", "zip rar 7z tar gz bz2 xz tgz zst cab"},
            {"code", "c cpp h hpp cs java py js ts tsx jsx vue html css sql go rs php swift kt rb json xml yaml yml mjs sh ps1"},
            {"app", "apk apks apkm xapk aab obb dex so odex exe dll msi jar"},
            {"other", ""}};
    static final int K = KINDS.length, OTHER = K - 1, BIG = 1000;
    private static final Map<String, Integer> KIND_OF = new HashMap<>();
    static {
        for (int i = 0; i < K; i++) for (String x : KINDS[i][1].split(" ")) if (!x.isEmpty()) KIND_OF.put(x, i);
    }

    private static int kind(String id) {
        for (int i = 0; i < K; i++) if (KINDS[i][0].equals(id)) return i;
        return -1;
    }

    private static final class Folder {
        final int node; final String path;
        Folder(int n, String p) { node = n; path = p; }
    }

    /** A folder tree in flat columns. */
    static final class Job {
        String id = "", error = "";
        volatile String status = "idle", current = "";
        List<String> roots = List.of();
        boolean all;
        Map<String, Fs.Volume> volumes = new HashMap<>();
        volatile boolean stop;
        long started = System.nanoTime();
        double elapsed;
        int links, denied;
        final Set<String> moved = new HashSet<>();
        final Map<String, Object> cache = new HashMap<>();
        // Folders. Node 0 is the only root or stands above several of them.
        final List<String> names = new ArrayList<>();
        int[] parent = new int[1024], child = new int[1024], sibling = new int[1024], folders = new int[1024], first = new int[1024], number = new int[1024];
        long[] bytes = new long[1024 * K];
        int[] files = new int[1024 * K];
        final Set<Integer> blocked = new HashSet<>();
        final List<Integer> rootNodes = new ArrayList<>();
        // Files. Those of one folder lie next to each other.
        String[] text = new String[8192];
        long[] size = new long[8192], written = new long[8192];
        byte[] type = new byte[8192];
        int[] owner = new int[8192];
        int count;
        final Set<Long> seen = new HashSet<>();

        int folder(String name, int above) {
            int n = names.size();
            names.add(name);
            if (n == parent.length) {
                int m = n * 2;
                parent = Arrays.copyOf(parent, m); child = Arrays.copyOf(child, m); sibling = Arrays.copyOf(sibling, m);
                folders = Arrays.copyOf(folders, m); first = Arrays.copyOf(first, m); number = Arrays.copyOf(number, m);
                bytes = Arrays.copyOf(bytes, m * K); files = Arrays.copyOf(files, m * K);
            }
            parent[n] = above;
            child[n] = -1;
            sibling[n] = above >= 0 ? child[above] : -1;
            if (above >= 0) child[above] = n;
            return n;
        }

        void run() {
            List<Folder> start = new ArrayList<>();
            synchronized (this) {
                if (roots.size() > 1) folder("", -1);
                for (String r : roots) {
                    int n = folder(r, names.isEmpty() ? -1 : 0);
                    rootNodes.add(n);
                    start.add(new Folder(n, r));
                }
            }
            String end = "complete";
            try {
                Walk.<Folder>run(start, () -> stop, this::read);
            } catch (Throwable e) {
                error = U.msg(e);
                end = "failed";
            }
            synchronized (this) {
                seen.clear();
                cache.clear();
                current = "";
                elapsed = (System.nanoTime() - started) / 1e9;
                status = stop ? "cancelled" : end;
            }
            Work.changed();
        }

        private void read(Folder f, Walk.Found<Folder> next) {
            current = f.path;
            String[] list = Fs.list(f.path);
            if (list == null) {
                synchronized (this) { denied++; blocked.add(f.node); }
                return;
            }
            int n = 0, skipped = 0;
            long[] sizes = new long[list.length], dates = new long[list.length], ids = new long[list.length];
            byte[] kinds = new byte[list.length];
            List<String> below = new ArrayList<>();
            for (String name : list) {
                if (stop) return;
                try {
                    Fs.Sig s = Fs.stat(f.path + "/" + name);
                    if (s.dir()) { below.add(name); continue; }
                    if (!s.file()) { skipped++; continue; }
                    Integer k = KIND_OF.get(Fs.suffix(name));
                    kinds[n] = (byte) (k == null ? OTHER : k);
                    sizes[n] = s.blocks > 0 ? s.blocks * 512 : s.size;
                    dates[n] = s.mtime;
                    ids[n] = s.links > 1 ? s.ino : 0;
                    list[n++] = name;
                } catch (IOException ignored) { }
            }
            synchronized (this) {
                links += skipped;
                while (count + n > size.length) {
                    int m = size.length * 2;
                    text = Arrays.copyOf(text, m); size = Arrays.copyOf(size, m); written = Arrays.copyOf(written, m);
                    type = Arrays.copyOf(type, m); owner = Arrays.copyOf(owner, m);
                }
                first[f.node] = count;
                number[f.node] = n;
                long[] add = new long[K];
                int[] more = new int[K];
                for (int i = 0; i < n; i++) {
                    if (ids[i] != 0 && !seen.add(ids[i])) sizes[i] = 0;   // a further name of the same data
                    text[count] = list[i];
                    size[count] = sizes[i];
                    written[count] = dates[i];
                    type[count] = kinds[i];
                    owner[count++] = f.node;
                    add[kinds[i]] += sizes[i];
                    more[kinds[i]]++;
                }
                for (String name : below) next.add(new Folder(folder(name, f.node), f.path + "/" + name));
                for (int up = f.node; up >= 0; up = parent[up]) {
                    for (int k = 0; k < K; k++) if (more[k] > 0) { files[up * K + k] += more[k]; bytes[up * K + k] += add[k]; }
                    folders[up] += below.size();
                }
            }
        }

        long total(int node) {
            long t = 0;
            for (int k = 0; k < K; k++) t += bytes[node * K + k];
            return t;
        }

        int amount(int node) {
            int t = 0;
            for (int k = 0; k < K; k++) t += files[node * K + k];
            return t;
        }

        String path(int node) {
            StringBuilder s = new StringBuilder();
            for (; node >= 0; node = parent[node]) {
                String n = names.get(node);
                if (!n.isEmpty()) s.insert(0, s.length() > 0 ? n + "/" : n);
            }
            return s.toString();
        }

        synchronized JSONObject summary() {
            long used = 0, measured = 0;
            boolean exact = !rootNodes.isEmpty();
            for (int n : rootNodes) {
                Fs.Volume v = volumes.get(names.get(n));
                if (v == null) exact = false;
                else { used += v.used(); measured += total(n); }
            }
            boolean running = status.equals("running");
            // System and app data cannot be read here, so the share of used space is only a hint.
            Integer percent = running ? null : 100;
            return U.obj("id", id, "status", status, "error", error, "roots", roots, "all", all, "files", count, "folders", names.isEmpty() ? 0 : folders[0],
                    "links", links, "denied", denied, "cloud", 0, "current", current, "moved", moved.size(), "percent", percent, "measured", measured, "used", exact ? used : 0,
                    "elapsed", Math.round((running ? (System.nanoTime() - started) / 1e9 : elapsed) * 10) / 10.0);
        }

        synchronized JSONObject view(int node, int limit) {
            if (node >= names.size()) throw new U.Bad("分析结果已变化，请重新分析");
            String key = "rows" + node;
            // Size, then a folder before a file, then age.
            long[][] rows = (long[][]) cache.get(key);
            if (rows == null) {
                List<long[]> all = new ArrayList<>();
                for (int c = child[node]; c >= 0; c = sibling[c]) all.add(new long[]{total(c), 0, c});
                for (int i = first[node]; i < first[node] + number[node]; i++) all.add(new long[]{size[i], 1, i});
                all.sort((a, b) -> a[0] != b[0] ? Long.compare(b[0], a[0]) : a[1] != b[1] ? Long.compare(a[1], b[1]) : Long.compare(a[2], b[2]));
                rows = all.toArray(new long[0][]);
                keep(key, rows);
            }
            List<JSONObject> items = new ArrayList<>(), crumbs = new ArrayList<>(), kinds = new ArrayList<>();
            long rest = 0;
            for (int r = 0; r < rows.length; r++) {
                int i = (int) rows[r][2];
                if (r >= limit) { rest += rows[r][0]; continue; }
                if (rows[r][1] == 1) items.add(U.obj("id", "f" + i, "file", true, "name", text[i], "size", size[i], "kind", KINDS[type[i]][0]));
                else {
                    Fs.Volume v = volumes.get(names.get(i));
                    items.add(U.obj("id", "d" + i, "file", false, "name", names.get(i), "size", rows[r][0], "node", i, "files", amount(i),
                            "denied", blocked.contains(i), "label", v == null ? "" : v.label));
                }
            }
            for (int at = node; at >= 0; at = parent[at]) crumbs.add(0, U.obj("node", at, "name", names.get(at)));
            for (int k = 0; k < K; k++) kinds.add(U.obj("id", KINDS[k][0], "size", bytes[node * K + k], "files", files[node * K + k]));
            String path = path(node);
            JSONObject volume = null, disk = null;
            Fs.Volume own = volumes.get(path);
            if (own != null) volume = U.obj("total", own.total, "free", own.free, "used", own.used());
            else if (path.isEmpty() && all) {
                long t = 0, f = 0;
                for (Fs.Volume v : volumes.values()) { t += v.total; f += v.free; }
                volume = U.obj("total", t, "free", f, "used", t - f);
            }
            for (Fs.Volume v : volumes.values()) if (!path.isEmpty() && Fs.inside(path, v.path)) disk = U.obj("letter", v.label, "total", v.total);
            return U.obj("node", node, "path", path, "crumbs", crumbs, "size", total(node), "folders", folders[node], "files", amount(node), "count", rows.length,
                    "items", items, "rest", rest, "denied", blocked.contains(node), "kinds", kinds, "volume", volume, "disk", disk);
        }

        private void keep(String key, Object value) {
            if (status.equals("running")) return;
            if (cache.size() > 24) cache.clear();
            cache.put(key, value);
        }

        synchronized JSONObject largest(int node, String kind, int days, int offset, int limit) {
            if (node >= names.size()) throw new U.Bad("分析结果已变化，请重新分析");
            String key = "files" + node + "," + kind + "," + days;
            Object[] hit = (Object[]) cache.get(key);
            if (hit == null) {
                boolean[] below = new boolean[names.size()];
                below[node] = true;
                for (int i = node + 1; i < below.length; i++) below[i] = below[parent[i]];
                int k = kind.isEmpty() ? -1 : kind(kind), total = 0;
                long before = days > 0 ? (System.currentTimeMillis() - days * 86_400_000L) * 1_000_000 : Long.MAX_VALUE, sum = 0;
                java.util.PriorityQueue<Integer> big = new java.util.PriorityQueue<>((a, b) -> size[a] != size[b] ? Long.compare(size[a], size[b]) : Integer.compare(b, a));
                for (int i = 0; i < count; i++) {
                    if (!below[owner[i]] || k >= 0 && type[i] != k || written[i] >= before) continue;
                    total++;
                    sum += size[i];
                    if (big.size() < BIG) big.add(i);
                    else if (size[i] > size[big.peek()]) { big.poll(); big.add(i); }
                }
                List<Integer> list = new ArrayList<>(big);
                list.sort((a, b) -> size[a] != size[b] ? Long.compare(size[b], size[a]) : Integer.compare(a, b));
                hit = new Object[]{list, total, sum};
                keep(key, hit);
            }
            @SuppressWarnings("unchecked") List<Integer> list = (List<Integer>) hit[0];
            List<JSONObject> rows = new ArrayList<>();
            for (int i = offset; i < Math.min(list.size(), offset + limit); i++) rows.add(row(list.get(i)));
            return U.obj("files", rows, "listed", list.size(), "total", hit[1], "size", hit[2]);
        }

        synchronized JSONObject row(int i) {
            return U.obj("id", "f" + i, "name", text[i], "path", path(owner[i]) + "/" + text[i], "size", size[i], "kind", KINDS[type[i]][0], "mtime", String.valueOf(written[i]));
        }

        /** The node of a measured folder, or -1. */
        synchronized int find(String path) {
            for (int node : rootNodes) {
                String root = names.get(node);
                if (!Fs.inside(path, root)) continue;
                if (path.equals(root)) return node;
                for (String part : path.substring(root.length() + 1).split("/")) {
                    int c = child[node];
                    while (c >= 0 && !names.get(c).equalsIgnoreCase(part)) c = sibling[c];
                    node = c;
                    if (c < 0) break;
                }
                return node;
            }
            return -1;
        }
    }

    /** Places that often grow unnoticed, with what can be done about them. */
    private static final String[][] PLACES = {
            {"下载", "Download", "安装包和旧资料常留在这里"},
            {"相机", "DCIM/Camera", "照片和录像，可先备份再清理"},
            {"截图", "Pictures/Screenshots", "用完的截图可以清理"},
            {"截图", "DCIM/Screenshots", "用完的截图可以清理"},
            {"录屏", "Movies/ScreenRecorder", "屏幕录像通常很大"},
            {"录屏", "DCIM/ScreenRecorder", "屏幕录像通常很大"},
            {"微信保存", "Pictures/WeiXin", "从聊天中保存的图片和视频"},
            {"微信下载", "Download/WeiXin", "从聊天中保存的文件"},
            {"微信旧数据", "tencent/MicroMsg", "请在微信的“存储空间”中清理"},
            {"QQ 文件", "Download/QQ", "从聊天中保存的文件"},
            {"QQ 旧数据", "tencent/QQfile_recv", "从聊天中接收的文件"},
            {"影片", "Movies", "视频占用空间较多"},
            {"音乐", "Music", "本地音乐"},
            {"录音", "Recordings", "通话录音和语音备忘"},
            {"Telegram", "Telegram", "请在 Telegram 的存储设置中清理"},
            {"应用媒体", "Android/media", "聊天应用的媒体文件，请在对应应用中清理"},
            {"应用数据", "Android/data", "各应用的数据，请在系统设置中按应用清理"},
            {"游戏数据包", "Android/obb", "卸载对应游戏后由系统移除"},
            {"相册缩略图", "DCIM/.thumbnails", "由系统相册生成，可在相册中清理"}};

    private final Engine engine;
    private volatile Job job = new Job();

    static final class Transfer {
        final String id = U.id();
        volatile String status = "running", name = "";
        volatile int done;
        final java.util.concurrent.atomic.AtomicLong bytes = new java.util.concurrent.atomic.AtomicLong();
        int count;
        long total;
        final List<JSONObject> results = new ArrayList<>();
        volatile boolean stop;
    }
    volatile Transfer transfer;

    Storage(Engine e) { engine = e; }

    static List<JSONObject> drives(android.content.Context c) {
        List<JSONObject> out = new ArrayList<>();
        for (Fs.Volume v : Fs.refresh(c))
            out.add(U.obj("path", v.path, "letter", v.label, "label", v.label, "fs", "", "removable", v.removable, "total", v.total, "free", v.free, "used", v.used()));
        return out;
    }

    synchronized String start(List<String> wanted, boolean all) throws IOException {
        if (all && !wanted.isEmpty()) throw new U.Bad("分析整台设备时不能同时指定文件夹");
        List<String> roots = new ArrayList<>();
        List<Fs.Volume> volumes = Fs.refresh(engine.context);
        if (all) for (Fs.Volume v : volumes) roots.add(v.path);
        for (String value : wanted) {
            String p = Fs.safe(value, true);
            if (Fs.insideAny(p, roots)) continue;
            roots.removeIf(x -> Fs.inside(x, p));
            roots.add(p);
        }
        if (roots.isEmpty()) throw new U.Bad("请选择要分析的存储空间或文件夹");
        if (job.status.equals("running")) throw new U.Bad("已有分析正在进行，请先停止或等待完成");
        if (moving()) throw new U.Bad("正在移动文件，请稍候");
        Job j = new Job();
        j.id = U.id();
        j.roots = roots;
        j.all = all;
        for (Fs.Volume v : volumes) j.volumes.put(v.path, v);
        j.status = "running";
        job = j;
        transfer = null;
        new Thread(j::run, "storage").start();
        Work.changed();
        return j.id;
    }

    boolean running() { return job.status.equals("running"); }
    int found() { return job.count; }
    boolean moving() { Transfer t = transfer; return t != null && t.status.equals("running"); }
    void stop() { job.stop = true; Transfer t = transfer; if (t != null) t.stop = true; }

    private Job current(String id) {
        Job j = job;
        if (j.id.isEmpty() || !j.id.equals(id)) throw new U.Bad("分析结果已变化，请重新分析");
        return j;
    }

    JSONObject state(int node, int limit) {
        Job j = job;
        JSONObject info = j.summary(), view = null;
        if (!j.id.isEmpty() && !j.names.isEmpty()) {
            view = j.view(node, limit);
            String path = view.optString("path");
            U.put(view, "system", path.isEmpty() || fixed(path));
        }
        return U.put(info, "view", view);
    }

    boolean cancel(String id) {
        Job j = current(id);
        if (!j.status.equals("running")) return false;
        j.stop = true;
        return true;
    }

    synchronized void clear() {
        if (moving()) throw new U.Bad("正在移动文件，请稍候");
        Job old = job;
        job = new Job();
        transfer = null;
        old.stop = true;
    }

    /** Data of other apps is shown, never moved. */
    static boolean fixed(String path) {
        if (Fs.skipped(path) || Fs.insideAny(path, Fs.appData())) return true;
        for (Fs.Volume v : Fs.volumes()) if (path.equals(v.path + "/Android") || path.startsWith(v.path + "/Android/") && !path.startsWith(v.path + "/Android/media/")) return true;
        return false;
    }

    JSONObject files(String id, int node, String kind, int days, int offset, int limit) {
        if (!kind.isEmpty() && kind(kind) < 0) throw new U.Bad("文件类型无效");
        JSONObject data = current(id).largest(node, kind, days, offset, limit);
        for (int i = 0; i < data.optJSONArray("files").length(); i++) {
            JSONObject row = data.optJSONArray("files").optJSONObject(i);
            String state = "ready";
            if (fixed(row.optString("path"))) state = "system";
            else try {
                Fs.Sig s = Fs.find(row.optString("path"));
                state = s == null ? "gone" : !s.file() || s.links > 1 ? "system" : "ready";
            } catch (IOException e) {
                state = "system";
            }
            U.put(row, "state", state);
        }
        return data;
    }

    List<JSONObject> places(String id) {
        Job j = current(id);
        List<JSONObject> out = new ArrayList<>();
        for (Fs.Volume v : j.volumes.values())
            for (String[] p : PLACES) {
                int node = j.find(v.path + "/" + p[1]);
                if (node < 0) continue;
                long size;
                synchronized (j) { size = j.total(node); }
                if (size >= 32L << 20) out.add(U.obj("label", v.removable ? p[0] + "（" + v.label + "）" : p[0], "path", v.path + "/" + p[1], "note", p[2], "size", size, "node", node));
            }
        out.sort((a, b) -> Long.compare(b.optLong("size"), a.optLong("size")));
        return out;
    }

    private static int index(Job j, String item) {
        if (item == null || !item.matches("[df][0-9]{1,9}")) throw new U.Bad("文件不在当前分析结果中");
        int i = Integer.parseInt(item.substring(1));
        if (i >= (item.charAt(0) == 'd' ? j.names.size() : j.count)) throw new U.Bad("文件不在当前分析结果中");
        return i;
    }

    String path(String id, String item) {
        Job j = current(id);
        int i = index(j, item);
        synchronized (j) { return item.charAt(0) == 'd' ? j.path(i) : j.path(j.owner[i]) + "/" + j.text[i]; }
    }

    JSONObject move(String id, List<String> items, String confirm) throws IOException {
        if (!"移到回收站".equals(confirm)) throw new U.Bad("请确认移到回收站");
        Job j = current(id);
        if (j.status.equals("running")) throw new U.Bad("请等待分析完成，或先停止分析");
        if (items.isEmpty() || items.size() > 200 || new HashSet<>(items).size() != items.size()) throw new U.Bad("一次可以移动 1 到 200 个文件");
        Transfer t = new Transfer();
        List<Object[]> wanted = new ArrayList<>();
        for (String item : items) {
            String path = path(id, item);
            if (item.charAt(0) != 'f') throw new U.Bad("只能移动单个文件");
            if (fixed(path)) throw new U.Bad("应用数据不能移动");
            long size = Fs.stat(path).size;
            t.total += size;
            wanted.add(new Object[]{item, path, j.written[index(j, item)]});
        }
        t.count = wanted.size();
        synchronized (this) {
            if (moving()) throw new U.Bad("正在移动文件，请稍候");
            if (!engine.lock.take()) throw new U.Bad("已有任务正在执行");
            transfer = t;
        }
        new Thread(() -> {
            String batch = U.id();
            try {
                for (Object[] w : wanted) {
                    if (t.stop) break;
                    String path = (String) w[1];
                    t.name = Fs.name(path);
                    JSONObject r;
                    try {
                        String entry = engine.isolate(batch, path, (long) w[2], j.roots, t.bytes::addAndGet, () -> t.stop);
                        synchronized (j) { j.moved.add((String) w[0]); }
                        r = U.obj("id", w[0], "path", path, "ok", true, "entry", entry);
                    } catch (U.Stopped e) {
                        break;
                    } catch (Exception e) {
                        r = U.obj("id", w[0], "path", path, "ok", false, "error", U.msg(e));
                    }
                    synchronized (t.results) { t.results.add(r); }
                    t.done++;
                }
            } finally {
                t.status = t.stop ? "cancelled" : "complete";
                engine.lock.give();
            }
        }, "storage-move").start();
        Work.changed();
        return transferState();
    }

    JSONObject transferState() {
        Transfer t = transfer;
        if (t == null) return U.obj("status", "idle");
        String status = t.status;
        List<JSONObject> results;
        synchronized (t.results) { results = new ArrayList<>(t.results); }
        return U.obj("id", t.id, "status", status, "done", t.done, "bytes", t.bytes.get(), "count", t.count, "total", t.total, "name", t.name, "results", results);
    }

    JSONObject stopMoving() {
        Transfer t = transfer;
        if (t != null) t.stop = true;
        return transferState();
    }
}
