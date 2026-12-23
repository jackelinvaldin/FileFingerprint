package cn.fileprint.app;

import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteStatement;

import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/** The same tables as the desktop edition, in a database only this app can read. */
final class Db {
    interface Work<T> { T run(SQLiteDatabase d) throws Exception; }

    /** Used by every query that looks for files still in their place. */
    static final String LIVE = " NOT EXISTS(SELECT 1 FROM operations o WHERE o.file_id=f.id AND (o.state IN ('prepared','review'))) "
            + "AND (q.state IS NULL OR (q.state='restored' AND (q.restored_path IS NULL OR q.restored_path=f.path))) ";
    static final String STATE = " CASE WHEN EXISTS(SELECT 1 FROM operations o WHERE o.file_id=f.id AND o.state IN ('prepared','review')) THEN 'review' "
            + "WHEN q.state='restored' AND q.restored_path IS NOT NULL AND q.restored_path!=f.path THEN 'renamed' "
            + "ELSE COALESCE(q.state,'original') END ";
    static final String FROM = " FROM files f LEFT JOIN quarantine q ON q.id=f.id WHERE f.task=? ";

    private final SQLiteDatabase d;

    Db(Context c) {
        d = c.openOrCreateDatabase("records.sqlite3", Context.MODE_ENABLE_WRITE_AHEAD_LOGGING, null);
        for (String sql : SCHEMA.split(";")) if (!sql.isBlank()) d.execSQL(sql);
    }

    private static final String SCHEMA = """
            CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,created TEXT,status TEXT,config TEXT,stats TEXT);
            CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY,task TEXT,path TEXT,name TEXT,size INTEGER,mtime TEXT,dev TEXT,ino TEXT,sha TEXT,grp TEXT,phash TEXT);
            CREATE INDEX IF NOT EXISTS task_files ON files(task,grp);
            CREATE INDEX IF NOT EXISTS task_pictures ON files(task,path) WHERE phash IS NOT NULL;
            CREATE TABLE IF NOT EXISTS errors(id INTEGER PRIMARY KEY,task TEXT,path TEXT,message TEXT);
            CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY,task TEXT,created TEXT,expires INTEGER,status TEXT,items TEXT);
            CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY,batch TEXT,task TEXT,file_id TEXT,kind TEXT,source TEXT,target TEXT,sha TEXT,size INTEGER,state TEXT,created TEXT,updated TEXT,error TEXT);
            CREATE INDEX IF NOT EXISTS op_time ON operations(created);
            CREATE INDEX IF NOT EXISTS file_operations ON operations(file_id,kind,state);
            CREATE TABLE IF NOT EXISTS quarantine(id TEXT PRIMARY KEY,task TEXT,original TEXT,path TEXT,sha TEXT,size INTEGER,state TEXT,created TEXT,updated TEXT,restored_path TEXT);
            CREATE TABLE IF NOT EXISTS bin_tasks(id TEXT PRIMARY KEY,config TEXT);
            CREATE TABLE IF NOT EXISTS bin_files(id TEXT PRIMARY KEY,task TEXT,path TEXT,size INTEGER,mtime TEXT,dev TEXT,ino TEXT,sha TEXT,grp TEXT);
            CREATE INDEX IF NOT EXISTS bin_group ON bin_files(task,grp);
            CREATE TABLE IF NOT EXISTS image_reviews(task TEXT,a TEXT,b TEXT,decision TEXT,updated TEXT,PRIMARY KEY(task,a,b));
            CREATE TABLE IF NOT EXISTS ai_runs(task TEXT PRIMARY KEY,model TEXT NOT NULL,summary TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS ai_candidates(task TEXT NOT NULL,a TEXT NOT NULL,b TEXT NOT NULL,content_key TEXT NOT NULL,features TEXT NOT NULL,manual INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(task,a,b));
            CREATE TABLE IF NOT EXISTS ai_cache(model TEXT NOT NULL,sha TEXT NOT NULL,vector BLOB NOT NULL,phash TEXT,crop TEXT,PRIMARY KEY(model,sha));
            CREATE TABLE IF NOT EXISTS ai_lessons(task TEXT NOT NULL,a TEXT NOT NULL,b TEXT NOT NULL,model TEXT NOT NULL,content_key TEXT NOT NULL,features TEXT NOT NULL,decision TEXT NOT NULL,PRIMARY KEY(task,a,b));
            CREATE INDEX IF NOT EXISTS lesson_content ON ai_lessons(model,content_key);
            CREATE TABLE IF NOT EXISTS preferences(key TEXT PRIMARY KEY,value TEXT NOT NULL)
            """;

    static final String[] AI_TABLES = {"ai_lessons", "ai_candidates", "ai_runs", "ai_cache"};

    private static String[] text(Object[] args) {
        String[] s = new String[args.length];
        for (int i = 0; i < args.length; i++) s[i] = String.valueOf(args[i]);
        return s;
    }

    Cursor query(String sql, Object... args) { return d.rawQuery(sql, text(args)); }

    static JSONObject row(Cursor c) {
        JSONObject o = new JSONObject();
        for (int i = 0; i < c.getColumnCount(); i++) {
            Object v = switch (c.getType(i)) {
                case Cursor.FIELD_TYPE_INTEGER -> c.getLong(i);
                case Cursor.FIELD_TYPE_FLOAT -> c.getDouble(i);
                case Cursor.FIELD_TYPE_NULL -> null;
                default -> c.getString(i);
            };
            U.put(o, c.getColumnName(i), v);
        }
        return o;
    }

    List<JSONObject> rows(String sql, Object... args) {
        List<JSONObject> out = new ArrayList<>();
        try (Cursor c = query(sql, args)) {
            while (c.moveToNext()) out.add(row(c));
        }
        return out;
    }

    JSONObject one(String sql, Object... args) {
        try (Cursor c = query(sql, args)) {
            if (!c.moveToFirst()) throw new U.Bad("记录不存在");
            return row(c);
        }
    }

    boolean any(String sql, Object... args) {
        try (Cursor c = query(sql, args)) {
            return c.moveToFirst();
        }
    }

    long number(String sql, Object... args) {
        try (Cursor c = query(sql, args)) {
            return c.moveToFirst() ? c.getLong(0) : 0;
        }
    }

    String value(String sql, Object... args) {
        try (Cursor c = query(sql, args)) {
            return c.moveToFirst() ? c.getString(0) : null;
        }
    }

    static void bind(SQLiteStatement s, Object... args) {
        s.clearBindings();
        for (int i = 0; i < args.length; i++) {
            Object v = args[i];
            if (v == null || v == JSONObject.NULL) s.bindNull(i + 1);
            else if (v instanceof byte[] b) s.bindBlob(i + 1, b);
            else if (v instanceof Double || v instanceof Float) s.bindDouble(i + 1, ((Number) v).doubleValue());
            else if (v instanceof Number n) s.bindLong(i + 1, n.longValue());
            else s.bindString(i + 1, v.toString());
        }
    }

    /** Runs one statement and returns the number of changed rows. */
    int run(String sql, Object... args) {
        try (SQLiteStatement s = d.compileStatement(sql)) {
            bind(s, args);
            return s.executeUpdateDelete();
        }
    }

    SQLiteStatement prepare(String sql) { return d.compileStatement(sql); }

    /** All or nothing. */
    <T> T together(Work<T> work) {
        d.beginTransactionNonExclusive();
        try {
            T value = work.run(d);
            d.setTransactionSuccessful();
            return value;
        } catch (RuntimeException e) {
            throw e;
        } catch (Exception e) {
            throw new IllegalStateException(U.msg(e), e);
        } finally {
            d.endTransaction();
        }
    }

    void pragma(String sql) {
        try (Cursor c = d.rawQuery(sql, null)) { c.moveToFirst(); }
    }
}
