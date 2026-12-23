package cn.fileprint.app;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Matrix;
import android.media.ExifInterface;
import android.os.Build;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.FileInputStream;
import java.io.IOException;
import java.util.Set;

/** Decoding, scaling and perceptual hashing of pictures. */
final class Pics {
    private Pics() {}

    static final Set<String> TYPES = Set.of("jpg", "jpeg", "png", "bmp", "webp", "tif", "tiff", "gif", "heic", "heif", "avif");
    static final long MAX_BYTES = 128L << 20;
    static final long MAX_PIXELS = 250_000_000L;

    static boolean is(String name) { return TYPES.contains(Fs.suffix(name)); }

    static final String SQL;
    static {
        StringBuilder s = new StringBuilder("(");
        for (String t : TYPES) s.append(s.length() > 1 ? " OR " : "").append("lower(f.name) LIKE '%_.").append(t).append("'");
        SQL = s.append(")").toString();
    }

    static final class Shot {
        Bitmap map;
        int width, height;   // as seen, after turning
        int turned = 1;      // turning still to be done
    }

    private static int orientation(FileInputStream in, String mime) throws IOException {
        // Decoders for HEIF and AVIF turn the picture by themselves.
        if (mime != null && (mime.contains("hei") || mime.contains("avif"))) return 1;
        Fs.rewind(in);
        try {
            return new ExifInterface(new Shield(in)).getAttributeInt(ExifInterface.TAG_ORIENTATION, 1);
        } catch (Exception | LinkageError e) {
            return 1;
        }
    }

    private static Matrix turn(int o) {
        Matrix m = new Matrix();
        switch (o) {
            case 2 -> m.setScale(-1, 1);
            case 3 -> m.setRotate(180);
            case 4 -> m.setScale(1, -1);
            case 5 -> { m.setRotate(90); m.postScale(-1, 1); }
            case 6 -> m.setRotate(90);
            case 7 -> { m.setRotate(-90); m.postScale(-1, 1); }
            case 8 -> m.setRotate(-90);
            default -> { }
        }
        return m;
    }

    /** Keeps decoders from closing the guarded stream they read from. */
    private static final class Shield extends BufferedInputStream {
        Shield(FileInputStream in) { super(in, 65536); }
        @Override public void close() { }
    }

    /**
     * Decodes so that the long side has at least {@code edge} pixels where the picture has them.
     * With {@code exact} it is scaled down to exactly that. {@code raw} leaves the color below
     * transparent parts as it is stored.
     */
    static Shot decode(FileInputStream in, int edge, boolean exact, boolean raw) throws IOException {
        BitmapFactory.Options o = new BitmapFactory.Options();
        o.inJustDecodeBounds = true;
        Fs.rewind(in);
        BitmapFactory.decodeStream(new Shield(in), null, o);
        Bitmap map;
        int w = o.outWidth, h = o.outHeight, turn = 1;
        if (w <= 0 || h <= 0) {
            Fs.rewind(in);
            Tiff t = Tiff.open(in);
            if (t == null) throw new IOException("图片损坏、无法读取或格式不受支持");
            w = t.width;
            h = t.height;
            if ((long) w * h > MAX_PIXELS) throw new U.Bad("图片尺寸过大，已跳过识别");
            map = t.read(sample(w, h, edge));
            turn = t.orientation;
        } else {
            if ((long) w * h > MAX_PIXELS || Math.max(w, h) > 65535) throw new U.Bad("图片尺寸过大，已跳过识别");
            String mime = o.outMimeType;
            o = new BitmapFactory.Options();
            o.inSampleSize = sample(w, h, edge);
            o.inPreferredConfig = Bitmap.Config.ARGB_8888;
            o.inPremultiplied = !raw;
            Fs.rewind(in);
            map = BitmapFactory.decodeStream(new Shield(in), null, o);
            if (map == null) throw new IOException("图片损坏、无法读取或格式不受支持");
            if (Build.VERSION.SDK_INT >= 26 && map.getConfig() != Bitmap.Config.ARGB_8888 && !raw) {
                Bitmap plain = map.copy(Bitmap.Config.ARGB_8888, false);
                map.recycle();
                map = plain;
            }
            turn = orientation(in, mime);
        }
        // Pictures without the tag report 0.
        if (turn < 1 || turn > 8) turn = 1;
        Shot s = new Shot();
        boolean side = turn >= 5 && turn <= 8;
        s.width = side ? h : w;
        s.height = side ? w : h;
        int length = Math.max(map.getWidth(), map.getHeight());
        if (!raw && (turn != 1 || exact && length > edge)) {
            Matrix m = turn(turn);
            if (exact && length > edge) m.postScale((float) edge / length, (float) edge / length);
            Bitmap turned = Bitmap.createBitmap(map, 0, 0, map.getWidth(), map.getHeight(), m, true);
            if (turned != map) map.recycle();
            map = turned;
        }
        s.map = map;
        s.turned = raw ? turn : 1;
        return s;
    }

    static int sample(int w, int h, int edge) {
        int n = 1;
        // The short side keeps enough detail for a 32 by 32 frequency map.
        while (Math.max(w, h) / (n * 2) >= edge && Math.min(w, h) / (n * 2) >= Math.min(256, edge / 3)) n *= 2;
        return n;
    }

    static byte[] encode(Shot s) {
        ByteArrayOutputStream out = new ByteArrayOutputStream(1 << 16);
        boolean clear = s.map.hasAlpha();
        s.map.compress(clear ? Bitmap.CompressFormat.PNG : Bitmap.CompressFormat.JPEG, 88, out);
        s.map.recycle();
        return out.toByteArray();
    }

    // --- raw pixels ----------------------------------------------------------------

    /** Three planes of 8-bit color, turned upright. */
    static final class Rgb {
        int w, h;
        int[] px;      // 0xAARRGGBB
        boolean alpha;

        static Rgb of(FileInputStream in) throws IOException {
            Shot s = decode(in, 768, false, true);
            Rgb r = new Rgb();
            int w = s.map.getWidth(), h = s.map.getHeight();
            int[] px = new int[w * h];
            s.map.getPixels(px, 0, w, 0, 0, w, h);
            r.alpha = s.map.hasAlpha();
            s.map.recycle();
            r.w = w;
            r.h = h;
            r.px = px;
            if (s.turned != 1) r.turn(s.turned);
            return r;
        }

        private void turn(int o) {
            boolean side = o >= 5;
            int nw = side ? h : w, nh = side ? w : h;
            int[] out = new int[px.length];
            for (int y = 0; y < h; y++)
                for (int x = 0; x < w; x++) {
                    int nx, ny;
                    switch (o) {
                        case 2 -> { nx = w - 1 - x; ny = y; }
                        case 3 -> { nx = w - 1 - x; ny = h - 1 - y; }
                        case 4 -> { nx = x; ny = h - 1 - y; }
                        case 5 -> { nx = y; ny = x; }
                        case 6 -> { nx = h - 1 - y; ny = x; }
                        case 7 -> { nx = h - 1 - y; ny = w - 1 - x; }
                        default -> { nx = y; ny = w - 1 - x; }
                    }
                    out[ny * nw + nx] = px[y * w + x];
                }
            px = out;
            w = nw;
            h = nh;
        }

        /** Paints transparent parts white, as the desktop does before looking at a picture. */
        void white() {
            if (!alpha) return;
            for (int i = 0; i < px.length; i++) {
                int p = px[i], a = p >>> 24;
                if (a == 255) continue;
                int v = 0xff;
                for (int s = 16; s >= 0; s -= 8) {
                    int t = ((p >> s) & 255) * a + 255 * (255 - a) + 128;
                    v = v << 8 | ((t + (t >> 8)) >> 8);
                }
                px[i] = v;
            }
            alpha = false;
        }

        byte[] gray() {
            byte[] g = new byte[px.length];
            for (int i = 0; i < g.length; i++) {
                int p = px[i];
                g[i] = (byte) ((((p >> 16) & 255) * 19595 + ((p >> 8) & 255) * 38470 + (p & 255) * 7471 + 0x8000) >> 16);
            }
            return g;
        }

        byte[] plane(int shift) {
            byte[] g = new byte[px.length];
            for (int i = 0; i < g.length; i++) g[i] = (byte) (px[i] >> shift);
            return g;
        }
    }

    // --- resampling, in the fixed-point arithmetic of Pillow -----------------------

    private static double lanczos(double x) {
        if (x < -3 || x >= 3) return 0;
        return sinc(x) * sinc(x / 3);
    }

    private static double sinc(double x) {
        if (x == 0) return 1;
        x *= Math.PI;
        return Math.sin(x) / x;
    }

    private static double triangle(double x) {
        x = Math.abs(x);
        return x < 1 ? 1 - x : 0;
    }

    private static final int BITS = 22;

    private static int[][] weights(int from, int to, boolean smooth) {
        double scale = (double) from / to, stretch = Math.max(1, scale), reach = (smooth ? 3 : 1) * stretch;
        int[][] all = new int[to][];
        for (int i = 0; i < to; i++) {
            double mid = (i + .5) * scale;
            int lo = Math.max(0, (int) (mid - reach + .5)), hi = Math.min(from, (int) (mid + reach + .5));
            double[] k = new double[hi - lo];
            double sum = 0;
            for (int x = 0; x < k.length; x++) {
                double at = (x + lo - mid + .5) / stretch;
                sum += k[x] = smooth ? lanczos(at) : triangle(at);
            }
            int[] row = new int[k.length + 1];
            row[0] = lo;
            for (int x = 0; x < k.length; x++) {
                double v = (sum != 0 ? k[x] / sum : k[x]) * (1 << BITS);
                row[x + 1] = (int) (v < 0 ? v - .5 : v + .5);
            }
            all[i] = row;
        }
        return all;
    }

    static byte[] resize(byte[] g, int w, int left, int top, int cw, int ch, int tw, int th, boolean smooth) {
        int[][] kx = weights(cw, tw, smooth), ky = weights(ch, th, smooth);
        byte[] mid = new byte[tw * ch];
        for (int y = 0; y < ch; y++) {
            int base = (top + y) * w + left;
            for (int x = 0; x < tw; x++) {
                int[] k = kx[x];
                int at = base + k[0], sum = 1 << (BITS - 1);
                for (int i = 1; i < k.length; i++) sum += (g[at++] & 255) * k[i];
                mid[y * tw + x] = clip(sum);
            }
        }
        byte[] out = new byte[tw * th];
        for (int y = 0; y < th; y++) {
            int[] k = ky[y];
            for (int x = 0; x < tw; x++) {
                int at = k[0] * tw + x, sum = 1 << (BITS - 1);
                for (int i = 1; i < k.length; i++, at += tw) sum += (mid[at] & 255) * k[i];
                out[y * tw + x] = clip(sum);
            }
        }
        return out;
    }

    private static byte clip(int v) {
        v >>= BITS;
        return (byte) (v < 0 ? 0 : v > 255 ? 255 : v);
    }

    // --- perceptual hash: the lowest 8 by 8 frequencies against their median --------

    private static final double[][] COS = new double[8][32];
    static {
        for (int k = 0; k < 8; k++) for (int n = 0; n < 32; n++) COS[k][n] = 2 * Math.cos(Math.PI * k * (2 * n + 1) / 64);
    }

    static String hash(byte[] g, int w, int left, int top, int cw, int ch) {
        byte[] small = resize(g, w, left, top, cw, ch, 32, 32, true);
        double[][] rows = new double[8][32];
        for (int k = 0; k < 8; k++)
            for (int x = 0; x < 32; x++) {
                double s = 0;
                for (int y = 0; y < 32; y++) s += (small[y * 32 + x] & 255) * COS[k][y];
                rows[k][x] = s;
            }
        double[] low = new double[64];
        for (int k = 0; k < 8; k++)
            for (int j = 0; j < 8; j++) {
                double s = 0;
                for (int x = 0; x < 32; x++) s += rows[k][x] * COS[j][x];
                low[k * 8 + j] = s;
            }
        double[] sorted = low.clone();
        java.util.Arrays.sort(sorted);
        double median = (sorted[31] + sorted[32]) / 2;
        long bits = 0;
        for (double v : low) bits = bits << 1 | (v > median ? 1 : 0);
        return U.hex64(bits);
    }

    static String hash(Rgb r) { return hash(r.gray(), r.w, 0, 0, r.w, r.h); }

    /** Hashes of the middle of the picture, for finding cropped versions. */
    static String crops(Rgb r) {
        byte[] g = r.gray();
        StringBuilder s = new StringBuilder();
        for (int p : new int[]{10, 20}) {
            int dx = r.w * p / 100, dy = r.h * p / 100;
            int x2 = Math.max(dx + 1, r.w * (100 - p) / 100), y2 = Math.max(dy + 1, r.h * (100 - p) / 100);
            s.append(hash(g, r.w, dx, dy, x2 - dx, y2 - dy));
        }
        return s.toString();
    }
}
