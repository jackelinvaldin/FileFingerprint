package cn.fileprint.app;

import android.graphics.Bitmap;

import java.io.ByteArrayOutputStream;
import java.io.FileInputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.channels.FileChannel;
import java.util.Arrays;
import java.util.HashMap;
import java.util.Map;
import java.util.zip.Inflater;

/** First page of common TIFF files, which Android itself cannot read: gray, palette and
 *  RGB(A) in strips or tiles, stored plain or with PackBits, LZW, Deflate or JPEG. */
final class Tiff {
    int width, height, orientation;
    private ByteBuffer b;
    private final Map<Integer, long[]> tags = new HashMap<>();
    private byte[] tables;

    static Tiff open(FileInputStream in) throws IOException {
        FileChannel ch = in.getChannel();
        long size = ch.size();
        if (size < 8 || size > Pics.MAX_BYTES) return null;
        ByteBuffer b = ch.map(FileChannel.MapMode.READ_ONLY, 0, size);
        int mark = b.getShort(0);
        if (mark == 0x4949) b.order(ByteOrder.LITTLE_ENDIAN);
        else if (mark != 0x4d4d) return null;
        if (b.getShort(2) != 42) return null;
        try {
            Tiff t = new Tiff();
            t.b = b;
            t.directory(b.getInt(4));
            t.width = (int) t.tag(256, 0);
            t.height = (int) t.tag(257, 0);
            t.orientation = (int) t.tag(274, 1);
            return t.width > 0 && t.height > 0 ? t : null;
        } catch (RuntimeException e) {
            return null;
        }
    }

    private void directory(int at) {
        int n = b.getShort(at) & 0xffff;
        for (int i = 0; i < n; i++) {
            int e = at + 2 + i * 12, tag = b.getShort(e) & 0xffff, type = b.getShort(e + 2), count = b.getInt(e + 4);
            int unit = switch (type) { case 1, 2, 6, 7 -> 1; case 3, 8 -> 2; case 4, 9, 13 -> 4; default -> 0; };
            if (unit == 0 || count < 1 || (long) count * unit > b.capacity()) continue;
            int from = count * unit <= 4 ? e + 8 : b.getInt(e + 8);
            if (tag == 347) {
                tables = new byte[count];
                for (int k = 0; k < count; k++) tables[k] = b.get(from + k);
                continue;
            }
            long[] v = new long[count];
            for (int k = 0; k < count; k++)
                v[k] = unit == 1 ? b.get(from + k) & 255 : unit == 2 ? b.getShort(from + k * 2) & 0xffff : b.getInt(from + k * 4) & 0xffffffffL;
            tags.put(tag, v);
        }
    }

    private long tag(int id, long other) {
        long[] v = tags.get(id);
        return v == null ? other : v[0];
    }

    Bitmap read(int step) throws IOException {
        int bits = (int) tag(258, 1), coding = (int) tag(259, 1), kind = (int) tag(262, 1), parts = (int) tag(277, 1);
        int planar = (int) tag(284, 1), predictor = (int) tag(317, 1);
        boolean tiled = tags.containsKey(324);
        int tw = tiled ? (int) tag(322, width) : width, th = tiled ? (int) tag(323, height) : (int) Math.min(height, tag(278, height));
        long[] at = tags.get(tiled ? 324 : 273), len = tags.get(tiled ? 325 : 279);
        if (at == null || len == null || planar != 1 || kind > 3 && kind != 6 || bits != 1 && bits != 4 && bits != 8 && bits != 16
                || predictor > 2 || th <= 0 || tw <= 0 || coding == 6 || kind == 6 && coding != 7)
            throw new IOException("不支持这种 TIFF 编码");
        long[] colors = tags.get(320);
        int ow = (width + step - 1) / step, oh = (height + step - 1) / step;
        int[] out = new int[ow * oh];
        Arrays.fill(out, 0xff000000);
        int across = (width + tw - 1) / tw, line = (tw * parts * bits + 7) / 8;
        for (int i = 0; i < Math.min(at.length, len.length); i++) {
            int left = i % across * tw, top = i / across * th;
            if (top >= height) break;
            int rows = tiled ? th : Math.min(th, height - top);
            byte[] raw = new byte[(int) Math.min(len[i], b.capacity() - at[i])];
            ByteBuffer d = b.duplicate();
            d.position((int) at[i]);
            d.get(raw);
            if (coding == 7) {
                jpeg(raw, left, top, step, out, ow);
                continue;
            }
            byte[] p = switch (coding) {
                case 1 -> raw;
                case 5 -> lzw(raw, line * rows);
                case 8, 32946 -> inflate(raw, line * rows);
                case 32773 -> unpack(raw, line * rows);
                default -> throw new IOException("不支持这种 TIFF 编码");
            };
            if (p.length < line * rows) p = Arrays.copyOf(p, line * rows);
            if (predictor == 2 && bits == 8)
                for (int y = 0; y < rows; y++)
                    for (int x = parts; x < line; x++) p[y * line + x] += p[y * line + x - parts];
            boolean wideLittle = bits == 16 && b.order() == ByteOrder.LITTLE_ENDIAN;
            for (int y = (step - top % step) % step; y < rows && top + y < height; y += step)
                for (int x = (step - left % step) % step; x < tw && left + x < width; x += step) {
                    int color;
                    if (parts >= 3 && kind == 2) {
                        int o = y * line + x * parts * bits / 8, g = bits / 8, k = wideLittle ? 1 : 0;
                        int a = parts > 3 && tags.containsKey(338) && tag(338, 0) != 0 ? p[o + 3 * g + k] & 255 : 255;
                        color = a << 24 | (p[o + k] & 255) << 16 | (p[o + g + k] & 255) << 8 | p[o + 2 * g + k] & 255;
                    } else {
                        int v, place = x * parts;
                        if (bits == 8) v = p[y * line + place] & 255;
                        else if (bits == 16) v = p[y * line + place * 2 + (wideLittle ? 1 : 0)] & 255;
                        else v = p[y * line + place * bits / 8] >> (8 - bits - place * bits % 8) & (1 << bits) - 1;
                        if (kind == 3 && colors != null) {
                            int n = colors.length / 3;
                            v = Math.min(v, n - 1);
                            color = 0xff000000 | (int) (colors[v] >> 8) << 16 | (int) (colors[n + v] >> 8) << 8 | (int) (colors[2 * n + v] >> 8);
                        } else {
                            if (bits < 8) v = v * 255 / ((1 << bits) - 1);
                            if (kind == 0) v = 255 - v;
                            color = 0xff000000 | v * 0x10101;
                        }
                    }
                    out[(top + y) / step * ow + (left + x) / step] = color;
                }
        }
        boolean clear = false;
        for (int c : out) if (c >>> 24 != 255) { clear = true; break; }
        Bitmap map = Bitmap.createBitmap(ow, oh, Bitmap.Config.ARGB_8888);
        map.setHasAlpha(clear);
        map.setPixels(out, 0, ow, 0, 0, ow, oh);
        return map;
    }

    private void jpeg(byte[] raw, int left, int top, int step, int[] out, int ow) throws IOException {
        byte[] whole = raw;
        if (tables != null && tables.length > 4) {
            whole = new byte[tables.length - 2 + raw.length - 2];
            System.arraycopy(tables, 0, whole, 0, tables.length - 2);
            System.arraycopy(raw, 2, whole, tables.length - 2, raw.length - 2);
        }
        Bitmap m = android.graphics.BitmapFactory.decodeByteArray(whole, 0, whole.length);
        if (m == null) throw new IOException("图片损坏、无法读取或格式不受支持");
        for (int y = (step - top % step) % step; y < m.getHeight() && top + y < height; y += step)
            for (int x = (step - left % step) % step; x < m.getWidth() && left + x < width; x += step)
                out[(top + y) / step * ow + (left + x) / step] = m.getPixel(x, y);
        m.recycle();
    }

    private static byte[] inflate(byte[] raw, int size) throws IOException {
        Inflater z = new Inflater();
        z.setInput(raw);
        byte[] out = new byte[size];
        int at = 0;
        try {
            while (at < size) {
                int n = z.inflate(out, at, size - at);
                if (n <= 0) break;
                at += n;
            }
        } catch (java.util.zip.DataFormatException e) {
            throw new IOException("图片损坏、无法读取或格式不受支持");
        } finally {
            z.end();
        }
        return out;
    }

    private static byte[] unpack(byte[] raw, int size) {
        byte[] out = new byte[size];
        int at = 0, i = 0;
        while (i < raw.length && at < size) {
            int n = raw[i++];
            if (n >= 0) {
                n = Math.min(n + 1, Math.min(size - at, raw.length - i));
                System.arraycopy(raw, i, out, at, n);
                i += n;
                at += n;
            } else if (n != -128 && i < raw.length) {
                n = Math.min(1 - n, size - at);
                Arrays.fill(out, at, at + n, raw[i++]);
                at += n;
            }
        }
        return out;
    }

    private static byte[] lzw(byte[] raw, int size) {
        ByteArrayOutputStream out = new ByteArrayOutputStream(size);
        int[] before = new int[4097], length = new int[4097];
        byte[] last = new byte[4097], word = new byte[4097];
        for (int i = 0; i < 256; i++) { last[i] = (byte) i; length[i] = 1; before[i] = -1; }
        int next = 258, wide = 9, old = -1, hold = 0, have = 0;
        byte first = 0;
        for (byte v : raw) {
            hold = hold << 8 | v & 255;
            have += 8;
            if (have < wide) continue;
            int code = hold >> (have - wide) & (1 << wide) - 1;
            have -= wide;
            if (code == 257 || out.size() >= size) break;
            if (code == 256) { next = 258; wide = 9; old = -1; continue; }
            if (code > next || code == next && old < 0) break;
            int from = code < next ? code : old, n = length[from];
            for (int k = n - 1, c = from; k >= 0; k--, c = before[c]) word[k] = last[c];
            if (code == next) word[n++] = first;
            first = word[0];
            out.write(word, 0, n);
            if (old >= 0 && next < 4096) { before[next] = old; last[next] = first; length[next] = length[old] + 1; next++; }
            if (next >= (1 << wide) - 1 && wide < 12) wide++;
            old = code;
        }
        return out.toByteArray();
    }
}
