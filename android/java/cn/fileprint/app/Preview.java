package cn.fileprint.app;

import android.util.LruCache;

import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.List;
import java.util.concurrent.Future;
import java.util.concurrent.LinkedBlockingDeque;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

/** Small, read-only previews. Only an ID known to the app selects a file. */
final class Preview {
    static final class Shown {
        int status = 200, width, height;
        String error, mime = "image/jpeg";
        byte[] data;
    }

    private final Core core;
    private final LruCache<String, Shown> ready = new LruCache<>(24 << 20) {
        @Override protected int sizeOf(String k, Shown s) { return s.data.length + 200; }
    };
    /** The newest request first: while scrolling, that is what is on the screen. */
    private final ThreadPoolExecutor pool;

    Preview(Core c) {
        core = c;
        int n = Math.max(2, Ordered.workers(3));
        pool = new ThreadPoolExecutor(n, n, 5, TimeUnit.SECONDS, new LinkedBlockingDeque<>() {
            @Override public boolean offer(Runnable r) { return super.offerFirst(r); }
        }, r -> new Thread(() -> { android.os.Process.setThreadPriority(3); r.run(); }, "preview"));
        pool.allowCoreThreadTimeOut(true);
    }

    void clear() { ready.evictAll(); }

    private static Shown error(int status, String why) {
        Shown s = new Shown();
        s.status = status;
        s.error = why;
        return s;
    }

    private static int edge(String size) {
        return switch (size) { case "thumb" -> 256; case "gallery" -> 480; case "compare" -> 1440; case "large" -> 3072; default -> 0; };
    }

    private Shown render(String path, JSONObject row, String name, String size, boolean bin) throws IOException {
        if (!Pics.is(name)) return error(415, "此文件类型不支持图片预览。");
        if (row.optLong("size") > Pics.MAX_BYTES) return error(413, "图片超过 128 MB，无法预览。");
        String key = path + "\0" + row.optString("mtime") + "\0" + row.optLong("size") + "\0" + size;
        boolean small = size.equals("thumb") || size.equals("gallery");
        if (small) {
            Shown hit = ready.get(key);
            if (hit != null) { Fs.check(Fs.stat(path), row); return hit; }
        }
        try (FileInputStream in = Fs.open(path)) {
            Fs.check(Fs.stat(in), row);
            String sha = U.s(row, "sha");
            if ((bin && !small || size.equals("large")) && sha != null && !Fs.digest(in, null, null).equals(sha)) return error(409, "图片内容已变化，已停止预览。");
            Shown s = new Shown();
            try {
                Pics.Shot shot = Pics.decode(in, edge(size), true, false);
                s.width = shot.width;
                s.height = shot.height;
                if (shot.map.hasAlpha()) s.mime = "image/png";
                s.data = Pics.encode(shot);
            } catch (OutOfMemoryError | U.Bad e) {
                return error(413, "图片尺寸过大，无法预览。");
            } catch (IOException | RuntimeException e) {
                return error(415, "无法读取图片。文件可能损坏或格式不受支持。");
            }
            Fs.check(Fs.stat(in), row);
            if (small) ready.put(key, s);
            return s;
        }
    }

    Shown load(String kind, String id, String size) {
        if (edge(size) == 0) return error(400, "不支持该预览尺寸。");
        Engine e = core.engine;
        try {
            if (kind.equals("finder")) {
                JSONObject row = core.finder.file(id);
                return render(row.optString("path"), row, row.optString("name"), size, false);
            }
            if (kind.equals("bin")) {
                List<JSONObject> rows = e.db.rows("SELECT q.* FROM quarantine q WHERE q.id=? AND q.state='isolated' AND NOT EXISTS "
                        + "(SELECT 1 FROM operations o WHERE o.file_id=q.id AND o.state IN ('prepared','review'))", id);
                if (rows.isEmpty()) return error(404, "回收站中的图片已不可用，请刷新。");
                JSONObject row = e.binSource(rows.get(0));
                return render(rows.get(0).optString("path"), row, Fs.name(row.optString("path")), size, true);
            }
            List<JSONObject> rows = e.db.rows("SELECT f.* FROM files f JOIN tasks t ON f.task=t.id LEFT JOIN quarantine q ON f.id=q.id "
                    + "WHERE f.id=? AND t.status='complete' AND " + Db.LIVE, id);
            if (rows.isEmpty()) return error(404, "图片已移走或扫描记录已失效，请重新扫描。");
            JSONObject row = rows.get(0);
            return render(e.validate(row, e.task(row.optString("task"))), row, row.optString("name"), size, false);
        } catch (IOException | RuntimeException x) {
            return error(409, kind.equals("finder") ? "文件已变更或查找结果已失效，请重新查找。"
                    : kind.equals("bin") ? "回收站中的文件已变更、被占用或无法访问。" : "文件已变更、被占用或无法访问，请重新扫描。");
        }
    }

    /** Answers at once and decodes when the page starts to read. A picture scrolled away is dropped. */
    InputStream later(String kind, String id, String size) {
        Future<Shown> job = pool.submit(() -> load(kind, id, size));
        return new InputStream() {
            private InputStream in;
            private InputStream in() throws IOException {
                if (in == null) {
                    Shown s;
                    try {
                        s = job.get();
                    } catch (Exception e) {
                        throw new IOException(U.msg(e));
                    }
                    if (s.data == null) throw new IOException("no preview");
                    in = new ByteArrayInputStream(s.data);
                }
                return in;
            }
            @Override public int read() throws IOException { return in().read(); }
            @Override public int read(byte[] b, int off, int len) throws IOException { return in().read(b, off, len); }
            @Override public int available() throws IOException { return job.isDone() ? in().available() : 1; }
            @Override public void close() { job.cancel(false); }
        };
    }
}
