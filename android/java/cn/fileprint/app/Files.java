package cn.fileprint.app;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileNotFoundException;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/** Hands a file the user opens or shares to the app they chose, read-only and by a one-time name. */
public final class Files extends ContentProvider {
    private static final Map<String, String> GIVEN = new ConcurrentHashMap<>();

    static Uri uri(String path) {
        String id = U.id();
        GIVEN.put(id, path);
        return new Uri.Builder().scheme("content").authority("cn.fileprint.app.files").appendPath(id).appendPath(Fs.name(path)).build();
    }

    private static File file(Uri uri) {
        String path = uri.getPathSegments().isEmpty() ? null : GIVEN.get(uri.getPathSegments().get(0));
        return path == null ? null : new File(path);
    }

    @Override public boolean onCreate() { return true; }

    @Override public String getType(Uri uri) {
        File f = file(uri);
        return f == null ? null : Core.mime(f.getName());
    }

    @Override public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        File f = file(uri);
        if (f == null || !mode.equals("r")) throw new FileNotFoundException();
        return ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override public Cursor query(Uri uri, String[] want, String s, String[] a, String o) {
        File f = file(uri);
        if (want == null) want = new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
        MatrixCursor c = new MatrixCursor(want);
        if (f == null) return c;
        Object[] row = new Object[want.length];
        for (int i = 0; i < want.length; i++) row[i] = want[i].equals(OpenableColumns.DISPLAY_NAME) ? f.getName() : want[i].equals(OpenableColumns.SIZE) ? f.length() : null;
        c.addRow(row);
        return c;
    }

    @Override public Uri insert(Uri u, ContentValues v) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri u, String s, String[] a) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri u, ContentValues v, String s, String[] a) { throw new UnsupportedOperationException(); }
}
