package cn.fileprint.app;

import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/** The CSV report, line for line as the desktop edition writes it. */
final class Report {
    private static final Map<String, String> STATUS = new java.util.HashMap<>(), KINDS = Map.of("bin", "移到回收站", "restore", "还原", "purge", "彻底删除");
    static {
        String[] s = {"original", "原位置", "review", "需核查", "isolated", "已移到回收站", "purged", "已彻底删除", "restored", "已还原", "renamed", "已改名还原",
                "complete", "已完成", "prepared", "待核对", "failed", "失败", "cancelled", "已取消", "interrupted", "已中断", "running", "扫描中"};
        for (int i = 0; i < s.length; i += 2) STATUS.put(s[i], s[i + 1]);
    }

    private final StringBuilder out = new StringBuilder("\ufeff");

    private static String name(Map<String, String> names, String key) { return names.getOrDefault(key, key); }

    private void line(Object... cells) {
        for (int i = 0; i < cells.length; i++) {
            Object v = cells[i];
            String x = v == null || v == JSONObject.NULL ? "" : v.toString();
            // A spreadsheet must not take a file name for a formula.
            if (!(v instanceof Number) && (x.stripLeading().matches("(?s)[=+\\-@].*") || x.matches("(?s)[\t\r\n].*"))) x = "'" + x;
            if (x.matches("(?s).*[\",\r\n].*")) x = "\"" + x.replace("\"", "\"\"") + "\"";
            out.append(i > 0 ? "," : "").append(x);
        }
        out.append("\r\n");
    }

    static String write(Engine engine, Ai ai, String tid) { return new Report().all(engine, ai, tid); }

    private String all(Engine engine, Ai ai, String tid) {
        Db db = engine.db;
        if (tid != null) {
            JSONObject task = engine.task(tid);
            if (task == null) throw new U.Bad("扫描记录不存在");
            JSONObject config = task.optJSONObject("config"), stats = task.optJSONObject("stats");
            boolean alone = config.optString("mode").equals("ai");
            if (!alone) {
                line("重复组", "路径", "字节大小", "SHA-256", "状态", "修改时间", "还原位置");
                SimpleDateFormat date = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.US);
                for (JSONObject f : db.rows("SELECT f.*,q.restored_path," + Db.STATE + " AS availability" + Db.FROM + " AND f.grp IS NOT NULL ORDER BY f.size DESC,f.grp,f.path", tid))
                    line(f.opt("grp"), f.opt("path"), f.opt("size"), f.opt("sha"), name(STATUS, f.optString("availability")),
                            date.format(new Date(Long.parseLong(f.optString("mtime")) / 1_000_000)), f.opt("restored_path"));
                line();
            }
            line("扫描概况", "数值");
            line("任务编号", tid);
            line("开始时间", task.opt("created"));
            line("状态", name(STATUS, task.optString("status")));
            String[] counters;
            if (alone) {
                line("扫描模式", "AI 图片扫描");
                line("扩展名", config.opt("extensions"));
                counters = new String[]{"found", "找到图片数", "ai_valid", "有效图片数", "ai_skipped", "跳过图片数", "ai_cached", "复用特征数", "ai_pairs", "自动推荐对数"};
            } else {
                line("策略", config.optString("strategy").equals("full") ? "全量指纹" : "大小预筛选");
                line("最小文件大小（字节）", config.optLong("min_size"));
                line("扩展名", config.optString("extensions").isEmpty() ? "全部" : config.optString("extensions"));
                line("相似图片", config.optBoolean("images") ? "开启" : "关闭");
                counters = new String[]{"found", "扫描文件数", "hashed", "计算 SHA-256 文件数", "groups", "重复组数", "redundant", "多余副本数", "removable", "可处理逻辑容量（字节）"};
            }
            for (String p : Engine.strings(config.opt("roots"))) line("扫描目录", p);
            for (String p : Engine.strings(config.opt("excludes"))) line("排除路径", p);
            for (int i = 0; i < counters.length; i += 2) line(counters[i + 1], stats.opt(counters[i]));
            line("异常数", stats.opt("errors"));
            line("扫描耗时（秒）", stats.opt("elapsed"));
            line("指纹与核验读取量（字节）", stats.opt("read_bytes"));
            line("采样进程峰值内存（字节）", stats.opt("peak_memory"));
            line();
            line("异常路径", "原因");
            for (JSONObject e : db.rows("SELECT * FROM errors WHERE task=?", tid)) line(e.opt("path"), e.opt("message"));
            line();
            line("图片 A", "图片 B", "汉明距离", "人工标注", "标注时间");
            for (JSONObject r : db.rows("SELECT a.path AS pa,b.path AS pb,a.phash AS ha,b.phash AS hb,r.decision,r.updated FROM image_reviews r "
                    + "JOIN files a ON r.a=a.id JOIN files b ON r.b=b.id WHERE r.task=? ORDER BY r.updated", tid))
                line(r.opt("pa"), r.opt("pb"), Engine.gap(r.optString("ha"), r.optString("hb")), r.optString("decision").equals("similar") ? "相似" : "不同", r.opt("updated"));
            String matcher = ai.matcherOf(tid);
            if (matcher != null) {
                line();
                line(alone ? "AI 图片扫描" : "AI 辅助识别", Ai.NAME, matcher, "仅供核对，匹配分不是概率");
                line("图片 A", "图片 B", "汉明距离", "基础分", "当前匹配分", "人工标注", "已用于学习");
                for (JSONObject p : ai.ranked(tid))
                    line(p.optJSONObject("a").opt("path"), p.optJSONObject("b").opt("path"), p.opt("distance"), p.opt("base"), p.opt("score"),
                            Map.of("similar", "相似", "different", "不同").getOrDefault(p.optString("decision"), ""), p.optBoolean("learned") ? "是" : "否");
            }
            if (alone) return out.toString();
            line();
        }
        line("操作编号", "类型", "原始文件", "操作源路径", "目标路径", "字节大小", "状态", "开始时间", "更新时间", "详情", "扫描任务", "批次", "SHA-256");
        for (JSONObject r : engine.operations(tid))
            line(r.opt("id"), name(KINDS, r.optString("kind")), r.opt("original"), r.opt("source"), r.opt("target"), r.opt("size"), name(STATUS, r.optString("state")),
                    r.opt("created"), r.opt("updated"), r.opt("error"), r.opt("task"), r.opt("batch"), r.opt("sha"));
        line();
        line("操作统计", "文件次数", "逻辑容量（字节）");
        for (Object[] row : (List<Object[]>) engine.totals(tid)) line(row);
        return out.toString();
    }
}
