package cn.fileprint.app;

import org.json.JSONObject;

import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/** Looks files up by name. Reads folder entries only and keeps nothing on disk. */
final class Finder {
    private static final class Job {
        String id = "", error = "";
        volatile String status = "idle", current = "";
        List<String> roots = List.of();
        boolean all;
        volatile boolean stop;
        // Columns that only ever grow.
        final List<String> folders = new ArrayList<>();
        int[] parents = new int[4096];
        String[] names = new String[4096];
        long[] sizes = new long[4096], times = new long[4096];
        int count, skipped;
        // The filter in use, continued instead of started over while files come in.
        String filter;
        int cursor, matched;
        int[] matches = new int[1024];

        synchronized void add(String folder, List<Object[]> files, int missed) {
            skipped += missed;
            if (files.isEmpty()) return;
            folders.add(folder);
            while (count + files.size() > names.length) {
                int n = names.length * 2;
                parents = Arrays.copyOf(parents, n);
                names = Arrays.copyOf(names, n);
                sizes = Arrays.copyOf(sizes, n);
                times = Arrays.copyOf(times, n);
            }
            for (Object[] f : files) {
                parents[count] = folders.size() - 1;
                names[count] = (String) f[0];
                sizes[count] = (long) f[1];
                times[count++] = (long) f[2];
            }
        }

        JSONObject item(int i) {
            return U.obj("id", id + "-" + i, "name", names[i], "path", folders.get(parents[i]) + "/" + names[i], "size", sizes[i], "mtime", String.valueOf(times[i]));
        }

        synchronized JSONObject search(String q, String extensions, int page, int limit) {
            String want = q.strip().toLowerCase(Locale.ROOT);
            boolean byPath = want.contains("/");
            Set<String> types = Engine.extensions(extensions);
            boolean plain = want.isEmpty() && types.isEmpty();
            if (!plain) {
                String key = want + "\0" + types;
                if (!key.equals(filter)) { filter = key; cursor = matched = 0; }
                int last = -1;
                boolean inFolder = false;
                String base = "";
                for (; cursor < count; cursor++) {
                    String name = names[cursor];
                    if (!types.isEmpty() && !types.contains(Fs.suffix(name))) continue;
                    if (!want.isEmpty()) {
                        if (parents[cursor] != last) {
                            last = parents[cursor];
                            base = folders.get(last).toLowerCase(Locale.ROOT) + "/";
                            inFolder = base.contains(want);
                        }
                        if (!inFolder) {
                            String low = name.toLowerCase(Locale.ROOT);
                            if (!(byPath ? base + low : low).contains(want)) continue;
                        }
                    }
                    if (matched == matches.length) matches = Arrays.copyOf(matches, matched * 2);
                    matches[matched++] = cursor;
                }
            }
            int n = plain ? count : matched;
            List<JSONObject> files = new ArrayList<>();
            for (long i = (page - 1L) * limit; i < Math.min(n, (long) page * limit); i++) files.add(item(plain ? (int) i : matches[(int) i]));
            return U.obj("id", id, "status", status, "roots", roots, "all", all, "total", count, "skipped", skipped, "current", current,
                    "error", error, "page", page, "limit", limit, "matched", n, "files", files);
        }

        void run() {
            List<String> closed = Fs.appData();
            String end = "complete";
            try {
                Walk.<String>run(roots, () -> stop, (folder, next) -> {
                    current = folder;
                    String[] list = Fs.list(folder);
                    if (list == null) { add(folder, List.of(), 1); return; }
                    Arrays.sort(list);
                    List<Object[]> files = new ArrayList<>(list.length);
                    int missed = 0;
                    for (String name : list) {
                        if (stop) return;
                        String path = folder + "/" + name;
                        if (Fs.SKIP.contains(name.toLowerCase(Locale.ROOT)) || closed.contains(path)) { missed++; continue; }
                        try {
                            Fs.Sig s = Fs.stat(path);
                            if (s.dir()) next.add(path);
                            else if (s.file()) files.add(new Object[]{name, s.size, s.mtime});
                            else missed++;
                        } catch (IOException e) {
                            missed++;
                        }
                    }
                    add(folder, files, missed);
                });
            } catch (Throwable e) {
                error = U.msg(e);
                end = "failed";
            }
            current = "";
            status = stop ? "cancelled" : end;
            Work.changed();
        }
    }

    private volatile Job job = new Job();

    synchronized String start(List<String> wanted, boolean all) throws IOException {
        if (all && !wanted.isEmpty()) throw new U.Bad("全机查找不能同时指定文件夹");
        if (!all && wanted.isEmpty()) throw new U.Bad("请选择要查找的文件夹或明确选择全机查找");
        List<String> roots = new ArrayList<>();
        if (all) for (Fs.Volume v : Fs.volumes()) roots.add(v.path);
        for (String value : wanted) {
            String p = Fs.safe(value, true);
            if (Fs.skipped(p) || Fs.insideAny(p, Fs.appData())) throw new U.Bad("请不要查找应用数据或回收站");
            if (Fs.insideAny(p, roots)) continue;
            roots.removeIf(x -> Fs.inside(x, p));
            roots.add(p);
        }
        if (roots.isEmpty()) throw new U.Bad("没有可用的存储空间，请选择文件夹");
        if (job.status.equals("running")) throw new U.Bad("已有快速查找正在进行，请先取消或等待完成");
        Job j = new Job();
        j.id = U.id();
        j.roots = roots;
        j.all = all;
        j.status = "running";
        job = j;
        new Thread(j::run, "finder").start();
        Work.changed();
        return j.id;
    }

    boolean running() { return job.status.equals("running"); }
    int found() { return job.count; }
    void stop() { job.stop = true; }

    JSONObject search(String q, String extensions, int page, int limit) { return job.search(q, extensions, page, limit); }

    boolean cancel(String id) {
        Job j = job;
        if (!j.id.equals(id) || !j.status.equals("running")) return false;
        j.stop = true;
        return true;
    }

    void clear() {
        Job old = job;
        job = new Job();
        old.stop = true;
    }

    JSONObject file(String fid) throws IOException {
        Job j = job;
        int dash = fid.indexOf('-');
        if (dash < 1 || !fid.substring(0, dash).equals(j.id) || !fid.substring(dash + 1).matches("[0-9]{1,9}")) throw new U.Bad("查找结果已变化，请重新查找");
        JSONObject row;
        synchronized (j) {
            int i = Integer.parseInt(fid.substring(dash + 1));
            if (i >= j.count) throw new U.Bad("文件不在当前查找结果中");
            row = j.item(i);
        }
        Fs.Sig s = Fs.stat(Fs.safe(row.optString("path"), false));
        if (!s.file() || s.size != row.optLong("size") || s.mtime != Long.parseLong(row.optString("mtime"))) throw new U.Bad("文件已移动或变更，请重新查找");
        return row;
    }
}
