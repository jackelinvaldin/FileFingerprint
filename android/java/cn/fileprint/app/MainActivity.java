package cn.fileprint.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Color;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.Display;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.View;
import android.view.ViewTreeObserver;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.window.OnBackInvokedCallback;
import android.window.OnBackInvokedDispatcher;

import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** The window: one page of the app itself, never a page from the network. */
public final class MainActivity extends Activity {
    static final String HOST = "appassets.androidplatform.net";
    static volatile boolean shown;
    private static final int OLDEST = 111;
    private static final ExecutorService CALLS = Executors.newCachedThreadPool(r -> new Thread(r, "call"));

    private final Handler main = new Handler(Looper.getMainLooper());
    private FrameLayout frame;
    private WebView web;
    private Core core;
    private volatile String insets = "";
    private volatile boolean painted, back;
    private OnBackInvokedCallback backCall;
    private boolean asked;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        core = Core.get(this);
        JSONObject d = core.display();
        int deep = Look.deep(d.optString("theme"), Look.dark(this, d));
        Window w = getWindow();
        w.setBackgroundDrawable(new android.graphics.drawable.ColorDrawable(deep));
        edge(w);
        fast(w);
        frame = new FrameLayout(this);
        setContentView(frame);
        frame.setOnApplyWindowInsetsListener((v, x) -> { fit(x); return x; });
        if (!modern()) { old(); return; }
        page(deep);
        // The splash screen stays until the page has painted its first frame.
        long began = System.nanoTime();
        frame.getViewTreeObserver().addOnPreDrawListener(new ViewTreeObserver.OnPreDrawListener() {
            @Override public boolean onPreDraw() {
                if (!painted && System.nanoTime() - began < 1_800_000_000L) return false;
                frame.getViewTreeObserver().removeOnPreDrawListener(this);
                return true;
            }
        });
    }

    // --- the window ----------------------------------------------------------------

    @SuppressWarnings("deprecation")
    private void edge(Window w) {
        w.setStatusBarColor(Color.TRANSPARENT);
        w.setNavigationBarColor(Color.TRANSPARENT);
        if (Build.VERSION.SDK_INT >= 29) { w.setNavigationBarContrastEnforced(false); w.setStatusBarContrastEnforced(false); }
        if (Build.VERSION.SDK_INT >= 28) {
            WindowManager.LayoutParams p = w.getAttributes();
            p.layoutInDisplayCutoutMode = Build.VERSION.SDK_INT >= 30 ? WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS : WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
            w.setAttributes(p);
        }
        if (Build.VERSION.SDK_INT >= 30) w.setDecorFitsSystemWindows(false);
        else w.getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LAYOUT_STABLE | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
    }

    /** The highest refresh rate the screen has at its present resolution. */
    private void fast(Window w) {
        Display s = getWindowManager().getDefaultDisplay();
        Display.Mode now = s.getMode(), best = now;
        for (Display.Mode m : s.getSupportedModes())
            if (m.getPhysicalWidth() == now.getPhysicalWidth() && m.getPhysicalHeight() == now.getPhysicalHeight() && m.getRefreshRate() > best.getRefreshRate()) best = m;
        if (best.getRefreshRate() <= now.getRefreshRate() + 1) return;
        WindowManager.LayoutParams p = w.getAttributes();
        p.preferredDisplayModeId = best.getModeId();
        w.setAttributes(p);
    }

    @SuppressWarnings("deprecation")
    private void fit(WindowInsets x) {
        int l, t, r, b, keys;
        if (Build.VERSION.SDK_INT >= 30) {
            Insets bars = x.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout()), ime = x.getInsets(WindowInsets.Type.ime());
            l = bars.left; t = bars.top; r = bars.right; b = bars.bottom; keys = ime.bottom;
        } else {
            l = x.getSystemWindowInsetLeft(); t = x.getSystemWindowInsetTop(); r = x.getSystemWindowInsetRight();
            b = x.getStableInsetBottom();
            keys = x.getSystemWindowInsetBottom() > b + 1 ? x.getSystemWindowInsetBottom() : 0;
        }
        // The keyboard makes the page shorter, so what is fixed to its lower edge stays visible.
        if (web != null) {
            FrameLayout.LayoutParams p = (FrameLayout.LayoutParams) web.getLayoutParams();
            if (p.bottomMargin != keys) { p.bottomMargin = keys; web.setLayoutParams(p); }
        }
        float d = getResources().getDisplayMetrics().density;
        String now = String.format(Locale.US, "--it:%.1fpx;--ir:%.1fpx;--ib:%.1fpx;--il:%.1fpx", t / d, r / d, keys > 0 ? 0 : b / d, l / d);
        if (now.equals(insets)) return;
        insets = now;
        send("insets", U.obj("css", now));
    }

    @SuppressWarnings("deprecation")
    private boolean darkIcons;

    private void icons(boolean dark) {
        darkIcons = dark;
        Window w = getWindow();
        if (Build.VERSION.SDK_INT >= 30) {
            int both = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
            w.getInsetsController().setSystemBarsAppearance(dark ? both : 0, both);
        } else {
            int both = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR, v = w.getDecorView().getSystemUiVisibility();
            w.getDecorView().setSystemUiVisibility(dark ? v | both : v & ~both);
        }
    }

    // --- the page ------------------------------------------------------------------

    private boolean modern() {
        PackageInfo p = WebView.getCurrentWebViewPackage();
        if (p == null || p.versionName == null) return false;
        try {
            return Integer.parseInt(p.versionName.split("\\.")[0]) >= OLDEST;
        } catch (NumberFormatException e) {
            return true;    // a maker's own numbering
        }
    }

    private void old() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        int pad = (int) (32 * getResources().getDisplayMetrics().density);
        box.setPadding(pad, pad, pad, pad);
        TextView t = new TextView(this);
        t.setText("手机的“Android System WebView”版本过旧。\n更新到 111 或更高版本后即可使用文件指纹。");
        t.setTextColor(Color.WHITE);
        t.setTextSize(17);
        t.setGravity(Gravity.CENTER);
        t.setLineSpacing(0, 1.4f);
        box.addView(t);
        Button b = new Button(this);
        b.setText("前往更新");
        b.setOnClickListener(v -> {
            PackageInfo p = WebView.getCurrentWebViewPackage();
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse("market://details?id=" + (p == null ? "com.google.android.webview" : p.packageName))));
            } catch (RuntimeException e) {
                startActivity(new Intent(Settings.ACTION_SETTINGS));
            }
        });
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-2, -2);
        p.topMargin = pad;
        box.addView(b, p);
        frame.addView(box, new FrameLayout.LayoutParams(-1, -1));
        painted = true;
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void page(int deep) {
        if (Build.VERSION.SDK_INT < 29 || (getApplicationInfo().flags & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0)
            WebView.setWebContentsDebuggingEnabled((getApplicationInfo().flags & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0);
        web = new WebView(this);
        web.setBackgroundColor(deep);
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        web.setVerticalScrollBarEnabled(false);
        web.setHorizontalScrollBarEnabled(false);
        web.setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_IMPORTANT, false);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setGeolocationEnabled(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setSafeBrowsingEnabled(false);
        s.setSupportZoom(false);
        s.setTextZoom(100);
        s.setMediaPlaybackRequiresUserGesture(false);
        web.addJavascriptInterface(new Bridge(), "fpNative");
        web.setWebViewClient(new Client());
        // Long presses select text in fields only.
        web.setOnLongClickListener(v -> {
            int kind = web.getHitTestResult().getType();
            return kind == WebView.HitTestResult.IMAGE_TYPE || kind == WebView.HitTestResult.SRC_ANCHOR_TYPE;
        });
        web.setHapticFeedbackEnabled(true);
        FrameLayout.LayoutParams p = new FrameLayout.LayoutParams(-1, -1);
        frame.addView(web, p);
        frame.requestApplyInsets();
        web.loadUrl("https://" + HOST + "/");
    }

    private void send(String event, Object data) {
        main.post(() -> { if (web != null) web.evaluateJavascript("window.fpEvent&&fpEvent(" + JSONObject.quote(event) + "," + data + ")", null); });
    }

    private static final String CSP = "default-src 'self'; img-src 'self' blob: data:; font-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; connect-src 'self'; form-action 'none'";

    private final class Client extends WebViewClient {
        private WebResourceResponse answer(int status, String mime, InputStream in, Map<String, String> extra) {
            Map<String, String> h = new HashMap<>(extra);
            h.put("X-Content-Type-Options", "nosniff");
            h.put("Referrer-Policy", "no-referrer");
            h.put("Content-Security-Policy", CSP);
            h.putIfAbsent("Cache-Control", "no-store");
            boolean text = mime.startsWith("text/") || mime.endsWith("json") || mime.endsWith("javascript");
            return new WebResourceResponse(mime, text ? "utf-8" : null, status, status == 200 ? "OK" : "Error", h, in);
        }

        private WebResourceResponse fail(int status, String why) {
            return answer(status, "application/json", new ByteArrayInputStream(U.obj("detail", why).toString().getBytes(StandardCharsets.UTF_8)), Map.of());
        }

        @Override public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) {
            Uri u = r.getUrl();
            if (!"https".equals(u.getScheme()) || !HOST.equals(u.getHost())) return "blob".equals(u.getScheme()) || "data".equals(u.getScheme()) ? null : fail(403, "已阻止");
            List<String> at = u.getPathSegments();
            try {
                if (at.isEmpty()) {
                    String html = new String(read("web/index.html"), StandardCharsets.UTF_8);
                    return answer(200, "text/html", new ByteArrayInputStream(Look.dress(html, MainActivity.this, core.display(), insets).getBytes(StandardCharsets.UTF_8)), Map.of());
                }
                if (at.get(0).equals("api")) return picture(u, at);
                String path = String.join("/", at);
                if (path.contains("..")) return fail(404, "");
                return answer(200, type(path), getAssets().open("web/" + path), Map.of("Cache-Control", "max-age=31536000, immutable"));
            } catch (IOException e) {
                return fail(404, "");
            }
        }

        private WebResourceResponse picture(Uri u, List<String> at) {
            String kind, id;
            if (at.size() == 3 && at.get(1).equals("images")) { kind = "scan"; id = at.get(2); }
            else if (at.size() == 4 && at.get(1).equals("bin") && at.get(3).equals("image")) { kind = "bin"; id = at.get(2); }
            else if (at.size() == 5 && at.get(1).equals("finder") && at.get(4).equals("image")) { kind = "finder"; id = at.get(3); }
            else return fail(404, "不支持此操作");
            String size = u.getQueryParameter("size");
            if (size == null) size = kind.equals("finder") ? "thumb" : "compare";
            if (!size.equals("large")) return answer(200, "image/*", core.preview.later(kind, id, size), Map.of());
            Preview.Shown s = core.preview.load(kind, id, size);
            if (s.data == null) return fail(s.status, s.error);
            return answer(200, s.mime, new ByteArrayInputStream(s.data), Map.of("X-Image-Width", "" + s.width, "X-Image-Height", "" + s.height));
        }

        @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) { return true; }

        @Override public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail d) {
            // The page can be started again. Tasks run outside of it and are not lost.
            frame.removeView(web);
            web.destroy();
            web = null;
            main.post(() -> { if (!isDestroyed()) page(Look.deep(core.display().optString("theme"), Look.dark(MainActivity.this, core.display()))); });
            return true;
        }
    }

    private byte[] read(String asset) throws IOException {
        try (InputStream in = getAssets().open(asset)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] b = new byte[16384];
            for (int n; (n = in.read(b)) > 0; ) out.write(b, 0, n);
            return out.toByteArray();
        }
    }

    private static String type(String path) {
        return switch (Fs.suffix(path)) { case "js" -> "text/javascript"; case "css" -> "text/css"; case "html" -> "text/html"; case "svg" -> "image/svg+xml";
            case "woff2" -> "font/woff2"; case "woff" -> "font/woff"; case "png" -> "image/png"; case "ico" -> "image/x-icon"; default -> "application/octet-stream"; };
    }

    private final class Bridge {
        @JavascriptInterface public void call(int id, String url, String body) {
            CALLS.execute(() -> {
                int status = 200;
                String text;
                try {
                    text = core.handle(body != null, url, body);
                } catch (U.Bad e) {
                    status = 400;
                    text = U.obj("detail", U.msg(e)).toString();
                } catch (IOException e) {
                    status = 409;
                    text = U.obj("detail", U.msg(e)).toString();
                } catch (Throwable e) {
                    android.util.Log.e("fileprint", url, e);
                    status = 500;
                    text = U.obj("detail", e instanceof OutOfMemoryError ? "内存不足，请缩小范围后重试。" : e instanceof Ai.NoModel ? U.msg(e) : "本机服务未能完成操作，请查看记录后重试。").toString();
                }
                String js = "fpDone(" + id + "," + status + "," + JSONObject.quote(text) + ")";
                main.post(() -> { if (web != null) web.evaluateJavascript(js, null); });
            });
        }

        @JavascriptInterface public void painted() { main.post(() -> { painted = true; frame.invalidate(); }); }
        @JavascriptInterface public void icons(boolean dark) { main.post(() -> MainActivity.this.icons(dark)); }
        @JavascriptInterface public void back(boolean own) { main.post(() -> own(own)); }
        @JavascriptInterface public void access() { main.post(MainActivity.this::askAccess); }
        @JavascriptInterface public void notices() { main.post(MainActivity.this::askNotices); }
        @JavascriptInterface public void leave() { main.post(MainActivity.this::finishAndRemoveTask); }
        @JavascriptInterface public void settings(String what) {
            main.post(() -> {
                try {
                    startActivity(new Intent(what.equals("storage") ? Settings.ACTION_INTERNAL_STORAGE_SETTINGS : Settings.ACTION_SETTINGS));
                } catch (RuntimeException e) {
                    startActivity(new Intent(Settings.ACTION_SETTINGS));
                }
            });
        }
        @JavascriptInterface public void copy(String text) { main.post(() -> getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("文件指纹", text))); }
        @JavascriptInterface public void haptic(String kind) {
            main.post(() -> {
                if (web == null) return;
                int k = switch (kind) {
                    case "done" -> Build.VERSION.SDK_INT >= 30 ? HapticFeedbackConstants.CONFIRM : HapticFeedbackConstants.VIRTUAL_KEY;
                    case "error" -> Build.VERSION.SDK_INT >= 30 ? HapticFeedbackConstants.REJECT : HapticFeedbackConstants.LONG_PRESS;
                    case "hold" -> HapticFeedbackConstants.LONG_PRESS;
                    default -> HapticFeedbackConstants.CLOCK_TICK;
                };
                web.performHapticFeedback(k);
            });
        }
        @JavascriptInterface public String insets() { return insets; }
        @JavascriptInterface public String task() { String t = task; task = null; return t == null ? "" : t; }
    }

    // --- leaving, coming back ---------------------------------------------------------

    /** The page says whether a step back stays inside of it. */
    private void own(boolean own) {
        back = own;
        if (Build.VERSION.SDK_INT < 33) return;
        if (own && backCall == null) {
            backCall = () -> send("back", null);
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, backCall);
        } else if (!own && backCall != null) {
            getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(backCall);
            backCall = null;
        }
    }

    @Override @SuppressWarnings("deprecation") public void onBackPressed() {
        if (back && web != null) send("back", null);
        else moveTaskToBack(true);
    }

    private volatile String task;

    private void take(Intent i) {
        if (i == null) return;
        String tab = i.getStringExtra("tab"), id = i.getStringExtra("task");
        // Any app may start this page, so only the pages that exist are accepted.
        if (tab != null && !java.util.Set.of("scan", "results", "finder", "bin", "history", "storage").contains(tab)) return;
        if (tab != null) task = "tab:" + tab;
        else if (id != null) task = "task:" + id;
        else return;
        i.removeExtra("tab");
        i.removeExtra("task");
        send("open", null);
    }

    @Override protected void onNewIntent(Intent i) { super.onNewIntent(i); setIntent(i); take(i); }

    @Override protected void onStart() { super.onStart(); shown = true; take(getIntent()); }
    @Override protected void onStop() { shown = false; super.onStop(); }

    @Override protected void onResume() {
        super.onResume();
        if (web != null) web.onResume();
        send("resume", U.obj("access", Core.access(this)));
    }

    @Override protected void onPause() {
        if (web != null) web.onPause();
        super.onPause();
    }

    @Override protected void onDestroy() {
        if (web != null) { frame.removeView(web); web.destroy(); web = null; }
        super.onDestroy();
    }

    @Override public void onConfigurationChanged(Configuration c) {
        super.onConfigurationChanged(c);
        send("night", Look.night(this));
        // Android forgets the color of its icons when the window is laid out anew.
        main.post(() -> icons(darkIcons));
        main.postDelayed(() -> icons(darkIcons), 400);
    }

    // --- permissions -------------------------------------------------------------------

    private void askAccess() {
        if (Build.VERSION.SDK_INT < 30) {
            requestPermissions(new String[]{Manifest.permission.READ_EXTERNAL_STORAGE, Manifest.permission.WRITE_EXTERNAL_STORAGE}, 1);
            return;
        }
        try {
            startActivity(new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:" + getPackageName())));
        } catch (RuntimeException e) {
            try {
                startActivity(new Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION));
            } catch (RuntimeException x) {
                startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + getPackageName())));
            }
        }
    }

    private void askNotices() {
        if (asked || Build.VERSION.SDK_INT < 33 || checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) return;
        asked = true;
        requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 2);
    }

    @Override public void onRequestPermissionsResult(int code, String[] names, int[] given) {
        super.onRequestPermissionsResult(code, names, given);
        if (code != 1) return;
        boolean yes = Core.access(this);
        if (!yes && !shouldShowRequestPermissionRationale(Manifest.permission.WRITE_EXTERNAL_STORAGE))
            startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + getPackageName())));
        send("resume", U.obj("access", yes));
    }
}
