package cn.fileprint.app;

import android.content.Context;
import android.content.res.AssetManager;
import android.database.Cursor;
import android.database.sqlite.SQLiteStatement;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.RandomAccessFile;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.FloatBuffer;
import java.nio.channels.FileChannel;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import ai.onnxruntime.OnnxTensor;
import ai.onnxruntime.OrtEnvironment;
import ai.onnxruntime.OrtException;
import ai.onnxruntime.OrtSession;

/** Finds pictures of the same origin. Runs entirely on the phone and never cleans up files. */
final class Ai {
    static final String MODEL = "mobilenetv2-12-gap-rgb-v1", NAME = "MobileNetV2", MATCHER = "同源判别模型 v1";
    private static final String DIGEST = "35776eb2f1af25c09e346b0a2416a388a28c28384467d4faf581ed6806a2f211";
    private static final int LIMIT = 2000, BLOCK = 512, CACHE = 16384, DIM = Matcher.DIM;

    static final class NoModel extends RuntimeException {
        NoModel(Throwable e) { super("无法加载本机 AI 模型，请重新安装文件指纹。常规扫描仍可使用。", e); }
    }

    interface Watch {
        void stage(String name, long total);
        void picture(Engine.Rec r, int skipped, int cached);
        void pairs(long done);
    }
    interface Report { void add(String path, String why); }

    static final class Outcome {
        final List<Object[]> pairs = new ArrayList<>();       // a, b, content, features
        final Map<String, String> shas = new HashMap<>();
        JSONObject summary;
    }

    private final Engine engine;
    private final Context context;
    private OrtEnvironment env;
    private OrtSession eye, product;
    private Matcher matcher;

    Ai(Engine e) { engine = e; context = e.context; }

    // --- the model -----------------------------------------------------------------

    private static byte[] asset(AssetManager a, String name) throws IOException {
        try (InputStream in = a.open(name)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream(1 << 20);
            byte[] b = new byte[65536];
            for (int n; (n = in.read(b)) > 0; ) out.write(b, 0, n);
            return out.toByteArray();
        }
    }

    private synchronized void load() {
        if (eye != null) return;
        try {
            byte[] model = asset(context.getAssets(), "mobilenetv2-gap.onnx");
            if (!U.hex(MessageDigest.getInstance("SHA-256").digest(model)).equals(DIGEST)) throw new IllegalStateException("视觉模型校验失败");
            Matcher m = new Matcher(asset(context.getAssets(), "pair-v1.bin"));
            OrtEnvironment e = OrtEnvironment.getEnvironment();
            e.setTelemetry(false);
            // One thread per picture, several pictures at once.
            OrtSession see = e.createSession(model, options(1));
            product = e.createSession(asset(context.getAssets(), "dot.onnx"), options(Ordered.workers(4)));
            env = e;
            matcher = m;
            eye = see;
        } catch (Exception | LinkageError e) {
            android.util.Log.e("fileprint", "model", e);
            throw new NoModel(e);
        }
    }

    private static OrtSession.SessionOptions options(int threads) throws OrtException {
        OrtSession.SessionOptions o = new OrtSession.SessionOptions();
        o.setExecutionMode(OrtSession.SessionOptions.ExecutionMode.SEQUENTIAL);
        o.setInterOpNumThreads(1);
        o.setIntraOpNumThreads(threads);
        o.addConfigEntry("session.intra_op.allow_spinning", "0");
        return o;
    }

    private static final float[] MEAN = {.485f * 255, .456f * 255, .406f * 255}, DEV = {1 / (.229f * 255), 1 / (.224f * 255), 1 / (.225f * 255)};

    private float[] look(Pics.Rgb r) {
        FloatBuffer in = ByteBuffer.allocateDirect(3 * 224 * 224 * 4).order(ByteOrder.nativeOrder()).asFloatBuffer();
        for (int c = 0; c < 3; c++) {
            byte[] p = Pics.resize(r.plane(16 - 8 * c), r.w, 0, 0, r.w, r.h, 224, 224, false);
            for (byte v : p) in.put(((v & 255) - MEAN[c]) * DEV[c]);
        }
        in.rewind();
        try (OnnxTensor t = OnnxTensor.createTensor(env, in, new long[]{1, 3, 224, 224}); OrtSession.Result out = eye.run(Map.of("input", t), Set.of("464"))) {
            float[] v = new float[DIM];
            ((OnnxTensor) out.get(0)).getFloatBuffer().get(v);
            double n = 0;
            for (float x : v) n += x * x;
            n = Math.sqrt(n);
            if (!(n > 1e-8) || Double.isInfinite(n)) throw new U.Bad("无法提取有效的视觉特征");
            for (int i = 0; i < DIM; i++) v[i] /= n;
            return v;
        } catch (OrtException e) {
            throw new IllegalStateException("视觉模型运行失败", e);
        }
    }

    // --- one picture ----------------------------------------------------------------

    static final class Seen {
        String sha, phash, crop, failure;
        float[] vector;
        boolean cached;
    }

    private Seen see(String path, long size, long mtime, String sha, String phash, U.Stop stop) {
        Seen s = new Seen();
        try (FileInputStream in = Fs.open(path)) {
            if (size > Pics.MAX_BYTES) throw new U.Bad("图片超过 128 MB，已跳过识别");
            Fs.check(Fs.stat(in), size, mtime);
            s.sha = Fs.digest(in, null, stop);
            if (sha != null && !sha.equals(s.sha)) throw new U.Bad("图片内容已变动");
            try (Cursor c = engine.db.query("SELECT vector,phash,crop FROM ai_cache WHERE model=? AND sha=?", MODEL, s.sha)) {
                if (c.moveToFirst() && c.getBlob(0).length == DIM * 4 && c.getString(1) != null && c.getString(2) != null) {
                    s.vector = new float[DIM];
                    ByteBuffer.wrap(c.getBlob(0)).order(ByteOrder.LITTLE_ENDIAN).asFloatBuffer().get(s.vector);
                    s.phash = phash != null ? phash : c.getString(1);
                    s.crop = c.getString(2);
                    s.cached = true;
                }
            }
            if (!s.cached) {
                Pics.Rgb r = Pics.Rgb.of(in);
                s.phash = phash != null ? phash : Pics.hash(r);
                r.white();
                if (stop.now()) throw new U.Stopped();
                s.crop = Pics.crops(r);
                s.vector = look(r);
            }
            Fs.check(Fs.stat(in), size, mtime);
        } catch (IOException | U.Bad | IllegalArgumentException e) {
            s.failure = U.msg(e);
        } catch (OutOfMemoryError e) {
            s.failure = "图片尺寸过大，已跳过识别";
        }
        return s;
    }

    private void remember(Map<String, Seen> pending) {
        if (pending.isEmpty()) return;
        engine.db.together(d -> {
            try (SQLiteStatement q = d.compileStatement("INSERT OR REPLACE INTO ai_cache(model,sha,vector,phash,crop) VALUES(?,?,?,?,?)")) {
                for (Seen s : pending.values()) {
                    ByteBuffer b = ByteBuffer.allocate(DIM * 4).order(ByteOrder.LITTLE_ENDIAN);
                    b.asFloatBuffer().put(s.vector);
                    Db.bind(q, MODEL, s.sha, b.array(), s.phash, s.crop);
                    q.executeInsert();
                }
            }
            engine.db.run("DELETE FROM ai_cache WHERE rowid <= (SELECT rowid FROM ai_cache ORDER BY rowid DESC LIMIT 1 OFFSET " + CACHE + ")");
            return null;
        });
        pending.clear();
    }

    // --- a whole scan ----------------------------------------------------------------

    /** Large albums keep their vectors in a temporary file instead of in memory. */
    private FloatBuffer room(int n) throws IOException {
        long bytes = (long) n * DIM * 4;
        if (bytes > Integer.MAX_VALUE) throw new U.Bad("图片过多，请分批扫描");
        if (n <= 6000) return ByteBuffer.allocateDirect((int) bytes).order(ByteOrder.nativeOrder()).asFloatBuffer();
        File f = File.createTempFile("vectors", null, context.getCacheDir());
        try (RandomAccessFile raw = new RandomAccessFile(f, "rw")) {
            raw.setLength(bytes);
            return raw.getChannel().map(FileChannel.MapMode.READ_WRITE, 0, bytes).order(ByteOrder.nativeOrder()).asFloatBuffer();
        } finally {
            f.delete();
        }
    }

    private static float[] vector(FloatBuffer all, int i) {
        float[] v = new float[DIM];
        FloatBuffer b = all.duplicate();
        b.position(i * DIM);
        b.get(v);
        return v;
    }

    Outcome analyze(String tid, List<Engine.Rec> rows, U.Stop stop, Watch watch, Report report) throws IOException {
        long began = System.nanoTime();
        int total = rows.size();
        watch.stage("load", total);
        if (total > 0) load();
        FloatBuffer vectors = room(Math.max(1, total));
        List<Engine.Rec> valid = new ArrayList<>();
        Map<String, Seen> pending = new LinkedHashMap<>();
        int[] tally = new int[2];      // skipped, cached
        watch.stage("extract", total);
        Matcher.Attr attr = new Matcher.Attr(total);
        Ordered.<Engine.Rec, Seen>run(rows, Ordered.workers(4), 1, stop, r -> see(r.path(), r.size, r.mtime, r.sha, r.phash, stop), (r, s) -> {
            if (s.failure != null) {
                tally[0]++;
                report.add(r.path(), s.failure);
            } else {
                r.sha = s.sha;
                r.phash = s.phash;
                r.crop = s.crop;
                FloatBuffer to = vectors.duplicate();
                to.position(valid.size() * DIM);
                to.put(s.vector);
                matcher.describe(attr, valid.size(), s.vector, s.phash, s.crop);
                valid.add(r);
                if (s.cached) tally[1]++;
                else {
                    pending.put(s.sha, s);
                    if (pending.size() >= 64) remember(pending);
                }
            }
            watch.picture(r, tally[0], tally[1]);
        });
        remember(pending);
        int n = valid.size();
        Outcome out = new Outcome();
        boolean more = false;
        if (n > 1) {
            watch.stage("match", (long) n * (n - 1) / 2);
            List<Matcher.Hit> hits = new ArrayList<>();
            more = search(vectors, attr, n, stop, watch, hits);
            for (Matcher.Hit h : hits) {
                if (stop.now()) throw new U.Stopped();
                double[] f = matcher.features(vector(vectors, h.i), vector(vectors, h.j), h.cos, h.ph, h.quality);
                out.pairs.add(pair(valid.get(h.i).id, valid.get(h.i).sha, valid.get(h.j).id, valid.get(h.j).sha, f));
            }
        }
        for (Engine.Rec r : valid) out.shas.put(r.id, r.sha);
        out.summary = U.obj("status", "complete", "stage", "complete", "processed", total, "total", total, "skipped", tally[0], "cached", tally[1],
                "error", "", "truncated", more, "matcher", MATCHER, "elapsed", U.r3((System.nanoTime() - began) / 1e9));
        return out;
    }

    private static Object[] pair(String a, String shaA, String b, String shaB, double[] f) {
        JSONArray list = new JSONArray();
        for (double v : f) list.put((Object) v);
        boolean order = a.compareTo(b) < 0;
        return new Object[]{order ? a : b, order ? b : a, shaA.compareTo(shaB) < 0 ? shaA + shaB : shaB + shaA, list.toString()};
    }

    /** Compares every picture with every other one, a block of the table at a time. */
    private boolean search(FloatBuffer all, Matcher.Attr attr, int n, U.Stop stop, Watch watch, List<Matcher.Hit> hits) {
        List<int[]> tiles = new ArrayList<>();
        for (int i = 0; i < n; i += BLOCK) for (int j = i; j < n; j += BLOCK) tiles.add(new int[]{i, j});
        long[] done = {0};
        boolean[] more = {false};
        Ordered.<int[], List<Matcher.Hit>>run(tiles, 2, 1, stop, t -> {
            int i = t[0], j = t[1], h = Math.min(BLOCK, n - i), w = Math.min(BLOCK, n - j);
            float[] cos = new float[h * w];
            try (OnnxTensor a = OnnxTensor.createTensor(env, part(all, i, h), new long[]{h, DIM});
                 OnnxTensor b = OnnxTensor.createTensor(env, part(all, j, w), new long[]{w, DIM});
                 OrtSession.Result r = product.run(Map.of("a", a, "b", b))) {
                ((OnnxTensor) r.get(0)).getFloatBuffer().get(cos);
            }
            List<Matcher.Hit> found = new ArrayList<>();
            float[] x = new float[Matcher.INPUTS];
            for (int y = 0; y < h; y++) {
                if (stop.now()) throw new U.Stopped();
                for (int k = i == j ? y + 1 : 0; k < w; k++) {
                    float c = cos[y * w + k];
                    if (c < Matcher.PREFILTER - 1e-6f) continue;
                    c = Math.min(1, c);
                    float logit = matcher.logit(attr, i + y, j + k, c, x);
                    if (logit < matcher.cut) continue;
                    Matcher.Hit hit = new Matcher.Hit();
                    hit.i = i + y;
                    hit.j = j + k;
                    hit.cos = c;
                    hit.ph = Matcher.likeness(attr, i + y, j + k);
                    hit.quality = Matcher.quality(logit);
                    found.add(hit);
                }
            }
            return found;
        }, (t, found) -> {
            hits.addAll(found);
            if (hits.size() > LIMIT) {
                more[0] = true;
                List<Matcher.Hit> kept = Matcher.best(hits, LIMIT);
                hits.clear();
                hits.addAll(kept);
            }
            int h = Math.min(BLOCK, n - t[0]), w = Math.min(BLOCK, n - t[1]);
            done[0] += t[0] == t[1] ? (long) h * (h - 1) / 2 : (long) h * w;
            watch.pairs(done[0]);
        });
        Matcher.best(hits, LIMIT);
        return more[0];
    }

    private static FloatBuffer part(FloatBuffer all, int from, int count) {
        FloatBuffer b = all.duplicate();
        b.position(from * DIM);
        b.limit((from + count) * DIM);
        return b.slice();
    }

    void publish(String tid, Outcome o) {
        Db db = engine.db;
        db.run("DELETE FROM ai_candidates WHERE task=? AND manual=0", tid);
        for (JSONObject c : db.rows("SELECT a,b,content_key FROM ai_candidates WHERE task=?", tid)) {
            String l = o.shas.get(c.optString("a")), r = o.shas.get(c.optString("b"));
            if (l == null || r == null || !(l.compareTo(r) < 0 ? l + r : r + l).equals(c.optString("content_key")))
                db.run("DELETE FROM ai_candidates WHERE task=? AND a=? AND b=?", tid, c.optString("a"), c.optString("b"));
        }
        try (SQLiteStatement q = db.prepare("INSERT OR REPLACE INTO ai_candidates(task,a,b,content_key,features,manual) VALUES(?,?,?,?,?,0)")) {
            for (Object[] p : o.pairs) { Db.bind(q, tid, p[0], p[1], p[2], p[3]); q.executeInsert(); }
        }
        db.run("INSERT OR REPLACE INTO ai_runs VALUES(?,?,?)", tid, MODEL, o.summary.toString());
    }

    // --- results and learning --------------------------------------------------------

    private JSONObject require(String tid) {
        JSONObject t = engine.task(tid);
        if (t == null || !t.optString("status").equals("complete") || !t.optJSONObject("config").optBoolean("images"))
            throw new U.Bad("请先开启“同时查找相似图片”并完成扫描");
        return t;
    }

    boolean enabled() {
        String v = engine.db.value("SELECT value FROM preferences WHERE key='ai_learning'");
        return v == null || v.equals("1");
    }

    private static double[] numbers(String json) {
        JSONArray a = U.parseArray(json);
        double[] f = new double[a.length()];
        for (int i = 0; i < f.length; i++) f[i] = a.optDouble(i);
        return f;
    }

    /** The same pair of contents counts once, however often it was scanned. */
    private List<JSONObject> lessons() {
        return engine.db.rows("SELECT task,a,b,features,decision FROM ai_lessons WHERE rowid IN "
                + "(SELECT max(rowid) FROM ai_lessons WHERE model=? GROUP BY content_key) ORDER BY rowid", MODEL);
    }

    List<JSONObject> ranked(String tid, List<JSONObject> lessons, boolean enabled) {
        Matcher.Learner learner = new Matcher.Learner();
        Set<String> taught = new HashSet<>();
        for (JSONObject l : lessons) {
            if (enabled) learner.add(numbers(l.optString("features")), l.optString("decision").equals("similar"));
            if (l.optString("task").equals(tid)) taught.add(l.optString("a") + l.optString("b"));
        }
        Map<String, JSONObject> files = new HashMap<>();
        for (JSONObject f : engine.db.rows("SELECT f.id,f.name,f.path,f.size,f.mtime,f.phash" + Db.FROM
                + " AND f.id IN (SELECT a FROM ai_candidates WHERE task=? UNION SELECT b FROM ai_candidates WHERE task=?) AND " + Db.LIVE, tid, tid, tid))
            files.put(f.optString("id"), f);
        List<JSONObject> out = new ArrayList<>();
        for (JSONObject c : engine.db.rows("SELECT c.a,c.b,c.features,r.decision,c.manual FROM ai_candidates c LEFT JOIN image_reviews r "
                + "ON r.task=c.task AND r.a=c.a AND r.b=c.b WHERE c.task=?", tid)) {
            JSONObject l = files.get(c.optString("a")), r = files.get(c.optString("b"));
            if (l == null || r == null) continue;
            if (l.optString("path").compareTo(r.optString("path")) > 0) { JSONObject t = l; l = r; r = t; }
            double[] f = numbers(c.optString("features"));
            double base = Matcher.Learner.base(f);
            String decision = U.s(c, "decision");
            out.add(U.obj("a", l, "b", r, "score", enabled ? learner.score(f) : base, "base", base,
                    "distance", Engine.gap(l.optString("phash"), r.optString("phash")), "decision", decision == null ? "" : decision,
                    "learned", taught.contains(c.optString("a") + c.optString("b")), "manual", c.optInt("manual") != 0));
        }
        out.sort((x, y) -> {
            int c = Double.compare(y.optDouble("score"), x.optDouble("score"));
            if (c == 0) c = Double.compare(y.optDouble("base"), x.optDouble("base"));
            if (c == 0) c = x.optJSONObject("a").optString("path").compareTo(y.optJSONObject("a").optString("path"));
            return c != 0 ? c : x.optJSONObject("b").optString("path").compareTo(y.optJSONObject("b").optString("path"));
        });
        return out;
    }

    List<JSONObject> ranked(String tid) { return ranked(tid, lessons(), enabled()); }

    String matcherOf(String tid) {
        String s = engine.db.value("SELECT summary FROM ai_runs WHERE task=?", tid);
        return s == null ? null : U.parse(s).optString("matcher", MATCHER);
    }

    JSONObject status(String tid) {
        JSONObject task = require(tid);
        JSONObject state = U.obj("status", "idle", "stage", "load", "processed", 0, "total", 0, "cached", 0, "skipped", 0, "matcher", "", "error", "", "truncated", false, "elapsed", 0);
        String prior = engine.db.value("SELECT summary FROM ai_runs WHERE task=? AND model=?", tid, MODEL);
        List<JSONObject> lessons = lessons(), pairs = List.of();
        boolean on = enabled();
        JSONObject live = states.get(tid);
        if (live != null || prior != null) {
            JSONObject s = live != null ? live : U.parse(prior);
            for (java.util.Iterator<String> it = s.keys(); it.hasNext(); ) { String k = it.next(); U.put(state, k, s.opt(k)); }
            if (task.optJSONObject("config").optString("mode").equals("ai")) U.put(state, "elapsed", task.optJSONObject("stats").opt("elapsed"));
            if (prior != null && state.optString("status").equals("complete")) pairs = ranked(tid, lessons, on);
        }
        long yes = lessons.stream().filter(l -> l.optString("decision").equals("similar")).count();
        U.put(state, "pairs", pairs);
        U.put(state, "model", NAME);
        U.put(state, "learning", U.obj("enabled", on, "similar", yes, "different", lessons.size() - yes));
        return state;
    }

    JSONObject settings(String tid, Object enabled, boolean reset) {
        require(tid);
        boolean none = enabled == null || enabled == JSONObject.NULL;
        if (reset && none) {
            engine.db.pragma("PRAGMA secure_delete=ON");
            engine.db.run("DELETE FROM ai_lessons");
        } else if (!reset && enabled instanceof Boolean b) engine.db.run("INSERT OR REPLACE INTO preferences VALUES('ai_learning',?)", b ? "1" : "0");
        else throw new U.Bad("请选择开关或重置学习");
        return status(tid);
    }

    /** Runs inside the transaction that stores the label itself. */
    void sync(String tid, String a, String b, String decision, boolean fromAi) {
        Db db = engine.db;
        if (fromAi) {
            List<JSONObject> rows = db.rows("SELECT c.content_key,c.features FROM ai_candidates c JOIN ai_runs r ON c.task=r.task "
                    + "WHERE r.model=? AND c.task=? AND c.a=? AND c.b=?", MODEL, tid, a, b);
            if (rows.isEmpty()) throw new U.Bad("请在 AI 检测结果中选择一对图片");
            if (!decision.isEmpty() && enabled()) {
                db.run("INSERT OR REPLACE INTO ai_lessons VALUES(?,?,?,?,?,?,?)", tid, a, b, MODEL, rows.get(0).optString("content_key"), rows.get(0).optString("features"), decision);
                return;
            }
        }
        db.run("DELETE FROM ai_lessons WHERE task=? AND a=? AND b=? AND decision!=?", tid, a, b, decision);
    }

    JSONObject choose(String tid, String a, String b) throws IOException {
        if (a == null || b == null || a.equals(b)) throw new U.Bad("请选择两张不同图片");
        String x = a.compareTo(b) < 0 ? a : b, y = x.equals(a) ? b : a;
        if (!engine.lock.take()) throw new U.Bad("请先等待当前任务结束");
        try {
            JSONObject task = require(tid);
            if (!engine.db.any("SELECT 1 FROM ai_runs WHERE task=? AND model=?", tid, MODEL)) throw new U.Bad("请先完成本次 AI 识别");
            List<JSONObject> rows = engine.db.rows("SELECT f.*" + Db.FROM + " AND f.id IN (?,?) AND f.phash IS NOT NULL AND " + Db.LIVE + " ORDER BY f.id", tid, x, y);
            if (rows.size() != 2) throw new U.Bad("图片不可用，请重新选择已成功提取指纹的图片");
            load();
            Matcher.Attr attr = new Matcher.Attr(2);
            Seen[] seen = new Seen[2];
            for (int i = 0; i < 2; i++) {
                JSONObject f = rows.get(i);
                Seen s = seen[i] = see(engine.validate(f, task), f.optLong("size"), Long.parseLong(f.optString("mtime")), U.s(f, "sha"), U.s(f, "phash"), () -> false);
                if (s.failure != null) throw new U.Bad(s.failure);
                matcher.describe(attr, i, s.vector, s.phash, s.crop);
            }
            float cos = 0;
            for (int k = 0; k < DIM; k++) cos += seen[0].vector[k] * seen[1].vector[k];
            cos = Math.min(1, cos);
            double q = Matcher.quality(matcher.logit(attr, 0, 1, cos, new float[Matcher.INPUTS]));
            Object[] p = pair(x, seen[0].sha, y, seen[1].sha, matcher.features(seen[0].vector, seen[1].vector, cos, Matcher.likeness(attr, 0, 1), q));
            engine.db.run("INSERT OR IGNORE INTO ai_candidates(task,a,b,content_key,features,manual) VALUES(?,?,?,?,?,1)", tid, p[0], p[1], p[2], p[3]);
        } finally {
            engine.lock.give();
        }
        return status(tid);
    }

    // --- recognition for a finished ordinary scan --------------------------------------

    private final Map<String, JSONObject> states = new java.util.concurrent.ConcurrentHashMap<>();
    private volatile String active;
    private volatile boolean cancelled;

    String activity() { return active; }

    void clear() { states.clear(); }

    /** The state shown while a run is going on is replaced as a whole, never changed. */
    private void state(String tid, Object... kv) {
        JSONObject s = U.copy(states.getOrDefault(tid, new JSONObject()));
        for (int i = 0; i < kv.length; i += 2) U.put(s, (String) kv[i], kv[i + 1]);
        states.put(tid, s);
    }

    JSONObject start(String tid) {
        JSONObject task = require(tid);
        if (task.optJSONObject("config").optString("mode").equals("ai")) throw new U.Bad("请从“新建扫描”重新开始 AI 图片扫描");
        if (!engine.lock.take()) throw new U.Bad("请先等待当前任务结束或取消当前任务");
        cancelled = false;
        active = tid;
        states.put(tid, U.obj("status", "running", "stage", "load"));
        new Thread(() -> rerun(tid), "recognise").start();
        Work.changed();
        return status(tid);
    }

    JSONObject cancel(String tid) {
        if (tid.equals(active)) cancelled = true;
        return status(tid);
    }

    void stop() { cancelled = true; }

    private void rerun(String tid) {
        long began = System.nanoTime();
        U.Stop stop = () -> cancelled;
        JSONObject last = U.obj("status", "failed", "error", "AI 识别未完成，请重试。指纹比对结果仍可使用。");
        try {
            // One live file stands for every byte-verified group.
            List<Engine.Rec> rows = new ArrayList<>();
            Set<String> groups = new HashSet<>();
            for (JSONObject f : engine.db.rows("SELECT f.*" + Db.FROM + " AND f.phash IS NOT NULL AND " + Db.LIVE + " ORDER BY f.path", tid))
                if (U.s(f, "grp") == null || groups.add(U.s(f, "grp"))) rows.add(new Engine.Rec(f));
            int[] seen = {0};
            Outcome o = analyze(tid, rows, stop, new Watch() {
                @Override public void stage(String name, long total) { state(tid, "stage", name, "processed", 0, "total", total); }
                @Override public void picture(Engine.Rec r, int skipped, int cached) {
                    state(tid, "processed", ++seen[0], "skipped", skipped, "cached", cached, "elapsed", U.r3((System.nanoTime() - began) / 1e9));
                }
                @Override public void pairs(long done) { state(tid, "processed", done, "elapsed", U.r3((System.nanoTime() - began) / 1e9)); }
            }, (path, why) -> { });
            engine.db.together(d -> {
                if (stop.now()) throw new U.Stopped();
                publish(tid, o);
                return null;
            });
            last = o.summary;
        } catch (U.Stopped e) {
            last = U.obj("status", "cancelled", "error", "");
        } catch (Throwable e) {
            android.util.Log.e("fileprint", "ai", e);
            if (e instanceof NoModel || e instanceof OutOfMemoryError) U.put(last, "error", U.msg(e));
        } finally {
            for (java.util.Iterator<String> it = last.keys(); it.hasNext(); ) { String k = it.next(); state(tid, k, last.opt(k)); }
            active = null;
            engine.lock.give();
        }
    }
}
