package cn.fileprint.app;

import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteStatement;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;

/** Scanning, cleaning up and the app's own bin. */
final class Engine {
    static final class Rec {
        final String id, folder, name;
        final long size, mtime, dev, ino;
        volatile String sha, grp, phash, crop;
        Rec(String folder, String name, Fs.Sig s) {
            id = U.id(); this.folder = folder; this.name = name;
            size = s.size; mtime = s.mtime; dev = s.dev; ino = s.ino;
        }
        /** From a stored row, to look at the same file again. */
        Rec(JSONObject f) {
            id = f.optString("id"); folder = Fs.parent(f.optString("path")); name = Fs.name(f.optString("path"));
            size = f.optLong("size"); mtime = Long.parseLong(f.optString("mtime")); dev = ino = 0;
            sha = U.s(f, "sha"); phash = U.s(f, "phash");
        }
        String path() { return folder + "/" + name; }
    }

    /** One job that touches files at a time. */
    static final class Lock {
        private final AtomicBoolean held = new AtomicBoolean();
        boolean take() { return held.compareAndSet(false, true); }
        void give() { held.set(false); Work.changed(); }
        boolean busy() { return held.get(); }
    }

    static final class Progress {
        volatile String stage = "enumerate", current = "", aiError, storageError;
        final AtomicInteger found = new AtomicInteger(), hashed = new AtomicInteger(), errors = new AtomicInteger();
        final AtomicLong read = new AtomicLong(), processed = new AtomicLong(), total = new AtomicLong();
        volatile int groups, redundant, aiValid, aiCached, aiSkipped, aiPairs;
        volatile long removable, peak;
        volatile double elapsed;
        long started = System.nanoTime();
        boolean ai, over;

        JSONObject json() {
            JSONObject o = U.obj("stage", stage, "found", found.get(), "hashed", hashed.get(), "read_bytes", read.get(),
                    "errors", errors.get(), "groups", groups, "redundant", redundant, "removable", removable,
                    "elapsed", over ? elapsed : U.r3((System.nanoTime() - started) / 1e9), "peak_memory", peak,
                    "current", current, "processed", processed.get(), "total", total.get());
            if (ai) {
                U.put(o, "ai_valid", aiValid);
                U.put(o, "ai_cached", aiCached);
                U.put(o, "ai_skipped", aiSkipped);
                U.put(o, "ai_pairs", aiPairs);
                U.put(o, "ai_error", aiError == null ? "" : aiError);
            }
            if (storageError != null) U.put(o, "storage_error", storageError);
            return o;
        }
    }

    final Db db;
    final Context context;
    final Lock lock = new Lock();
    final Map<String, AtomicBoolean> jobs = new ConcurrentHashMap<>();
    final Map<String, Progress> progress = new ConcurrentHashMap<>();
    Ai ai;

    Engine(Context c) {
        context = c;
        db = new Db(c);
        db.run("UPDATE tasks SET status='interrupted' WHERE status='running'");
        db.run("UPDATE plans SET status='expired' WHERE status='ready'");
        db.run("UPDATE plans SET status='interrupted' WHERE status='executing'");
    }

    // --- choosing what to scan ---------------------------------------------------

    static List<String> strings(Object v) {
        List<String> out = new ArrayList<>();
        if (v instanceof JSONArray a) for (int i = 0; i < a.length(); i++) out.add(String.valueOf(a.opt(i)));
        return out;
    }

    private List<String>[] validate(List<String> roots, List<String> excludes) throws IOException {
        List<String> out = new ArrayList<>(), closed = Fs.appData();
        for (String value : roots) {
            if (Fs.skipped(value)) throw new U.Bad("请勿扫描回收站目录");
            String p = Fs.safe(value, true);
            if (Fs.insideAny(p, closed)) throw new U.Bad("这是其他应用的私有数据，安卓不允许读取");
            if (Fs.insideAny(p, out)) continue;
            out.removeIf(x -> Fs.inside(x, p));
            out.add(p);
        }
        if (out.isEmpty()) throw new U.Bad("请至少选择一个文件夹");
        if (out.size() > 20) throw new U.Bad("一次最多扫描 20 个文件夹。");
        List<String> ex = new ArrayList<>();
        for (String value : excludes) {
            if (value.isBlank()) continue;
            String p = Fs.safe(value, false);
            if (!Fs.exists(p)) throw new U.Bad("排除路径不存在，请核对路径：" + value);
            if (out.stream().anyMatch(r -> Fs.inside(r, p))) throw new U.Bad("排除范围包含扫描目录，请调整：" + value);
            if (!ex.contains(p)) ex.add(p);
        }
        ex.addAll(closed);
        @SuppressWarnings("unchecked") List<String>[] both = new List[]{out, ex};
        return both;
    }

    static Set<String> extensions(String text) {
        Set<String> out = new HashSet<>();
        for (String s : text.replace('，', ',').split(",")) {
            s = s.strip().toLowerCase(Locale.ROOT);
            while (s.startsWith(".")) s = s.substring(1);
            if (!s.isEmpty()) out.add(s);
        }
        return out;
    }

    String start(JSONObject in) throws IOException {
        List<String>[] both = validate(strings(in.opt("roots")), strings(in.opt("excludes")));
        String mode = in.optString("mode", "standard");
        if (!mode.equals("standard") && !mode.equals("ai")) throw new U.Bad("请选择常规扫描或 AI 图片扫描");
        boolean isAi = mode.equals("ai");
        long min = isAi ? 0 : in.optLong("min_size", 0);
        int distance = isAi ? 6 : in.optInt("distance", 6);
        String strategy = isAi ? "prefilter" : in.optString("strategy", "prefilter");
        if (min < 0 || distance < 0 || distance > 32) throw new U.Bad("文件大小或图片距离参数无效");
        if (!strategy.equals("prefilter") && !strategy.equals("full")) throw new U.Bad("无效的检测策略");
        JSONObject config = U.obj("mode", mode, "roots", both[0], "excludes", both[1], "min_size", min,
                "extensions", isAi ? String.join(",", new java.util.TreeSet<>(Pics.TYPES)) : in.optString("extensions"),
                "images", isAi || in.optBoolean("images", true), "strategy", strategy, "distance", distance);
        if (!lock.take()) throw new U.Bad("已有任务正在执行，请等待结束或取消扫描");
        String tid = U.id();
        Progress p = new Progress();
        p.ai = isAi;
        progress.put(tid, p);
        jobs.put(tid, new AtomicBoolean());
        try {
            db.run("INSERT INTO tasks VALUES(?,?,?,?,?)", tid, U.now(), "running", config.toString(), "{}");
            Thread t = new Thread(() -> scan(tid, config), "scan");
            t.setPriority(Thread.NORM_PRIORITY - 1);
            t.start();
        } catch (RuntimeException e) {
            jobs.remove(tid);
            progress.remove(tid);
            lock.give();
            throw e;
        }
        Work.changed();
        return tid;
    }

    // --- scanning ----------------------------------------------------------------

    /** Reads folders on a few threads, then puts everything into one fixed order. */
    private List<Rec> enumerate(JSONObject config, Progress s, U.Stop stop, Collection<String[]> errors) {
        Set<String> closed = new HashSet<>();
        for (String x : strings(config.opt("excludes"))) closed.add(x.toLowerCase(Locale.ROOT));
        Set<String> wanted = extensions(config.optString("extensions"));
        long min = config.optLong("min_size");
        ConcurrentLinkedQueue<List<Rec>> parts = new ConcurrentLinkedQueue<>();
        Walk.<String>run(strings(config.opt("roots")), stop, (folder, next) -> {
            s.current = folder;
            String[] names = Fs.list(folder);
            if (names == null) {
                errors.add(new String[]{folder, "无法读取文件夹"});
                s.errors.incrementAndGet();
                return;
            }
            List<Rec> mine = new ArrayList<>();
            for (String name : names) {
                if (stop.now()) return;
                String path = folder + "/" + name;
                if (Fs.SKIP.contains(name.toLowerCase(Locale.ROOT)) || closed.contains(path.toLowerCase(Locale.ROOT))) continue;
                try {
                    Fs.Sig x = Fs.stat(path);
                    if (x.dir()) { next.add(path); continue; }
                    if (x.link()) throw new U.Bad("已跳过链接");
                    if (!x.file() || x.size < min || !wanted.isEmpty() && !wanted.contains(Fs.suffix(name))) continue;
                    mine.add(new Rec(folder, name, x));
                    s.found.incrementAndGet();
                    s.processed.incrementAndGet();
                } catch (IOException | U.Bad e) {
                    errors.add(new String[]{path, name.indexOf(0xFFFD) >= 0 ? "文件名含有无法识别的字符，已跳过" : U.msg(e)});
                    s.errors.incrementAndGet();
                }
            }
            if (!mine.isEmpty()) parts.add(mine);
        });
        if (stop.now()) throw new U.Stopped();
        List<Rec> all = new ArrayList<>(s.found.get());
        for (List<Rec> p : parts) all.addAll(p);
        all.sort((a, b) -> { int c = a.folder.compareTo(b.folder); return c != 0 ? c : a.name.compareTo(b.name); });
        return all;
    }

    private static void sample(Progress s) {
        Runtime r = Runtime.getRuntime();
        s.peak = Math.max(s.peak, r.totalMemory() - r.freeMemory() + android.os.Debug.getNativeHeapAllocatedSize());
    }

    private static void stage(Progress s, String name, long total) {
        s.processed.set(0);
        s.total.set(total);
        s.stage = name;
        sample(s);
        Work.changed();
    }

    private void scan(String tid, JSONObject config) {
        Progress s = progress.get(tid);
        AtomicBoolean flag = jobs.get(tid);
        U.Stop stop = flag::get;
        ConcurrentLinkedQueue<String[]> errors = new ConcurrentLinkedQueue<>();
        List<Rec> all = List.of();
        Ai.Outcome outcome = null;
        String status = "failed";
        try {
            all = enumerate(config, s, stop, errors);
            if (s.ai) {
                List<Rec> rows = all;
                outcome = ai.analyze(tid, rows, stop, new Ai.Watch() {
                    @Override public void stage(String name, long total) { Engine.stage(s, "ai_" + name, total); }
                    @Override public void picture(Rec r, int skipped, int cached) {
                        s.aiSkipped = skipped;
                        s.aiCached = cached;
                        s.processed.incrementAndGet();
                        s.aiValid = (int) s.processed.get() - skipped;
                        s.hashed.set(s.aiValid);
                        s.current = r.path();
                        if (r.sha != null) s.read.addAndGet(r.size);
                    }
                    @Override public void pairs(long done) { s.processed.set(done); }
                }, (path, why) -> { errors.add(new String[]{path, why}); s.errors.incrementAndGet(); });
            } else {
                match(all, config, s, stop, errors);
            }
            if (stop.now()) throw new U.Stopped();
            stage(s, "save", all.size());
            status = "complete";
        } catch (U.Stopped e) {
            status = "cancelled";
        } catch (Throwable e) {
            android.util.Log.e("fileprint", "scan", e);
            if (s.ai) s.aiError = e instanceof Ai.NoModel ? U.msg(e) : e instanceof OutOfMemoryError ? "内存不足，请减少图片后重试。" : "AI 图片扫描未完成，请查看异常记录后重试。";
            errors.add(new String[]{"任务", U.msg(e)});
            s.errors.incrementAndGet();
        }
        save(tid, s, stop, all, errors, outcome, status);
        jobs.remove(tid);
        lock.give();
        Work.finished(tid);
    }

    private void match(List<Rec> all, JSONObject config, Progress s, U.Stop stop, Collection<String[]> errors) {
        Map<Long, Integer> counts = new HashMap<>();
        for (Rec r : all) counts.merge(r.size, 1, Integer::sum);
        List<Rec> targets = all;
        if (!config.optString("strategy").equals("full")) {
            targets = new ArrayList<>();
            for (Rec r : all) if (counts.get(r.size) > 1) targets.add(r);
        }
        stage(s, "hash", targets.size());
        Map<String, List<Rec>> same = new LinkedHashMap<>();
        Ordered.<Rec, String>run(targets, Ordered.workers(4), 8, stop, r -> {
            try (FileInputStream in = Fs.open(r.path())) {
                Fs.check(Fs.stat(in), r.size, r.mtime);
                r.sha = Fs.digest(in, s.read::addAndGet, stop);
                Fs.check(Fs.stat(in), r.size, r.mtime);
                return null;
            } catch (IOException | U.Bad e) {
                r.sha = null;
                return U.msg(e);
            } finally {
                s.processed.incrementAndGet();
                s.current = r.path();
            }
        }, (r, failure) -> {
            if (failure != null) {
                errors.add(new String[]{r.path(), failure});
                s.errors.incrementAndGet();
                return;
            }
            s.hashed.incrementAndGet();
            same.computeIfAbsent(r.size + ":" + r.sha, k -> new ArrayList<>(2)).add(r);
        });
        sample(s);
        List<List<Rec>> buckets = new ArrayList<>();
        int members = 0;
        for (List<Rec> b : same.values()) if (b.size() > 1) { buckets.add(b); members += b.size(); }
        stage(s, "verify", members);
        Ordered.<List<Rec>, List<List<Rec>>>run(buckets, Ordered.workers(4), 2, stop,
                b -> verify(b, s, stop, errors), (b, groups) -> {
            for (List<Rec> g : groups) {
                if (g.size() < 2) continue;
                String id = U.id();
                for (Rec r : g) r.grp = id;
                s.groups++;
                s.redundant += g.size() - 1;
                s.removable += (g.size() - 1) * g.get(0).size;
            }
        });
        if (!config.optBoolean("images")) return;
        Map<String, List<Rec>> pictures = new LinkedHashMap<>();
        int n = 0;
        for (Rec r : all) if (Pics.is(r.name)) { pictures.computeIfAbsent(r.grp != null ? r.grp : r.id, k -> new ArrayList<>(1)).add(r); n++; }
        if (n == 0) return;
        stage(s, "images", n);
        Ordered.<List<Rec>, Void>run(new ArrayList<>(pictures.values()), Ordered.workers(4), 2, stop, group -> {
            // One decoded hash serves every byte-verified copy.
            String value = null;
            for (Rec r : group) {
                try (FileInputStream in = Fs.open(r.path())) {
                    Fs.check(Fs.stat(in), r.size, r.mtime);
                    if (value == null) {
                        if (r.size > Pics.MAX_BYTES) throw new U.Bad("图片过大，已跳过相似度计算；精确检测不受影响");
                        String hash = Pics.hash(Pics.Rgb.of(in));
                        Fs.check(Fs.stat(in), r.size, r.mtime);
                        value = hash;
                    }
                    r.phash = value;
                } catch (IOException | U.Bad | OutOfMemoryError | IllegalArgumentException e) {
                    errors.add(new String[]{r.path(), e instanceof OutOfMemoryError ? "图片过大，已跳过相似度计算；精确检测不受影响" : U.msg(e)});
                    s.errors.incrementAndGet();
                }
                s.processed.incrementAndGet();
                s.current = r.path();
            }
            return null;
        }, (g, x) -> { });
        sample(s);
    }

    /** Files with one digest are still compared byte by byte. */
    private List<List<Rec>> verify(List<Rec> bucket, Progress s, U.Stop stop, Collection<String[]> errors) {
        List<List<Rec>> parts = new ArrayList<>();
        FileInputStream reference = null;
        Rec held = null;
        try {
            for (Rec r : bucket) {
                if (stop.now()) throw new U.Stopped();
                try (FileInputStream in = Fs.open(r.path())) {
                    Fs.check(Fs.stat(in), r.size, r.mtime);
                    boolean placed = false;
                    for (List<Rec> group : parts) {
                        while (!group.isEmpty() && !placed) {
                            Rec first = group.get(0);
                            boolean equal;
                            try {
                                if (held != first) {
                                    if (reference != null) reference.close();
                                    reference = null;
                                    held = null;
                                    reference = Fs.open(first.path());
                                    held = first;
                                }
                                Fs.check(Fs.stat(reference), first.size, first.mtime);
                                equal = Fs.equal(reference, in, s.read::addAndGet, stop);
                                Fs.check(Fs.stat(reference), first.size, first.mtime);
                            } catch (IOException | U.Bad e) {
                                // A first file that went away must not hide later matches.
                                errors.add(new String[]{first.path(), U.msg(e)});
                                s.errors.incrementAndGet();
                                group.remove(0);
                                continue;
                            }
                            Fs.check(Fs.stat(in), r.size, r.mtime);
                            if (equal) { group.add(r); placed = true; }
                            break;
                        }
                        if (placed) break;
                    }
                    if (!placed) parts.add(new ArrayList<>(List.of(r)));
                } catch (IOException | U.Bad e) {
                    errors.add(new String[]{r.path(), U.msg(e)});
                    s.errors.incrementAndGet();
                }
                s.processed.incrementAndGet();
                s.current = r.path();
            }
        } finally {
            if (reference != null) try { reference.close(); } catch (IOException ignored) { }
        }
        return parts;
    }

    private void save(String tid, Progress s, U.Stop stop, List<Rec> all, Collection<String[]> errors, Ai.Outcome outcome, String status) {
        String[] result = {status};
        try {
            db.together(d -> {
                if (!result[0].equals("complete")) discard(s, all);
                try (SQLiteStatement f = d.compileStatement("INSERT INTO files VALUES(?,?,?,?,?,?,?,?,?,?,?)")) {
                    for (Rec r : all) {
                        Db.bind(f, r.id, tid, r.path(), r.name, r.size, String.valueOf(r.mtime), String.valueOf(r.dev),
                                String.valueOf(r.ino), r.sha, r.grp, r.phash);
                        f.executeInsert();
                        if (result[0].equals("complete")) s.processed.incrementAndGet();
                    }
                }
                try (SQLiteStatement f = d.compileStatement("INSERT INTO errors(task,path,message) VALUES(?,?,?)")) {
                    for (String[] e : errors) { Db.bind(f, tid, e[0], e[1]); f.executeInsert(); }
                }
                return null;
            });
            db.together(d -> {
                if (result[0].equals("complete") && stop.now()) {
                    result[0] = "cancelled";
                    discard(s, all);
                    db.run("UPDATE files SET grp=NULL WHERE task=? AND grp IS NOT NULL", tid);
                }
                if (outcome != null && result[0].equals("complete")) {
                    ai.publish(tid, outcome);
                    s.aiPairs = outcome.pairs.size();
                }
                s.elapsed = U.r3((System.nanoTime() - s.started) / 1e9);
                s.over = true;
                s.current = "";
                s.stage = result[0];
                db.run("UPDATE tasks SET status=?,stats=? WHERE id=?", result[0], s.json().toString(), tid);
                return null;
            });
        } catch (Throwable e) {
            android.util.Log.e("fileprint", "save", e);
            discard(s, all);
            s.elapsed = U.r3((System.nanoTime() - s.started) / 1e9);
            s.over = true;
            s.stage = "failed";
            s.storageError = U.msg(e);
            if (s.ai) { s.aiError = "无法保存 AI 结果，请检查剩余空间和访问权限。"; s.aiPairs = 0; }
            try {
                db.run("UPDATE tasks SET status=?,stats=? WHERE id=?", "failed", s.json().toString(), tid);
            } catch (RuntimeException ignored) { }
        }
    }

    private static void discard(Progress s, List<Rec> all) {
        s.groups = s.redundant = 0;
        s.removable = 0;
        for (Rec r : all) r.grp = null;
    }

    // --- records -----------------------------------------------------------------

    private static final String TASK = "SELECT *,EXISTS(SELECT 1 FROM ai_runs WHERE task=tasks.id) AS has_ai FROM tasks ";

    private JSONObject open(JSONObject t) {
        U.put(t, "config", U.parse(t.optString("config")));
        Progress p = progress.get(t.optString("id"));
        U.put(t, "stats", p != null ? p.json() : U.parse(t.optString("stats")));
        U.put(t, "has_ai", t.optInt("has_ai") != 0);
        return t;
    }

    List<JSONObject> tasks() {
        List<JSONObject> rows = db.rows(TASK + "ORDER BY created DESC,rowid DESC");
        for (JSONObject t : rows) open(t);
        return rows;
    }

    JSONObject task(String tid) {
        List<JSONObject> rows = db.rows(TASK + "WHERE id=?", tid);
        return rows.isEmpty() ? null : open(rows.get(0));
    }

    void clearHistory() {
        if (!lock.take()) throw new U.Bad("请等待当前操作完成，或先取消扫描");
        try {
            db.pragma("PRAGMA secure_delete=ON");
            db.together(d -> {
                if (db.any("SELECT 1 FROM operations WHERE state IN ('prepared','review') LIMIT 1"))
                    throw new U.Bad("有未完成的文件操作，请先核对文件位置并重新启动");
                // Only what the bin needs to bring files back outlives the records.
                for (JSONObject t : db.rows("SELECT id,config FROM tasks WHERE id IN (SELECT task FROM quarantine WHERE state='isolated')")) {
                    JSONObject c = U.parse(t.optString("config"));
                    db.run("INSERT OR IGNORE INTO bin_tasks VALUES(?,?)", t.optString("id"),
                            U.obj("roots", c.opt("roots"), "excludes", c.opt("excludes")).toString());
                }
                db.run("INSERT OR IGNORE INTO bin_files SELECT f.id,f.task,f.path,f.size,f.mtime,f.dev,f.ino,f.sha,f.grp FROM files f JOIN "
                        + "(SELECT DISTINCT b.task,b.grp FROM files b JOIN quarantine q ON b.id=q.id WHERE q.state='isolated') w ON w.task=f.task AND w.grp=f.grp");
                db.run("UPDATE bin_files SET path=(SELECT q.restored_path FROM quarantine q WHERE q.id=bin_files.id) WHERE id IN "
                        + "(SELECT id FROM quarantine WHERE state='restored' AND restored_path IS NOT NULL)");
                db.run("DELETE FROM bin_files WHERE id IN (SELECT id FROM quarantine WHERE state='purged')");
                db.run("DELETE FROM quarantine WHERE state!='isolated'");
                for (String table : Db.AI_TABLES) db.run("DELETE FROM " + table);
                for (String table : new String[]{"image_reviews", "plans", "operations", "files", "errors", "tasks"}) db.run("DELETE FROM " + table);
                return null;
            });
            progress.clear();
            db.pragma("PRAGMA wal_checkpoint(TRUNCATE)");
        } finally {
            lock.give();
        }
    }

    List<JSONObject> quarantine() {
        return db.rows("SELECT q.*,EXISTS(SELECT 1 FROM bin_files b WHERE b.id=q.id AND b.grp='') AS single FROM quarantine q "
                + "WHERE state='isolated' ORDER BY created DESC,rowid DESC");
    }

    // --- cleaning up -------------------------------------------------------------

    void available(JSONObject f) {
        String id = f.optString("id");
        if (db.any("SELECT 1 FROM operations WHERE file_id=? AND state IN ('prepared','review') UNION ALL SELECT 1 FROM quarantine "
                + "WHERE id=? AND (state!='restored' OR (restored_path IS NOT NULL AND restored_path!=original))", id, id))
            throw new U.Bad("文件已移动或需人工核对，请重新扫描");
    }

    String validate(JSONObject f, JSONObject task) throws IOException {
        String p = Fs.safe(f.optString("path"), false);
        JSONObject c = task.optJSONObject("config");
        if (!Fs.insideAny(p, strings(c.opt("roots")))) throw new U.Bad("路径超出扫描范围");
        if (Fs.insideAny(p, strings(c.opt("excludes")))) throw new U.Bad("路径位于排除范围");
        if (Fs.skipped(p)) throw new U.Bad("不能直接处理回收站目录");
        Fs.check(Fs.stat(p), f);
        return p;
    }

    JSONObject plan(String tid, JSONArray selections) throws IOException {
        if (!lock.take()) throw new U.Bad("已有任务正在执行");
        try {
            if (tid == null || selections == null) throw new U.Bad("请指定扫描任务和要处理的副本");
            JSONObject task = task(tid);
            if (task == null || !task.optString("status").equals("complete")) throw new U.Bad("只有已完成的扫描才能生成清理计划");
            if (task.optJSONObject("config").optString("mode").equals("ai")) throw new U.Bad("AI 图片扫描仅供核对，不能生成清理计划");
            List<JSONObject> items = new ArrayList<>();
            Set<String> seen = new HashSet<>();
            long bytes = 0;
            for (int i = 0; i < selections.length(); i++) {
                JSONObject sel = selections.optJSONObject(i);
                if (sel == null || U.s(sel, "keeper") == null || sel.optJSONArray("targets") == null) throw new U.Bad("每组至少留一份未勾选的文件");
                List<String> targets = strings(sel.opt("targets"));
                if (targets.isEmpty()) continue;
                JSONObject keeper = db.one("SELECT * FROM files WHERE id=? AND task=?", sel.optString("keeper"), tid);
                available(keeper);
                validate(keeper, task);
                String group = U.s(keeper, "grp");
                if (group == null) throw new U.Bad("保留文件不属于精确重复组");
                if (targets.contains(keeper.optString("id"))) throw new U.Bad("每组必须保留至少一个有效副本");
                for (String fid : targets) {
                    JSONObject f = db.one("SELECT * FROM files WHERE id=? AND task=?", fid, tid);
                    if (!group.equals(U.s(f, "grp")) || !seen.add(fid)) throw new U.Bad("重复选择或文件不在同一重复组");
                    available(f);
                    validate(f, task);
                    bytes += f.optLong("size");
                    items.add(U.obj("file", f, "keeper", keeper));
                }
            }
            if (items.isEmpty()) throw new U.Bad("请勾选要移到回收站的副本");
            for (JSONObject x : items) if (seen.contains(x.optJSONObject("keeper").optString("id"))) throw new U.Bad("每组至少留一份未勾选的文件");
            String pid = U.id();
            db.run("INSERT INTO plans VALUES(?,?,?,?,?,?)", pid, tid, U.now(), System.currentTimeMillis() + 600_000, "ready", new JSONArray(items).toString());
            return U.obj("id", pid, "count", items.size(), "bytes", bytes, "items", items);
        } finally {
            lock.give();
        }
    }

    String log(String batch, String task, String fid, String kind, String source, String target, String sha, long size, String state, String error) {
        String oid = U.id(), now = U.now();
        db.run("INSERT INTO operations VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", oid, batch, task, fid, kind, source, target == null ? "" : target, sha, size, state, now, now, error);
        return oid;
    }

    void finish(String oid, String state, String error) {
        db.run("UPDATE operations SET state=?,updated=?,error=? WHERE id=?", state, U.now(), error, oid);
    }

    interface Verified { void run(String source) throws IOException; }

    /** Both files are read again in full before anything is moved. */
    private void verified(JSONObject item, JSONObject task, Verified then) throws IOException {
        JSONObject f = item.optJSONObject("file"), k = item.optJSONObject("keeper");
        String group = U.s(f, "grp");
        if (!task.optString("status").equals("complete") || group == null || !group.equals(U.s(k, "grp")) || !f.optString("sha").equals(k.optString("sha"))
                || f.optString("id").equals(k.optString("id")) || f.optString("path").equalsIgnoreCase(k.optString("path")))
            throw new U.Bad("文件状态无效，请重新扫描");
        String source = validate(f, task), keep = validate(k, task);
        available(f);
        available(k);
        try (FileInputStream a = Fs.open(keep); FileInputStream b = Fs.open(source)) {
            Fs.Sig x = Fs.stat(a), y = Fs.stat(b);
            Fs.check(x, k);
            Fs.check(y, f);
            if (x.dev == y.dev && x.ino == y.ino) throw new U.Bad("两条路径指向同一个文件，请重新扫描");
            if (!Fs.digest(a, null, null).equals(k.optString("sha")) || !Fs.digest(b, null, null).equals(f.optString("sha")) || !Fs.equal(a, b, null, null))
                throw new U.Bad("内容复核失败，请重新扫描");
            Fs.check(Fs.stat(b), f);
            Fs.check(Fs.stat(a), k);
            Fs.check(Fs.stat(source), f);
            Fs.check(Fs.stat(keep), k);
            if (then != null) then.run(source);
        }
    }

    List<JSONObject> execute(String pid) {
        JSONObject plan = db.one("SELECT * FROM plans WHERE id=?", pid);
        String tid = plan.optString("task");
        List<JSONObject> items = new ArrayList<>();
        JSONArray raw = U.parseArray(plan.optString("items"));
        for (int i = 0; i < raw.length(); i++) items.add(raw.optJSONObject(i));
        JSONObject first = items.get(0).optJSONObject("file");
        if (!lock.take()) {
            failed(pid, tid, first, "操作被拒绝，已有任务正在执行");
            throw new U.Bad("已有任务正在执行");
        }
        Work.changed();
        try {
            long now = System.currentTimeMillis();
            if (db.run("UPDATE plans SET status='executing' WHERE id=? AND status='ready' AND expires>=?", pid, now) == 0) {
                db.run("UPDATE plans SET status='expired' WHERE id=? AND status='ready'", pid);
                failed(pid, tid, first, "拒绝重复提交或过期的计划");
                throw new U.Bad("计划已经执行或过期，请重新预览");
            }
            JSONObject task = task(tid);
            // Nothing moves if any item has changed since it was confirmed.
            for (JSONObject item : items) {
                try {
                    verified(item, task, null);
                } catch (IOException | RuntimeException e) {
                    String why = "复核未通过，整批未移动。" + U.msg(e);
                    failed(pid, tid, item.optJSONObject("file"), why);
                    db.run("UPDATE plans SET status='failed' WHERE id=?", pid);
                    List<JSONObject> out = new ArrayList<>();
                    for (JSONObject x : items) out.add(U.obj("path", x.optJSONObject("file").optString("path"), "ok", false,
                            "error", x == item ? why : "计划中有文件未通过复核，未移动该副本"));
                    return out;
                }
            }
            List<JSONObject> results = new ArrayList<>();
            List<String> roots = strings(task.optJSONObject("config").opt("roots"));
            boolean fine = true;
            for (JSONObject item : items) {
                JSONObject f = item.optJSONObject("file");
                String path = f.optString("path");
                String[] oid = {null};
                try {
                    verified(item, task, source -> {
                        String target = Fs.binTarget(source, roots);
                        oid[0] = log(pid, tid, f.optString("id"), "bin", source, target, f.optString("sha"), f.optLong("size"), "prepared", "");
                        Fs.move(source, target);
                        binned(f.optString("id"), tid, source, target, f.optString("sha"), f.optLong("size"), oid[0]);
                    });
                    results.add(U.obj("path", path, "ok", true));
                } catch (IOException | RuntimeException e) {
                    settle(oid[0], path, f, e, pid, tid);
                    results.add(U.obj("path", path, "ok", false, "error", U.msg(e)));
                    for (JSONObject x : items.subList(results.size(), items.size()))
                        results.add(U.obj("path", x.optJSONObject("file").optString("path"), "ok", false, "error", "此前操作异常，已停止后续移动"));
                    fine = false;
                    break;
                }
            }
            db.run("UPDATE plans SET status=? WHERE id=?", fine ? "done" : "failed", pid);
            return results;
        } finally {
            lock.give();
        }
    }

    private void failed(String batch, String task, JSONObject f, String why) {
        log(batch, task, f.optString("id"), "bin", f.optString("path"), "", f.optString("sha"), f.optLong("size"), "failed", why);
    }

    private void settle(String oid, String path, JSONObject f, Exception e, String batch, String task) {
        if (oid == null) { failed(batch, task, f, U.msg(e)); return; }
        String state = "review";
        try {
            Fs.check(Fs.stat(path), f);
            state = "failed";
        } catch (IOException | RuntimeException ignored) { }
        finish(oid, state, U.msg(e));
    }

    private void binned(String fid, String tid, String source, String target, String sha, long size, String oid) {
        db.together(d -> {
            db.run("INSERT OR REPLACE INTO quarantine VALUES(?,?,?,?,?,?,?,?,?,NULL)", fid, tid, source, target, sha, size, "isolated", U.now(), U.now());
            db.run("UPDATE operations SET state='complete',updated=? WHERE id=?", U.now(), oid);
            return null;
        });
        Core.media(context, source);
    }

    /** Moves one chosen file without a verified twin. The caller holds the lock. */
    String isolate(String batch, String path, long mtime, List<String> roots, U.Count read, U.Stop stop) throws IOException {
        String source = Fs.safe(path, false);
        if (Fs.skipped(source)) throw new U.Bad("不能直接处理回收站目录");
        try (FileInputStream in = Fs.open(source)) {
            Fs.Sig s = Fs.stat(in);
            if (s.mtime != mtime) throw new U.Bad("文件已变化，请重新分析");
            Fs.check(s, s.size, s.mtime);
            String sha = Fs.digest(in, read, stop);
            Fs.check(Fs.stat(in), s.size, s.mtime);
            Fs.check(Fs.stat(source), s.size, s.mtime);
            String[] place = Fs.binNear(source, roots);
            String tid = U.id(), fid = U.id();
            JSONObject row = U.obj("id", fid, "path", source, "size", s.size, "mtime", String.valueOf(s.mtime));
            db.together(d -> {
                db.run("INSERT INTO bin_tasks VALUES(?,?)", tid, U.obj("source", "storage", "roots", List.of(place[0]), "excludes", List.of()).toString());
                db.run("INSERT INTO bin_files VALUES(?,?,?,?,?,?,?,?,?)", fid, tid, source, s.size, String.valueOf(s.mtime), String.valueOf(s.dev), String.valueOf(s.ino), sha, "");
                return null;
            });
            String oid = log(batch, tid, fid, "bin", source, place[1], sha, s.size, "prepared", "");
            try {
                Fs.move(source, place[1]);
            } catch (IOException | RuntimeException e) {
                try {
                    Fs.check(Fs.stat(source), row);
                    finish(oid, "failed", U.msg(e));
                    db.run("DELETE FROM bin_files WHERE id=?", fid);
                    db.run("DELETE FROM bin_tasks WHERE id=?", tid);
                } catch (IOException | RuntimeException x) {
                    finish(oid, "review", U.msg(e));
                }
                throw e;
            }
            binned(fid, tid, source, place[1], sha, s.size, oid);
            return fid;
        }
    }

    // --- the bin -----------------------------------------------------------------

    private JSONObject binTask(String tid) {
        JSONObject t = task(tid);
        if (t != null) return t;
        return U.obj("id", tid, "config", U.parse(db.one("SELECT * FROM bin_tasks WHERE id=?", tid).optString("config")));
    }

    private JSONObject binRecord(String qid, String tid) {
        List<JSONObject> rows = db.rows("SELECT * FROM files WHERE id=? AND task=?", qid, tid);
        return rows.isEmpty() ? db.one("SELECT * FROM bin_files WHERE id=? AND task=?", qid, tid) : rows.get(0);
    }

    JSONObject binSource(JSONObject q) throws IOException {
        if (!q.optString("state").equals("isolated")) throw new U.Bad("文件已不在回收站中");
        JSONObject r = binRecord(q.optString("id"), q.optString("task")), task = binTask(q.optString("task"));
        String path = q.optString("path"), folder = Fs.parent(path), root = Fs.parent(folder);
        if (!Fs.name(folder).equals(Fs.BIN) || !strings(task.optJSONObject("config").opt("roots")).contains(root)
                || !Fs.inside(r.optString("path"), root) || Fs.skipped(q.optString("original")) || !q.optString("original").equals(r.optString("path"))
                || !q.optString("sha").equals(r.optString("sha")) || q.optLong("size") != r.optLong("size") || !path.equals(Fs.safe(path, false)))
            throw new U.Bad("回收站路径与扫描记录不符，需人工核查");
        return r;
    }

    private void forget(JSONObject r) {
        String tid = r.optString("task"), grp = r.optString("grp");
        if (db.any("SELECT 1 FROM bin_files f JOIN quarantine q ON f.id=q.id WHERE f.task=? AND f.grp=? AND q.state='isolated' LIMIT 1", tid, grp)) return;
        db.run("DELETE FROM bin_files WHERE task=? AND grp=?", tid, grp);
        db.run("DELETE FROM bin_tasks WHERE id=? AND NOT EXISTS (SELECT 1 FROM bin_files WHERE task=?)", tid, tid);
    }

    /** A purge needs proof that another usable copy is still there. */
    private FileInputStream survivor(JSONObject r, JSONObject task, FileInputStream isolated) {
        String table = task.has("status") ? "files" : "bin_files";
        for (JSONObject x : db.rows("SELECT f.*,q.restored_path FROM " + table + " f LEFT JOIN quarantine q ON f.id=q.id WHERE f.task=? AND f.grp=? "
                + "AND f.id!=? AND f.sha=? AND (q.state IS NULL OR q.state='restored') AND NOT EXISTS (SELECT 1 FROM operations o WHERE o.file_id=f.id "
                + "AND o.state IN ('prepared','review')) ORDER BY f.path", task.optString("id"), r.optString("grp"), r.optString("id"), r.optString("sha"))) {
            FileInputStream in = null;
            try {
                String moved = U.s(x, "restored_path");
                if (moved != null) U.put(x, "path", moved);
                in = Fs.open(validate(x, task));
                Fs.check(Fs.stat(in), x);
                if (Fs.equal(in, isolated, null, null)) {
                    Fs.check(Fs.stat(in), x);
                    return in;
                }
            } catch (IOException | RuntimeException ignored) { }
            if (in != null) try { in.close(); } catch (IOException ignored) { }
        }
        throw new U.Bad("无法确认同组还有可用副本，已停止删除。可先还原此文件。");
    }

    JSONObject restoreOrPurge(String qid, boolean restore, String rename, String expected, String confirm) throws IOException {
        if (!restore && !"彻底删除".equals(confirm)) throw new U.Bad("请再次确认彻底删除");
        boolean held = lock.take();
        String kind = restore ? "restore" : "purge", oid = null, target = null;
        JSONObject q = null;
        try {
            q = db.one("SELECT * FROM quarantine WHERE id=?", qid);
            if (!held) throw new U.Bad("已有任务正在执行");
            if (!q.optString("state").equals("isolated")) throw new U.Bad("此文件已处理，请刷新回收站");
            if (!q.optString("path").equals(expected)) throw new U.Bad("回收站记录已改变，请刷新后重新确认");
            if (db.any("SELECT 1 FROM operations WHERE file_id=? AND state IN ('prepared','review')", qid))
                throw new U.Bad("该文件存在未完成的操作，请先按操作记录核对后重新启动");
            JSONObject r = binSource(q), task = binTask(q.optString("task"));
            String source = q.optString("path"), sha = q.optString("sha");
            if (restore) {
                target = q.optString("original");
                if (rename != null && !rename.isEmpty()) {
                    if (rename.equals(".") || rename.equals("..") || rename.length() > 200 || !rename.equals(rename.strip()) || Fs.SKIP.contains(rename.toLowerCase(Locale.ROOT))
                            || rename.chars().anyMatch(x -> x < 32 || "<>:\"/\\|?*".indexOf(x) >= 0))
                        throw new U.Bad("请输入合法的新文件名，不能包含路径");
                    target = Fs.parent(target) + "/" + rename;
                }
                Fs.safe(target, false);
                Fs.Sig folder = Fs.find(Fs.parent(target));
                if (folder == null || !folder.dir()) throw new U.Bad("原文件夹不存在，请先重建原文件夹再还原");
                if (Fs.exists(target)) throw new IOException("原位置已有同名文件，请填写新文件名；不会覆盖");
                if (folder.dev != Fs.stat(source).dev) throw new U.Bad("目标不在同一存储卷");
            }
            FileInputStream other = null;
            try (FileInputStream in = Fs.open(source)) {
                Fs.check(Fs.stat(in), r);
                if (!Fs.digest(in, null, null).equals(sha)) throw new U.Bad("回收站文件内容已变化，已停止操作");
                boolean single = r.optString("grp").isEmpty() && task.optJSONObject("config").optString("source").equals("storage");
                if (!restore && !single) other = survivor(r, task, in);
                Fs.check(Fs.stat(in), r);
                Fs.check(Fs.stat(source), r);
                oid = log(U.id(), q.optString("task"), qid, kind, source, target, sha, q.optLong("size"), "prepared", "");
                if (restore) Fs.move(source, target);
                else if (!new File(source).delete()) throw new IOException("删除未完成");
                if (!restore && Fs.exists(source)) throw new U.Bad("暂时无法确认文件已清除，请重启核对");
            } finally {
                if (other != null) other.close();
            }
            String done = oid, place = target;
            db.together(d -> {
                db.run("UPDATE quarantine SET state=?,updated=?,restored_path=? WHERE id=?", restore ? "restored" : "purged", U.now(), place, qid);
                db.run("UPDATE operations SET state='complete',updated=? WHERE id=?", U.now(), done);
                forget(r);
                return null;
            });
            if (restore) Core.media(context, target);
            return restore ? U.obj("ok", true, "path", target) : U.obj("ok", true);
        } catch (IOException | RuntimeException e) {
            if (oid != null) finish(oid, "review", U.msg(e));
            else if (q != null) log(U.id(), q.optString("task"), qid, kind, q.optString("path"), target, q.optString("sha"), q.optLong("size"), "failed", U.msg(e));
            throw e;
        } finally {
            if (held) lock.give();
        }
    }

    /** After a crash: find out where each unfinished move ended. Needs access to the files. */
    void reconcile() {
        if (!lock.take()) return;
        try {
            for (JSONObject op : db.rows("SELECT * FROM operations WHERE state IN ('prepared','review')")) {
                String oid = op.optString("id"), src = op.optString("source"), dst = op.optString("target"), kind = op.optString("kind");
                try {
                    Fs.safe(src, false);
                    if (!dst.isEmpty()) Fs.safe(dst, false);
                    JSONObject r = binRecord(op.optString("file_id"), op.optString("task"));
                    boolean there = Fs.exists(src);
                    if (kind.equals("purge")) {
                        if (there) { same(src, r, op); finish(oid, "failed", "清除未完成，回收站文件仍存在"); }
                        else finish(oid, "review", "清除中断，需核对回收站文件是否存在");
                    } else if (!there && Fs.exists(dst)) {
                        same(dst, r, op);
                        db.together(d -> {
                            if (kind.equals("bin"))
                                db.run("INSERT OR REPLACE INTO quarantine VALUES(?,?,?,?,?,?,?,?,?,NULL)", op.optString("file_id"), op.optString("task"), src, dst,
                                        op.optString("sha"), op.optLong("size"), "isolated", op.optString("created"), U.now());
                            else {
                                db.run("UPDATE quarantine SET state='restored',updated=?,restored_path=? WHERE id=?", U.now(), dst, op.optString("file_id"));
                                forget(r);
                            }
                            db.run("UPDATE operations SET state='complete',updated=?,error=? WHERE id=?", U.now(), "启动时核对完成", oid);
                            return null;
                        });
                    } else if (there) {
                        same(src, r, op);
                        Fs.Sig claim = Fs.find(dst);
                        // An empty file under the new name is the claim made just before a move.
                        if (claim != null && !(claim.file() && claim.size == 0 && op.optLong("size") > 0)) finish(oid, "review", "源与目标状态不明确，请人工核对");
                        else {
                            if (claim != null) new File(dst).delete();
                            finish(oid, "failed", "移动未完成，原文件仍存在；请重新生成计划");
                        }
                    } else finish(oid, "review", "源与目标状态不明确，请人工核对");
                } catch (IOException | RuntimeException e) {
                    finish(oid, "review", U.msg(e));
                }
            }
        } finally {
            lock.give();
        }
    }

    private static void same(String path, JSONObject r, JSONObject op) throws IOException {
        try (FileInputStream in = Fs.open(path)) {
            Fs.check(Fs.stat(in), r);
            if (!Fs.digest(in, null, null).equals(op.optString("sha"))) throw new U.Bad("文件指纹不一致");
        }
    }

    // --- similar pictures ----------------------------------------------------------

    JSONObject review(String tid, String a, String b, String decision, boolean fromAi) throws IOException {
        if (decision == null || !Set.of("similar", "different", "").contains(decision) || a == null || b == null || a.equals(b))
            throw new U.Bad("请选择两张不同图片，并指定相似、不同或撤销");
        JSONObject task = task(tid);
        if (task == null || !task.optString("status").equals("complete")) throw new U.Bad("请在扫描完成后核对图片");
        String x = a.compareTo(b) < 0 ? a : b, y = x.equals(a) ? b : a;
        if (!decision.isEmpty()) {
            List<JSONObject> rows = db.rows("SELECT f.*" + Db.FROM + " AND f.id IN (?,?) AND f.phash IS NOT NULL AND " + Db.LIVE, tid, x, y);
            if (rows.size() != 2 || U.s(rows.get(0), "grp") != null && U.s(rows.get(0), "grp").equals(U.s(rows.get(1), "grp")))
                throw new U.Bad("两张图片不在同一次扫描的相似候选中");
            if (!fromAi && gap(rows.get(0).optString("phash"), rows.get(1).optString("phash")) > 32) throw new U.Bad("图片距离超过可核对范围");
            for (JSONObject f : rows) validate(f, task);
        }
        db.together(d -> {
            if (!db.any("SELECT 1 FROM tasks WHERE id=? AND status='complete'", tid)) throw new U.Bad("该扫描记录已清除");
            ai.sync(tid, x, y, decision, fromAi);
            if (decision.isEmpty()) db.run("DELETE FROM image_reviews WHERE task=? AND a=? AND b=?", tid, x, y);
            else db.run("INSERT OR REPLACE INTO image_reviews VALUES(?,?,?,?,?)", tid, x, y, decision, U.now());
            return null;
        });
        return U.obj("decision", decision);
    }

    static int gap(String a, String b) { return Long.bitCount(Long.parseUnsignedLong(a, 16) ^ Long.parseUnsignedLong(b, 16)); }

    private static final int PAIRS = 2000;

    JSONObject similar(String tid, int distance) {
        JSONObject task = task(tid);
        if (task == null || !task.optString("status").equals("complete")) return U.obj("pairs", List.of(), "truncated", false, "images", 0);
        // Byte-verified copies of one picture are compared once and unfolded afterwards.
        List<long[]> values = new ArrayList<>();
        List<String> groups = new ArrayList<>();
        List<List<String>> members = new ArrayList<>();
        Map<String, Integer> known = new HashMap<>();
        int images = 0;
        try (Cursor c = db.query("SELECT f.id,f.grp,f.phash" + Db.FROM + " AND f.phash IS NOT NULL AND " + Db.LIVE + " ORDER BY f.path", tid)) {
            while (c.moveToNext()) {
                images++;
                String id = c.getString(0), grp = c.getString(1), hash = c.getString(2);
                Integer at = grp == null ? null : known.get(grp + hash);
                if (at == null) {
                    if (grp != null) known.put(grp + hash, values.size());
                    values.add(new long[]{Long.parseUnsignedLong(hash, 16)});
                    groups.add(grp);
                    members.add(new ArrayList<>(List.of(id)));
                } else members.get(at).add(id);
            }
        }
        int n = values.size();
        long[] h = new long[n];
        for (int i = 0; i < n; i++) h[i] = values.get(i)[0];
        List<Object[]> hits = new ArrayList<>();
        boolean more = false;
        search:
        for (int i = 1; i < n; i++)
            for (int j = 0; j < i; j++) {
                int d = Long.bitCount(h[i] ^ h[j]);
                if (d > distance || groups.get(i) != null && groups.get(i).equals(groups.get(j))) continue;
                for (String right : members.get(i))
                    for (String left : members.get(j)) {
                        if (hits.size() == PAIRS) { more = true; break search; }
                        hits.add(new Object[]{left, right, d});
                    }
            }
        Set<String> ids = new HashSet<>();
        for (Object[] x : hits) { ids.add((String) x[0]); ids.add((String) x[1]); }
        Map<String, JSONObject> files = files(ids);
        Map<String, String> reviews = new HashMap<>();
        for (JSONObject r : db.rows("SELECT a,b,decision FROM image_reviews WHERE task=?", tid)) reviews.put(r.optString("a") + r.optString("b"), r.optString("decision"));
        hits.sort((p, q) -> (int) p[2] - (int) q[2]);
        List<JSONObject> pairs = new ArrayList<>();
        for (Object[] x : hits) {
            JSONObject a = files.get(x[0]), b = files.get(x[1]);
            if (a.optString("path").compareTo(b.optString("path")) > 0) { JSONObject t = a; a = b; b = t; }
            String l = (String) x[0], r = (String) x[1], key = l.compareTo(r) < 0 ? l + r : r + l;
            pairs.add(U.obj("a", a, "b", b, "distance", x[2], "decision", reviews.getOrDefault(key, "")));
        }
        return U.obj("pairs", pairs, "truncated", more, "images", images);
    }

    private Map<String, JSONObject> files(Collection<String> ids) {
        Map<String, JSONObject> out = new HashMap<>();
        List<String> all = new ArrayList<>(ids);
        for (int i = 0; i < all.size(); i += 400) {
            List<String> part = all.subList(i, Math.min(all.size(), i + 400));
            String marks = String.join(",", java.util.Collections.nCopies(part.size(), "?"));
            for (JSONObject f : db.rows("SELECT * FROM files WHERE id IN (" + marks + ")", part.toArray())) out.put(f.optString("id"), f);
        }
        return out;
    }

    // --- logs ----------------------------------------------------------------------

    List<JSONObject> operations(String tid) {
        String sql = "SELECT o.*,COALESCE(f.path,q.original,CASE WHEN o.kind='bin' THEN o.source END) AS original FROM operations o "
                + "LEFT JOIN files f ON f.id=o.file_id LEFT JOIN quarantine q ON q.id=o.file_id " + (tid == null ? "" : "WHERE o.task=? ") + "ORDER BY o.created DESC,o.rowid DESC";
        return tid == null ? db.rows(sql) : db.rows(sql, tid);
    }

    List<Object[]> totals(String tid) {
        String where = tid == null ? "" : " AND task=?";
        Object[] arg = tid == null ? new Object[0] : new Object[]{tid};
        Map<String, long[]> done = new HashMap<>();
        for (JSONObject r : db.rows("SELECT kind,count(*) n,sum(size) bytes FROM operations WHERE state='complete'" + where + " GROUP BY kind", arg))
            done.put(r.optString("kind"), new long[]{r.optLong("n"), r.optLong("bytes")});
        JSONObject now = db.one("SELECT count(*) n,COALESCE(sum(size),0) bytes FROM quarantine WHERE state='isolated'" + where, arg);
        long[] none = {0, 0}, bin = done.getOrDefault("bin", none), back = done.getOrDefault("restore", none), gone = done.getOrDefault("purge", none);
        return Arrays.asList(new Object[]{"累计移到回收站", bin[0], bin[1]}, new Object[]{"累计还原", back[0], back[1]},
                new Object[]{"累计彻底删除", gone[0], gone[1]}, new Object[]{"当前回收站", now.optLong("n"), now.optLong("bytes")});
    }
}
