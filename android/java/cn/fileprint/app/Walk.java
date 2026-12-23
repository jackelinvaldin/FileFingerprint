package cn.fileprint.app;

import java.util.List;
import java.util.concurrent.ConcurrentLinkedDeque;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.locks.LockSupport;

/** Visits a tree of folders on a few threads. */
final class Walk {
    private Walk() {}

    interface Found<N> { void add(N folder); }
    interface Visit<N> { void folder(N folder, Found<N> next); }

    static <N> void run(List<N> roots, U.Stop stop, Visit<N> visit) {
        ConcurrentLinkedDeque<N> waiting = new ConcurrentLinkedDeque<>(roots);
        AtomicInteger open = new AtomicInteger(roots.size());
        Throwable[] failed = new Throwable[1];
        Thread[] team = new Thread[Ordered.workers(4)];
        for (int i = 0; i < team.length; i++) {
            team[i] = new Thread(() -> {
                android.os.Process.setThreadPriority(5);
                try {
                    while (open.get() > 0 && !stop.now() && failed[0] == null) {
                        N folder = waiting.pollLast();
                        if (folder == null) { LockSupport.parkNanos(300_000); continue; }
                        try {
                            visit.folder(folder, x -> { open.incrementAndGet(); waiting.addLast(x); });
                        } finally {
                            open.decrementAndGet();
                        }
                    }
                } catch (Throwable e) {
                    failed[0] = e;
                }
            }, "walk");
            team[i].start();
        }
        for (Thread t : team) join(t);
        if (failed[0] instanceof Error e) throw e;
        if (failed[0] instanceof RuntimeException e) throw e;
    }

    private static void join(Thread t) {
        while (true) {
            try { t.join(); return; } catch (InterruptedException ignored) { }
        }
    }
}
