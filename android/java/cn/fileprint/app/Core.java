package cn.fileprint.app;

import android.Manifest;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.media.MediaScannerConnection;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.DocumentsContract;
import android.webkit.MimeTypeMap;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/** Everything behind the page, and the requests the page can make. */
final class Core {
    static final String VERSION = "3.3.0";
    private static Core one;

    final Context context;
    final Engine engine;
    final Pages pages;
    final Ai ai;
    final Finder finder = new Finder();
    final Storage storage;
    final Preview preview;
    private boolean reconciled;

    static synchronized Core get(Context c) {
        if (one == null) one = new Core(c.getApplicationContext());
        return one;
    }

    static Core running() { return one; }

    private Core(Context c) {
        context = c;
        Fs.init(c);
        engine = new Engine(c);
        ai = engine.ai = new Ai(engine);
        pages = new Pages(engine);
        storage = new Storage(engine);
        preview = new Preview(this);
    }

    // --- the phone -----------------------------------------------------------------

    static boolean access(Context c) {
        if (Build.VERSION.SDK_INT >= 30) return Environment.isExternalStorageManager();
        return c.checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED;
    }

    /** Albums and other apps learn about a file that moved. */
    static void media(Context c, String path) {
        MediaScannerConnection.scanFile(c, new String[]{path}, null, null);
    }

    SharedPreferences prefs() { return context.getSharedPreferences("look", Context.MODE_PRIVATE); }

    JSONObject display() {
        JSONObject d = U.obj("scale", 100, "motion", true, "mode", "auto", "theme", "ocean", "sound", false, "fireworks", true, "haptic", true);
        String saved = prefs().getString("display", null);
        if (saved != null) {
            JSONObject s = U.parse(saved);
            for (java.util.Iterator<String> it = s.keys(); it.hasNext(); ) { String k = it.next(); if (d.has(k)) U.put(d, k, s.opt(k)); }
        }
        return d;
    }

    private JSONObject display(JSONObject in) {
        int scale = in.optInt("scale", 100);
        if (scale < 100 || scale > 130 || !Set.of("auto", "light", "dark").contains(in.optString("mode", "auto")) || Look.of(in.optString("theme", "ocean")) == null)
            throw new U.Bad("显示设置无效");
        JSONObject d = display();
        for (String k : new String[]{"scale", "motion", "mode", "theme", "sound", "fireworks", "haptic"}) if (in.has(k)) U.put(d, k, in.opt(k));
        prefs().edit().putString("display", d.toString()).apply();
        return d;
    }

    private void launch(Intent i) {
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        context.startActivity(i);
    }

    /** Opens the folder in the file manager of the phone. Not every phone has one that can,
     *  so the path also goes to the clipboard then. */
    private JSONObject reveal(String path) throws IOException {
        Fs.Sig s = Fs.find(Fs.safe(path, false));
        if (s == null) throw new U.Bad("文件已移动或删除，请重新查找");
        String folder = s.dir() ? path : Fs.parent(path);
        Fs.Volume v = Fs.volumeOf(folder);
        if (v != null) {
            String volume = v.path.startsWith("/storage/emulated/") ? "primary" : Fs.name(v.path);
            String id = volume + ":" + (folder.length() > v.path.length() ? folder.substring(v.path.length() + 1) : "");
            Uri uri = DocumentsContract.buildDocumentUri("com.android.externalstorage.documents", id);
            Intent i = new Intent(Intent.ACTION_VIEW).setDataAndType(uri, DocumentsContract.Document.MIME_TYPE_DIR).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            try {
                launch(i);
                return U.obj("ok", true);
            } catch (RuntimeException ignored) { }
        }
        context.getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("路径", path));
        return U.obj("ok", true, "copied", true);
    }

    static String mime(String name) {
        String m = MimeTypeMap.getSingleton().getMimeTypeFromExtension(Fs.suffix(name));
        return m == null ? "application/octet-stream" : m;
    }

    private JSONObject open(JSONObject in) throws IOException {
        List<String> paths = Engine.strings(in.opt("paths"));
        if (paths.isEmpty() || paths.size() > 50) throw new U.Bad("请选择 1 到 50 个文件");
        ArrayList<Uri> uris = new ArrayList<>();
        for (String p : paths) {
            Fs.Sig s = Fs.find(Fs.safe(p, false));
            if (s == null || !s.file()) throw new U.Bad("文件已移动或删除，请重新查找");
            uris.add(Files.uri(p));
        }
        Intent i;
        String type = mime(paths.get(0));
        if (!in.optBoolean("share")) i = new Intent(Intent.ACTION_VIEW).setDataAndType(uris.get(0), type);
        else if (uris.size() == 1) i = new Intent(Intent.ACTION_SEND).setType(type).putExtra(Intent.EXTRA_STREAM, uris.get(0));
        else i = new Intent(Intent.ACTION_SEND_MULTIPLE).setType("*/*").putParcelableArrayListExtra(Intent.EXTRA_STREAM, uris);
        ClipData clip = ClipData.newRawUri("", uris.get(0));
        for (int k = 1; k < uris.size(); k++) clip.addItem(new ClipData.Item(uris.get(k)));
        i.setClipData(clip);
        i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        try {
            launch(in.optBoolean("share") ? Intent.createChooser(i, null).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION) : i);
        } catch (RuntimeException e) {
            throw new U.Bad("手机上没有能打开此文件的应用");
        }
        return U.obj("ok", true);
    }

    private JSONObject export(String task) throws IOException {
        File folder = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
        if (!folder.isDirectory() && !folder.mkdirs()) throw new IOException("无法写入下载文件夹");
        byte[] text = Report.write(engine, ai, task).getBytes(StandardCharsets.UTF_8);
        File f = new File(folder, "文件指纹报告_" + new SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(new Date()) + ".csv");
        for (int i = 2; !f.createNewFile(); i++) f = new File(folder, f.getName().replaceAll("(_\\d+)?\\.csv$", "_" + i + ".csv"));
        try (FileOutputStream out = new FileOutputStream(f)) { out.write(text); }
        media(context, f.getPath());
        return U.obj("path", f.getPath());
    }

    /** Folders below a path, for choosing one inside the app. */
    private JSONObject folders(String path) throws IOException {
        List<JSONObject> out = new ArrayList<>();
        if (path.isEmpty()) {
            for (Fs.Volume v : Fs.refresh(context)) {
                out.add(U.obj("name", v.label, "path", v.path, "volume", true, "free", v.free, "total", v.total));
            }
            List<JSONObject> quick = new ArrayList<>();
            String base = Fs.volumes().isEmpty() ? null : Fs.volumes().get(0).path;
            if (base != null) for (String[] q : new String[][]{{"下载", "Download"}, {"相机", "DCIM"}, {"图片", "Pictures"}, {"文档", "Documents"}, {"影片", "Movies"}, {"音乐", "Music"},
                    {"微信", "Pictures/WeiXin"}, {"微信下载", "Download/WeiXin"}, {"QQ", "Download/QQ"}})
                if (new File(base, q[1]).isDirectory()) quick.add(U.obj("name", q[0], "path", base + "/" + q[1]));
            return U.obj("path", "", "folders", out, "quick", quick);
        }
        String p = Fs.safe(path, true);
        String[] list = Fs.list(p);
        if (list == null) throw new U.Bad("安卓不允许读取这个文件夹");
        for (String name : list) {
            File f = new File(p, name);
            if (!f.isDirectory() || Fs.SKIP.contains(name.toLowerCase(Locale.ROOT))) continue;
            String[] below = Fs.list(f.getPath());
            out.add(U.obj("name", name, "path", f.getPath(), "count", below == null ? -1 : below.length));
        }
        out.sort((a, b) -> {
            boolean x = a.optString("name").startsWith("."), y = b.optString("name").startsWith(".");
            return x != y ? (x ? 1 : -1) : a.optString("name").compareToIgnoreCase(b.optString("name"));
        });
        Fs.Volume v = Fs.volumeOf(p);
        return U.obj("path", p, "root", v.path, "label", v.label, "up", p.equals(v.path) ? "" : Fs.parent(p), "folders", out);
    }

    // --- requests ------------------------------------------------------------------

    private static final class Ask {
        final Uri uri; final List<String> at; final JSONObject body;
        Ask(String url, String text) { uri = Uri.parse("https://x/" + url); at = uri.getPathSegments(); body = U.parse(text); }
        String s(int i) { return i < at.size() ? at.get(i) : ""; }
        String q(String k, String other) { String v = uri.getQueryParameter(k); return v == null ? other : v; }
        int n(String k, int other, int lo, int hi) {
            try {
                int v = Integer.parseInt(q(k, String.valueOf(other)));
                if (v >= lo && v <= hi) return v;
            } catch (NumberFormatException ignored) { }
            throw new U.Bad("输入有误，请检查路径、数量和参数范围。");
        }
        String b(String k) { return U.s(body, k); }
    }

    /** JSON text for one request. Bad input and file errors come out as exceptions. */
    String handle(boolean post, String url, String text) throws IOException {
        Object v = route(post, new Ask(url.startsWith("/") ? url.substring(1) : url, text));
        if (v instanceof List<?> l) v = U.arr(l);
        return v.toString();
    }

    private Object route(boolean post, Ask r) throws IOException {
        String a = r.s(0), b = r.s(1), c = r.s(2), d = r.s(3);
        switch (a) {
            case "session": {
                boolean access = access(context);
                synchronized (this) {
                    if (access && !reconciled) { reconciled = true; Fs.refresh(context); engine.reconcile(); }
                }
                return U.obj("token", "", "version", VERSION, "data_dir", context.getFilesDir().getParent(), "desktop", false, "phone", true, "access", access,
                        "sdk", Build.VERSION.SDK_INT, "display", display(), "ai_task", ai.activity());
            }
            case "display": return display(r.body);
            case "folders": return folders(r.q("path", ""));
            case "open": return open(r.body);
            case "reveal": return reveal(r.b("path"));
            case "export": return export(r.b("task"));
            case "finder": return finder(post, r, b, c);
            case "storage": return storage(post, r, b);
            case "scans": return b.isEmpty() ? post ? U.obj("id", engine.start(r.body)) : engine.tasks() : scan(post, r, b, c, d);
            case "ai": return U.obj("task", ai.activity());
            case "history": {
                if (!"清空全部记录".equals(r.b("confirm"))) throw new U.Bad("请确认清空全部记录");
                engine.clearHistory();
                ai.clear();
                pages.clear();
                finder.clear();
                storage.clear();
                preview.clear();
                return U.obj("ok", true);
            }
            case "plans":
                if (b.isEmpty()) return engine.plan(r.b("task"), r.body.optJSONArray("selections"));
                if (!"移到回收站".equals(r.b("confirm"))) throw new U.Bad("请确认移到回收站");
                return engine.execute(b);
            case "bin":
                if (b.isEmpty()) return engine.quarantine();
                if (!c.equals("restore") && !c.equals("purge")) break;
                if (r.b("path") == null) throw new U.Bad("请刷新回收站后重新确认");
                return engine.restoreOrPurge(b, c.equals("restore"), r.b("rename"), r.b("path"), r.b("confirm"));
            case "operations": return engine.operations(null);
            default:
        }
        throw new U.Bad("不支持此操作");
    }

    private Object finder(boolean post, Ask r, String b, String c) throws IOException {
        if (b.isEmpty()) return finder.search(r.q("q", ""), r.q("extensions", ""), r.n("page", 1, 1, 1 << 24), r.n("limit", 50, 1, 200));
        if (b.equals("start")) return U.obj("id", finder.start(Engine.strings(r.body.opt("roots")), r.body.optBoolean("all")));
        if (b.equals("clear")) { finder.clear(); return U.obj("ok", true); }
        if (b.equals("files")) return reveal(finder.file(c).optString("path"));
        return U.obj("ok", finder.cancel(b));
    }

    private Object storage(boolean post, Ask r, String b) throws IOException {
        switch (b) {
            case "": return storage.state(r.n("node", 0, 0, Integer.MAX_VALUE), r.n("limit", 60, 1, 5000));
            case "drives": return Storage.drives(context);
            case "start": return U.obj("id", storage.start(Engine.strings(r.body.opt("roots")), r.body.optBoolean("all")));
            case "files": return storage.files(r.q("job", ""), r.n("node", 0, 0, Integer.MAX_VALUE), r.q("kind", ""), r.n("days", 0, 0, 36500), r.n("offset", 0, 0, 1 << 30), r.n("limit", 50, 1, 200));
            case "places": return storage.places(r.q("job", ""));
            case "clear": storage.clear(); return U.obj("ok", true);
            case "reveal": return reveal(storage.path(r.b("job"), r.b("id")));
            case "move":
                if (r.s(2).equals("stop")) return storage.stopMoving();
                return post ? storage.move(r.b("job"), Engine.strings(r.body.opt("ids")), r.b("confirm")) : storage.transferState();
            default: return U.obj("ok", storage.cancel(b));
        }
    }

    private Object scan(boolean post, Ask r, String tid, String c, String d) throws IOException {
        switch (c) {
            case "progress": {
                long until = System.nanoTime() + 420_000_000L;
                while (r.q("wait", "").equals("true") && engine.jobs.containsKey(tid) && System.nanoTime() < until) {
                    try { Thread.sleep(25); } catch (InterruptedException e) { break; }
                }
                JSONObject t = engine.task(tid);
                if (t == null) throw new U.Bad("任务不存在");
                return t;
            }
            case "results": return pages.groups(tid, r.n("page", 1, 1, 1 << 24), r.q("sort", "size"), r.q("q", ""));
            case "groups":
                if (r.s(4).equals("available")) return pages.active(tid, d);
                return pages.members(tid, d, r.n("offset", 0, 0, 1 << 30), r.q("q", ""));
            case "gallery": return pages.photos(tid, r.q("q", ""), r.n("offset", 0, 0, 1 << 30), r.n("limit", 48, 1, 100));
            case "photos": return pages.photos(tid, "", 0, 1 << 30).optJSONArray("files");
            case "errors": return engine.db.rows("SELECT * FROM errors WHERE task=? LIMIT 500", tid);
            case "cancel": {
                var stop = engine.jobs.get(tid);
                if (stop != null) stop.set(true);
                return U.obj("ok", stop != null);
            }
            case "similar": return engine.similar(tid, r.n("distance", 6, 0, 32));
            case "review": return engine.review(tid, r.b("a"), r.b("b"), r.body.optString("decision"), false);
            case "ai":
                switch (d) {
                    case "": return ai.status(tid);
                    case "start": return ai.start(tid);
                    case "cancel": return ai.cancel(tid);
                    case "learning": return ai.settings(tid, r.body.opt("enabled"), r.body.optBoolean("reset"));
                    case "review": engine.review(tid, r.b("a"), r.b("b"), r.body.optString("decision"), true); return ai.status(tid);
                    case "pair": return ai.choose(tid, r.b("a"), r.b("b"));
                    default:
                }
                break;
            default:
        }
        throw new U.Bad("不支持此操作");
    }

    // --- what is going on, for the notification --------------------------------------

    boolean busy() { return !engine.jobs.isEmpty() || ai.activity() != null || finder.running() || storage.running() || storage.moving() || engine.lock.busy(); }

    void stopAll() {
        for (var stop : engine.jobs.values()) stop.set(true);
        ai.stop();
        finder.stop();
        storage.stop();
    }

    /** Title, text, done and total of the running task. */
    Object[] doing() {
        for (String tid : engine.jobs.keySet()) {
            Engine.Progress p = engine.progress.get(tid);
            if (p == null) continue;
            String stage = switch (p.stage) {
                case "enumerate" -> "正在查找文件";
                case "hash" -> "正在计算文件指纹";
                case "verify" -> "正在逐字节核验";
                case "images" -> "正在识别相似图片";
                case "ai_load" -> "正在加载本机 AI 模型";
                case "ai_extract" -> "正在提取图片特征";
                case "ai_match" -> "正在比对画面内容";
                default -> "正在保存结果";
            };
            return new Object[]{p.ai ? "AI 图片扫描" : "常规扫描", stage + "，已找到 " + p.found.get() + " 个文件", p.processed.get(), p.stage.equals("enumerate") ? 0L : p.total.get()};
        }
        if (ai.activity() != null) return new Object[]{"AI 辅助识别", "正在比对画面内容", 0L, 0L};
        if (storage.moving()) { Storage.Transfer t = storage.transfer; return new Object[]{"正在移到回收站", t.done + " / " + t.count, (long) t.done, (long) t.count}; }
        if (storage.running()) return new Object[]{"存储分析", "已读取 " + storage.found() + " 个文件", 0L, 0L};
        if (finder.running()) return new Object[]{"快速查找", "已找到 " + finder.found() + " 个文件", 0L, 0L};
        return new Object[]{"文件指纹", "正在处理文件", 0L, 0L};
    }
}
