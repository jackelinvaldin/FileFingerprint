package cn.fileprint.app;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.ArrayList;
import java.util.List;

/** The trained pair head of the desktop edition, number for number. */
final class Matcher {
    static final int DIM = 1280, INPUTS = 10, WIDTH = 16, SKETCH = 32, FEATURES = 34;
    static final float PREFILTER = .5f;

    final float[] center = new float[DIM], mu = new float[INPUTS], scale = new float[INPUTS], w = new float[INPUTS * WIDTH],
            b = new float[WIDTH], head = new float[WIDTH];
    float bias, cut, norm;
    /** Fixed signs that shrink a picture vector to 32 numbers. */
    final byte[] signs = new byte[DIM * SKETCH];

    Matcher(byte[] raw) {
        ByteBuffer d = ByteBuffer.wrap(raw).order(ByteOrder.LITTLE_ENDIAN);
        for (float[] a : new float[][]{center, mu, scale, w, b, head}) for (int i = 0; i < a.length; i++) a[i] = d.getFloat();
        bias = d.getFloat();
        cut = d.getFloat();
        for (int i = 0; i < signs.length; i += 8) {
            int v = d.get();
            for (int k = 0; k < 8; k++) signs[i + k] = (byte) ((v >> (7 - k) & 1) == 1 ? 1 : -1);
        }
        if (d.hasRemaining()) throw new IllegalStateException("模型参数损坏");
        for (float x : center) norm += x * x;
    }

    static final class Attr {
        final float[] dot, den, mass, peak;
        final long[] h, ht, near, far;
        Attr(int n) {
            dot = new float[n]; den = new float[n]; mass = new float[n]; peak = new float[n];
            h = new long[n]; ht = new long[n]; near = new long[n]; far = new long[n];
        }
    }

    static long flip(long x) {
        long y = 0;
        for (int r = 0; r < 8; r++) for (int c = 0; c < 8; c++) if ((x >>> (63 - (r * 8 + c)) & 1) == 1) y |= 1L << (63 - (c * 8 + r));
        return y;
    }

    void describe(Attr a, int i, float[] v, String hash, String crops) {
        double dot = 0, sum = 0;
        float peak = Float.NEGATIVE_INFINITY;
        for (int k = 0; k < DIM; k++) {
            dot += v[k] * center[k];
            sum += v[k];
            if (v[k] > peak) peak = v[k];
        }
        a.dot[i] = (float) dot;
        a.den[i] = (float) Math.sqrt(Math.max(1 - 2 * dot + norm, 1e-8));
        a.mass[i] = (float) (sum / Math.sqrt(DIM));
        a.peak[i] = peak;
        a.h[i] = Long.parseUnsignedLong(hash, 16);
        a.ht[i] = flip(a.h[i]);
        a.near[i] = Long.parseUnsignedLong(crops.substring(0, 16), 16);
        a.far[i] = Long.parseUnsignedLong(crops.substring(16), 16);
    }

    private static int distance(long x) {
        long y = x ^ 0x5555555555555555L, f = 0x00ff00ff00ff00ffL;
        return Math.min(Math.min(Long.bitCount(x), Long.bitCount(y)), Math.min(Long.bitCount(x ^ f), Long.bitCount(y ^ f)));
    }

    private static int cropped(Attr a, int l, int r) {
        return Math.min(Math.min(distance(a.near[l] ^ a.h[r]), distance(a.near[l] ^ a.ht[r])),
                Math.min(distance(a.far[l] ^ a.h[r]), distance(a.far[l] ^ a.ht[r])));
    }

    static float likeness(Attr a, int i, int j) { return 1 - Long.bitCount(a.h[i] ^ a.h[j]) / 64f; }

    float logit(Attr a, int i, int j, float cos, float[] x) {
        double c = (cos - a.dot[i] - a.dot[j] + norm) / (a.den[i] * a.den[j]);
        x[0] = cos;
        x[1] = (float) Math.max(-1, Math.min(1, c));
        x[2] = likeness(a, i, j);
        x[3] = 1 - Math.min(distance(a.h[i] ^ a.h[j]), distance(a.h[i] ^ a.ht[j])) / 64f;
        x[4] = a.dot[i] + a.dot[j];
        x[5] = a.mass[i] + a.mass[j];
        x[6] = Math.abs(a.mass[i] - a.mass[j]);
        x[7] = a.peak[i] + a.peak[j];
        x[8] = Math.abs(a.peak[i] - a.peak[j]);
        x[9] = 1 - Math.min(cropped(a, i, j), cropped(a, j, i)) / 64f;
        for (int k = 0; k < INPUTS; k++) x[k] = Math.max(-6, Math.min(6, (x[k] - mu[k]) / scale[k]));
        double out = bias;
        for (int m = 0; m < WIDTH; m++) {
            double s = b[m];
            for (int k = 0; k < INPUTS; k++) s += x[k] * w[k * WIDTH + m];
            out += Math.tanh(s) * head[m];
        }
        return (float) out;
    }

    static double quality(double logit) { return 1 / (1 + Math.exp(-Math.max(-20, Math.min(20, logit)) / 3.5)); }

    /** What is kept of a pair: closeness, structure, a sketch of the content and the score. */
    double[] features(float[] l, float[] r, float cos, float ph, double quality) {
        double[] f = new double[FEATURES + 1];
        f[0] = Math.max(-1, Math.min(1, cos));
        f[1] = ph;
        double sum = 0;
        for (int k = 0; k < DIM; k++) {
            float v = l[k] + r[k];
            if (v == 0) continue;
            int at = k * SKETCH;
            for (int m = 0; m < SKETCH; m++) f[2 + m] += signs[at + m] * v;
        }
        for (int m = 0; m < SKETCH; m++) sum += f[2 + m] * f[2 + m];
        double n = Math.max(Math.sqrt(sum), 1e-8);
        for (int m = 0; m < SKETCH; m++) f[2 + m] = Math.rint(f[2 + m] / n * 1e7) / 1e7;
        f[FEATURES] = quality;
        return f;
    }

    static final class Hit {
        int i, j;
        float cos, ph;
        double quality;
    }

    /** Adjusts the order of the results to the decisions of the user. */
    static final class Learner {
        private double[] yes, no;

        private static double[] basis(double[] f) {
            double[] visual = new double[7], shape = new double[9], content = new double[65];
            for (int i = 0; i < 7; i++) visual[i] = Math.exp(-.5 * Math.pow((f[0] - (i + 4) / 10.) / .08, 2));
            for (int i = 0; i < 9; i++) shape[i] = Math.exp(-.5 * Math.pow((f[1] - i / 8.) / .105, 2));
            double n = 0;
            for (int i = 0; i < SKETCH; i++) {
                double v = f[2 + i], p = Math.max(0, v), m = Math.max(0, -v);
                content[i] = p * p;
                content[SKETCH + i] = m * m;
                n += content[i] * content[i] + content[SKETCH + i] * content[SKETCH + i];
            }
            n = Math.max(Math.sqrt(n), 1e-8);
            for (int i = 0; i < 64; i++) content[i] /= n;
            content[64] = .35;
            double[] x = new double[7 * 9 * 65];
            int at = 0;
            double sum = 0;
            for (double a : visual) for (double b : shape) for (double c : content) { double v = a * b * c; x[at++] = v; sum += v * v; }
            sum = Math.sqrt(sum);
            for (int i = 0; i < x.length; i++) x[i] /= sum;
            return x;
        }

        void add(double[] f, boolean similar) {
            if (yes == null) { yes = new double[7 * 9 * 65]; no = new double[yes.length]; }
            double[] x = basis(f), to = similar ? yes : no;
            for (int i = 0; i < x.length; i++) to[i] += x[i];
        }

        static double base(double[] f) { return U.r2(Math.min(100, Math.max(0, 100 * f[FEATURES]))); }

        double score(double[] f) {
            double base = base(f);
            if (yes == null) return base;
            double[] x = basis(f);
            double p = 0, n = 0;
            for (int i = 0; i < x.length; i++) { p += x[i] * yes[i]; n += x[i] * no[i]; }
            double delta = 15 * (p - n) / (2 + p + n), room = delta > 0 ? 100 - base : base;
            return U.r2(base + delta * room / (15 + room));
        }
    }

    static List<Hit> best(List<Hit> all, int limit) {
        all.sort((a, b) -> {
            int c = Double.compare(b.quality, a.quality);
            return c != 0 ? c : a.i != b.i ? Integer.compare(a.i, b.i) : Integer.compare(a.j, b.j);
        });
        return all.size() > limit ? new ArrayList<>(all.subList(0, limit)) : all;
    }
}
