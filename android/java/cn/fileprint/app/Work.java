package cn.fileprint.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;

import org.json.JSONObject;

/** Keeps a long task going when the app is left, and shows how far it is. */
public final class Work extends Service {
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static final String GOING = "work", DONE = "done", STOP = "stop";
    private static Work on;

    /** Called whenever a task starts or ends. */
    static void changed() { MAIN.removeCallbacks(CHECK); MAIN.post(CHECK); }

    private static final Runnable BEGIN = () -> {
        Core core = Core.running();
        if (on != null || core == null || !core.busy()) return;
        try {
            core.context.startForegroundService(new Intent(core.context, Work.class));
        } catch (RuntimeException e) {
            // Not allowed from the background. The task goes on as long as Android lets it.
            android.util.Log.w("fileprint", "service", e);
        }
    };
    private static final Runnable CHECK = () -> {
        Core core = Core.running();
        boolean busy = core != null && core.busy();
        if (busy && on == null) { MAIN.removeCallbacks(BEGIN); MAIN.postDelayed(BEGIN, 900); }
        else if (!busy && on != null) on.finish();
    };

    static void finished(String tid) {
        Core core = Core.running();
        if (core == null) return;
        MAIN.post(() -> { if (!MainActivity.shown) report(core, tid); });
    }

    private static void report(Core core, String tid) {
        JSONObject t = core.engine.task(tid);
        if (t == null || t.optString("status").equals("cancelled")) return;
        JSONObject s = t.optJSONObject("stats");
        boolean fine = t.optString("status").equals("complete"), ai = t.optJSONObject("config").optString("mode").equals("ai");
        String text = !fine ? "扫描未完成，点按查看原因" : ai ? "找到 " + s.optInt("ai_pairs") + " 对相似图片"
                : s.optInt("groups") == 0 ? "没有发现重复文件" : s.optInt("groups") + " 组重复，可腾出 " + android.text.format.Formatter.formatShortFileSize(core.context, s.optLong("removable"));
        Notification n = new Notification.Builder(core.context, DONE).setSmallIcon(R.drawable.ic_print).setContentTitle(fine ? "扫描完成" : "扫描失败").setContentText(text)
                .setColor(0xff14587c).setAutoCancel(true).setContentIntent(open(core.context, tid)).build();
        channels(core.context).notify(2, n);
    }

    private static PendingIntent open(Context c, String tid) {
        Intent i = new Intent(c, MainActivity.class).setAction(Intent.ACTION_VIEW).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        if (tid != null) i.putExtra("task", tid);
        return PendingIntent.getActivity(c, tid == null ? 0 : 1, i, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    private static NotificationManager channels(Context c) {
        NotificationManager m = c.getSystemService(NotificationManager.class);
        NotificationChannel going = new NotificationChannel(GOING, "正在进行的任务", NotificationManager.IMPORTANCE_LOW);
        going.setShowBadge(false);
        m.createNotificationChannel(going);
        m.createNotificationChannel(new NotificationChannel(DONE, "扫描结果", NotificationManager.IMPORTANCE_DEFAULT));
        return m;
    }

    // --- the service ---------------------------------------------------------------

    private PowerManager.WakeLock awake;
    private String last = "";

    private Notification notification() {
        Object[] now = Core.get(this).doing();
        long done = (long) now[2], total = (long) now[3];
        PendingIntent stop = PendingIntent.getService(this, 2, new Intent(this, Work.class).setAction(STOP), PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder b = new Notification.Builder(this, GOING).setSmallIcon(R.drawable.ic_print).setContentTitle((String) now[0]).setContentText((String) now[1])
                .setColor(0xff14587c).setOngoing(true).setOnlyAlertOnce(true).setShowWhen(false).setCategory(Notification.CATEGORY_PROGRESS)
                .setProgress(1000, total > 0 ? (int) (Math.min(done, total) * 1000 / total) : 0, total <= 0)
                .setContentIntent(open(this, null)).addAction(new Notification.Action.Builder(null, "停止", stop).build());
        if (Build.VERSION.SDK_INT >= 31) b.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE);
        last = now[0] + "" + now[1] + done;
        return b.build();
    }

    private final Runnable tick = new Runnable() {
        @Override public void run() {
            Object[] now = Core.get(Work.this).doing();
            if (!last.equals(now[0] + "" + now[1] + now[2])) getSystemService(NotificationManager.class).notify(1, notification());
            MAIN.postDelayed(this, 1000);
        }
    };

    @Override public int onStartCommand(Intent i, int flags, int id) {
        if (i != null && STOP.equals(i.getAction())) {
            Core.get(this).stopAll();
            if (on == null) stopSelf();
            return START_NOT_STICKY;
        }
        channels(this);
        if (Build.VERSION.SDK_INT >= 29) startForeground(1, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        else startForeground(1, notification());
        if (on == null) {
            on = this;
            awake = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "fileprint:work");
            awake.acquire(6 * 3600_000L);
            MAIN.postDelayed(tick, 1000);
        }
        changed();
        return START_NOT_STICKY;
    }

    private void finish() {
        MAIN.removeCallbacks(tick);
        if (awake != null && awake.isHeld()) awake.release();
        awake = null;
        on = null;
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    public void onTimeout(int id, int type) { finish(); }

    @Override public void onDestroy() {
        if (on == this) finish();
        super.onDestroy();
    }

    @Override public IBinder onBind(Intent i) { return null; }
}
