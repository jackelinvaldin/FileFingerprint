package cn.fileprint.app;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.Collection;
import java.util.Date;
import java.util.Locale;
import java.util.UUID;

/** Small helpers shared by the whole service. */
final class U {
    private U() {}

    /** Something the user can act on. Sent as status 400 with its message. */
    static class Bad extends RuntimeException {
        Bad(String message) { super(message); }
    }

    /** The task was stopped by the user. */
    static class Stopped extends RuntimeException {
        Stopped() { super("扫描已取消", null, false, false); }
    }

    interface Stop { boolean now(); }
    interface Count { void add(long n); }

    static String id() {
        UUID u = UUID.randomUUID();
        return hex64(u.getMostSignificantBits()) + hex64(u.getLeastSignificantBits());
    }

    private static final char[] HEX = "0123456789abcdef".toCharArray();

    static String hex64(long v) {
        char[] c = new char[16];
        for (int i = 15; i >= 0; i--, v >>>= 4) c[i] = HEX[(int) (v & 15)];
        return new String(c);
    }

    static String hex(byte[] b) {
        char[] c = new char[b.length * 2];
        for (int i = 0; i < b.length; i++) {
            c[2 * i] = HEX[(b[i] >> 4) & 15];
            c[2 * i + 1] = HEX[b[i] & 15];
        }
        return new String(c);
    }

    static String now() {
        return new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.US).format(new Date());
    }

    /** A JSON object from alternating keys and values. Null stays visible as null. */
    static JSONObject obj(Object... kv) {
        JSONObject o = new JSONObject();
        for (int i = 0; i < kv.length; i += 2) put(o, (String) kv[i], kv[i + 1]);
        return o;
    }

    static JSONObject put(JSONObject o, String key, Object value) {
        try {
            if (value instanceof Collection<?> c) value = arr(c);
            return o.put(key, value == null ? JSONObject.NULL : value);
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
    }

    static JSONArray arr(Collection<?> items) {
        JSONArray a = new JSONArray();
        for (Object x : items) a.put(x);
        return a;
    }

    static JSONObject parse(String text) {
        try {
            return text == null || text.isEmpty() ? new JSONObject() : new JSONObject(text);
        } catch (JSONException e) {
            throw new Bad("输入有误，请检查路径、数量和参数范围。");
        }
    }

    static JSONArray parseArray(String text) {
        try {
            return new JSONArray(text);
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
    }

    /** Text of a column, or null. */
    static String s(JSONObject o, String key) {
        Object v = o.opt(key);
        return v == null || v == JSONObject.NULL ? null : v.toString();
    }

    static JSONObject copy(JSONObject o) {
        JSONObject n = new JSONObject();
        for (java.util.Iterator<String> it = o.keys(); it.hasNext(); ) {
            String k = it.next();
            put(n, k, o.opt(k));
        }
        return n;
    }

    static String msg(Throwable e) {
        String m = e.getMessage();
        if (e instanceof OutOfMemoryError) return "内存不足，请缩小范围";
        return m == null || m.isEmpty() ? e.getClass().getSimpleName() : m;
    }

    static double r3(double v) { return Math.round(v * 1000) / 1000.0; }
    static double r2(double v) { return Math.round(v * 100) / 100.0; }
}
