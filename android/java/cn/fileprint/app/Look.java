package cn.fileprint.app;

import android.content.Context;
import android.content.res.Configuration;

import org.json.JSONObject;

import java.util.Map;

/** The look of the last session, known before the page runs. */
final class Look {
    private Look() {}

    // Hue and chroma per theme, equal to the tokens of the page.
    private static final Map<String, double[]> THEMES = Map.of("ocean", new double[]{238, .115}, "jade", new double[]{168, .095}, "amber", new double[]{66, .115},
            "rose", new double[]{8, .165}, "slate", new double[]{250, .022}, "aurora", new double[]{345, .17}, "lagoon", new double[]{172, .1}, "sunset", new double[]{28, .17});

    static double[] of(String theme) { return THEMES.get(theme); }

    static boolean night(Context c) {
        return (c.getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
    }

    static boolean dark(Context c, JSONObject display) {
        String mode = display.optString("mode");
        return mode.equals("auto") ? night(c) : mode.equals("dark");
    }

    /** The color of deep water in a theme, clipped to sRGB the way the page shows it. */
    static int deep(String theme, boolean dark) {
        double[] t = THEMES.getOrDefault(theme, THEMES.get("ocean"));
        double light = dark ? .275 : .40, chroma = t[1] * .95, a = chroma * Math.cos(Math.toRadians(t[0])), b = chroma * Math.sin(Math.toRadians(t[0]));
        double l = Math.pow(light + .3963377774 * a + .2158037573 * b, 3), m = Math.pow(light - .1055613458 * a - .0638541728 * b, 3), s = Math.pow(light - .0894841775 * a - 1.2914855480 * b, 3);
        double[] rgb = {4.0767416621 * l - 3.3077115913 * m + .2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - .3413193965 * s, -.0041960863 * l - .7034186147 * m + 1.7076147010 * s};
        int c = 0xff;
        for (double v : rgb) {
            v = Math.max(0, Math.min(1, v));
            c = c << 8 | (int) Math.round(255 * (v <= .0031308 ? 12.92 * v : 1.055 * Math.pow(v, 1 / 2.4) - .055));
        }
        return c;
    }

    static String dress(String html, Context c, JSONObject d, String insets) {
        String root = "<html lang=\"zh-CN\" data-phone data-theme=\"" + d.optString("theme") + "\" data-mode=\"" + (dark(c, d) ? "dark" : "light") + "\" data-look=\"" + d.optString("mode")
                + "\" data-scale=\"" + d.optInt("scale") + "\" data-night=\"" + (night(c) ? 1 : 0) + "\" data-full" + (d.optBoolean("motion") ? "" : " class=\"still\"") + " style=\"" + insets + "\">";
        int at = html.indexOf("<html");
        return html.substring(0, at) + root + html.substring(html.indexOf('>', at) + 1);
    }
}
