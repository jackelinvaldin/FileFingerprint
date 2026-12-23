package cn.fileprint.app;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

/** Runs work on a few threads and hands the results back in the original order. */
final class Ordered {
    private Ordered() {}

    interface Job<A, B> { B run(A item) throws Exception; }
    interface Sink<A, B> { void take(A item, B result); }

    /** At least two cores stay free for the interface. */
    static int workers(int most) {
        return Math.max(1, Math.min(most, Runtime.getRuntime().availableProcessors() - 2));
    }

    /** Below the interface in priority, without being moved to the slow cores altogether. */
    static ExecutorService pool(int n, String name) {
        return Executors.newFixedThreadPool(n, r -> {
            Thread t = new Thread(() -> {
                android.os.Process.setThreadPriority(6);
                r.run();
            }, name);
            t.setDaemon(true);
            return t;
        });
    }

    static <A, B> void run(List<A> items, int workers, int batch, U.Stop stop, Job<A, B> job, Sink<A, B> sink) {
        if (items.isEmpty()) return;
        ExecutorService pool = pool(workers, "fingerprint");
        ArrayDeque<Object[]> waiting = new ArrayDeque<>();
        try {
            for (int i = 0; i < items.size() || !waiting.isEmpty(); ) {
                if (stop.now()) throw new U.Stopped();
                if (i < items.size() && waiting.size() < workers * 3) {
                    List<A> part = items.subList(i, Math.min(items.size(), i + batch));
                    i += part.size();
                    waiting.add(new Object[]{part, pool.submit(() -> {
                        List<B> out = new ArrayList<>(part.size());
                        for (A a : part) {
                            if (stop.now()) throw new U.Stopped();
                            out.add(job.run(a));
                        }
                        return out;
                    })});
                    continue;
                }
                Object[] first = waiting.poll();
                @SuppressWarnings("unchecked") List<A> part = (List<A>) first[0];
                @SuppressWarnings("unchecked") List<B> done = ((Future<List<B>>) first[1]).get();
                for (int k = 0; k < done.size(); k++) sink.take(part.get(k), done.get(k));
            }
        } catch (ExecutionException e) {
            if (e.getCause() instanceof RuntimeException r) throw r;
            if (e.getCause() instanceof Error r) throw r;
            throw new IllegalStateException(U.msg(e.getCause()), e.getCause());
        } catch (InterruptedException e) {
            throw new U.Stopped();
        } finally {
            pool.shutdownNow();
        }
    }
}
