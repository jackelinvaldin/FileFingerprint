package cn.fileprint.app;

import android.database.Cursor;

import org.json.JSONObject;

import java.nio.charset.Charset;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/** Result pages. The group list of the open scan stays in memory, file states never do. */
final class Pages {
    private static final int PER_GROUP = 50, PER_PAGE = 12;
    private static final Charset ORDER = Charset.forName("GB18030");

    private static final class Group { String id, path, name; long size, count; }

    private final Engine engine;
    private String key = "";
    private List<Group> index = List.of();

    Pages(Engine e) { engine = e; }

    synchronized void clear() { key = ""; index = List.of(); }

    private synchronized List<Group> index(String tid, String sort) {
        if (key.equals(tid + sort)) return index;
        List<Group> all = new ArrayList<>();
        try (Cursor c = engine.db.query("SELECT grp,size,COUNT(*),MIN(path),name FROM files WHERE task=? AND grp IS NOT NULL GROUP BY grp", tid)) {
            while (c.moveToNext()) {
                Group g = new Group();
                g.id = c.getString(0);
                g.size = c.getLong(1);
                g.count = c.getLong(2);
                g.path = c.getString(3);
                g.name = c.getString(4);
                all.add(g);
            }
        }
        Comparator<Group> path = Comparator.comparing(g -> g.path);
        if (sort.equals("name")) {
            java.util.Map<Group, byte[]> names = new java.util.HashMap<>();
            for (Group g : all) names.put(g, g.name.toLowerCase(Locale.ROOT).getBytes(ORDER));
            all.sort(((Comparator<Group>) (a, b) -> bytes(names.get(a), names.get(b))).thenComparing(path));
        } else if (sort.equals("count")) {
            all.sort(((Comparator<Group>) (a, b) -> Long.compare(b.count, a.count)).thenComparing((a, b) -> Long.compare(b.size, a.size)).thenComparing(path));
        } else {
            all.sort(((Comparator<Group>) (a, b) -> Long.compare((b.count - 1) * b.size, (a.count - 1) * a.size)).thenComparing((a, b) -> Long.compare(b.size, a.size)).thenComparing(path));
        }
        key = tid + sort;
        index = all;
        return all;
    }

    /** GB18030 puts common Chinese characters in the order of their pronunciation. */
    private static int bytes(byte[] a, byte[] b) {
        for (int i = 0; i < Math.min(a.length, b.length); i++) if (a[i] != b[i]) return (a[i] & 255) - (b[i] & 255);
        return a.length - b.length;
    }

    List<JSONObject> members(String tid, String gid, long offset, String q) {
        String want = q.strip().toLowerCase(Locale.ROOT);
        String sql = "SELECT f.id,f.name,f.path,f.mtime,f.size,f.sha,q.restored_path," + Db.STATE + " AS availability" + Db.FROM + " AND f.grp=? ORDER BY "
                + (want.isEmpty() ? "" : "instr(lower(f.path),?)>0 DESC,") + "f.path LIMIT " + PER_GROUP + " OFFSET " + offset;
        return want.isEmpty() ? engine.db.rows(sql, tid, gid) : engine.db.rows(sql, tid, gid, want);
    }

    List<String> active(String tid, String gid) {
        List<String> out = new ArrayList<>();
        for (JSONObject r : engine.db.rows("SELECT f.id" + Db.FROM + " AND f.grp=? AND " + Db.LIVE + " ORDER BY f.path", tid, gid)) out.add(r.optString("id"));
        return out;
    }

    JSONObject groups(String tid, int page, String sort, String q) {
        JSONObject task = engine.task(tid);
        if (task == null || !task.optString("status").equals("complete")) throw new U.Bad("当前任务没有完整的检测结果");
        List<Group> groups = index(tid, sort);
        String want = q.strip().toLowerCase(Locale.ROOT);
        long redundant = task.optJSONObject("stats").optLong("redundant"), removable = task.optJSONObject("stats").optLong("removable");
        if (!want.isEmpty()) {
            Set<String> ids = new HashSet<>();
            try (Cursor c = engine.db.query("SELECT DISTINCT grp FROM files WHERE task=? AND grp IS NOT NULL AND instr(lower(path),?)>0", tid, want)) {
                while (c.moveToNext()) ids.add(c.getString(0));
            }
            List<Group> some = new ArrayList<>();
            redundant = removable = 0;
            for (Group g : groups) if (ids.contains(g.id)) { some.add(g); redundant += g.count - 1; removable += (g.count - 1) * g.size; }
            groups = some;
        }
        List<JSONObject> shown = new ArrayList<>();
        for (int i = Math.min(groups.size(), (page - 1) * PER_PAGE); i < Math.min(groups.size(), page * PER_PAGE); i++) {
            Group g = groups.get(i);
            List<JSONObject> files = members(tid, g.id, 0, q);
            if (files.isEmpty()) continue;
            long live = 0;
            if (g.count > files.size()) live = engine.db.number("SELECT COUNT(*)" + Db.FROM + " AND f.grp=? AND " + Db.LIVE, tid, g.id);
            else for (JSONObject f : files) if (Arrays.asList("original", "restored").contains(f.optString("availability"))) live++;
            shown.add(U.obj("id", g.id, "sha", files.get(0).optString("sha"), "size", g.size, "count", g.count, "live", live, "files", files));
        }
        return U.obj("groups", shown, "total", groups.size(), "page", page, "limit", PER_PAGE, "redundant", redundant, "removable", removable);
    }

    JSONObject photos(String tid, String q, long offset, int limit) {
        JSONObject task = engine.task(tid);
        if (task == null || !task.optString("status").equals("complete")) return U.obj("total", 0, "files", List.of());
        String want = q.strip().toLowerCase(Locale.ROOT);
        String where = Db.FROM + " AND " + Pics.SQL + " AND " + Db.LIVE + (task.optJSONObject("config").optString("mode").equals("ai") ? " AND f.phash IS NOT NULL" : "")
                + (want.isEmpty() ? "" : " AND instr(lower(f.path),?)>0");
        Object[] args = want.isEmpty() ? new Object[]{tid} : new Object[]{tid, want};
        return U.obj("total", engine.db.number("SELECT COUNT(*)" + where, args),
                "files", engine.db.rows("SELECT f.id,f.name,f.path,f.size,f.mtime" + where + " ORDER BY f.path LIMIT " + limit + " OFFSET " + offset, args));
    }
}
