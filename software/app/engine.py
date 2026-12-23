import csv
import io
import json
import os
import sqlite3
import sys
import threading
import time
import uuid
from collections import defaultdict
from contextlib import contextmanager, ExitStack
from datetime import datetime
from pathlib import Path
from .filesystem import (safe_path, io_path, inside, signature, check_signature,
                         locked_file, digest, equal, rename_handle, delete_handle, PRIVATE_DIRS, SKIP_DIRS)
from .recycle import bin_near, bin_target
from .scan_io import enumerate_files, scan_file, ordered_results
from .scan_pictures import picture_pairs
from . import ai_assist

def now():
    return datetime.now().isoformat(timespec='seconds')

class Engine:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db = self.data_dir / 'records.sqlite3'
        self.work_lock = threading.Lock()
        self.jobs = {}
        self.events_lock = threading.RLock()
        self.progress = {}
        self.started = {}
        with self.connection() as c:
            previous = {row[1] for row in c.execute('PRAGMA table_info(quarantine)')}
            if previous and 'restored_path' not in previous:
                # Preserve a consistent copy, including committed WAL records, before migration.
                dest = self.data_dir / ('records-before-2.0-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.sqlite3')
                dest.touch(exist_ok=False)
                snapshot = sqlite3.connect(dest)
                try:
                    c.backup(snapshot)
                    if snapshot.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                        raise sqlite3.DatabaseError('升级前的数据库备份未通过完整性检查')
                finally:
                    snapshot.close()
            c.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,created TEXT,status TEXT,config TEXT,stats TEXT);
            CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY,task TEXT,path TEXT,name TEXT,size INTEGER,mtime TEXT,dev TEXT,ino TEXT,sha TEXT,grp TEXT,phash TEXT);
            CREATE INDEX IF NOT EXISTS task_files ON files(task,grp);
            CREATE TABLE IF NOT EXISTS errors(id INTEGER PRIMARY KEY,task TEXT,path TEXT,message TEXT);
            CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY,task TEXT,created TEXT,expires REAL,status TEXT,items TEXT);
            CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY,batch TEXT,task TEXT,file_id TEXT,kind TEXT,source TEXT,target TEXT,sha TEXT,size INTEGER,state TEXT,created TEXT,updated TEXT,error TEXT);
            CREATE INDEX IF NOT EXISTS op_time ON operations(created);
            CREATE TABLE IF NOT EXISTS quarantine(id TEXT PRIMARY KEY,task TEXT,original TEXT,path TEXT,sha TEXT,size INTEGER,state TEXT,created TEXT,updated TEXT);
            CREATE TABLE IF NOT EXISTS bin_tasks(id TEXT PRIMARY KEY,config TEXT);
            CREATE TABLE IF NOT EXISTS bin_files(id TEXT PRIMARY KEY,task TEXT,path TEXT,size INTEGER,mtime TEXT,dev TEXT,ino TEXT,sha TEXT,grp TEXT);
            CREATE INDEX IF NOT EXISTS bin_group ON bin_files(task,grp);
            CREATE TABLE IF NOT EXISTS image_reviews(
                task TEXT, a TEXT, b TEXT, decision TEXT CHECK(decision IN ('similar','different')),
                updated TEXT, PRIMARY KEY(task,a,b)
            );
            CREATE INDEX IF NOT EXISTS file_operations ON operations(file_id,kind,state);
            ''')
            c.executescript(ai_assist.SCHEMA)
            if 'phash' not in {col[1] for col in c.execute('PRAGMA table_info(ai_cache)')}:
                c.execute('ALTER TABLE ai_cache ADD COLUMN phash TEXT')
            if 'crop' not in {col[1] for col in c.execute('PRAGMA table_info(ai_cache)')}:
                c.execute('ALTER TABLE ai_cache ADD COLUMN crop TEXT')
            if 'restored_path' not in {col[1] for col in c.execute('PRAGMA table_info(quarantine)')}:
                c.execute('ALTER TABLE quarantine ADD COLUMN restored_path TEXT')
                c.execute("""UPDATE quarantine SET restored_path=(
                    SELECT target FROM operations WHERE file_id=quarantine.id AND kind='restore'
                    AND state='complete' ORDER BY rowid DESC LIMIT 1) WHERE state='restored'""")
            c.execute("UPDATE tasks SET status='interrupted' WHERE status='running'")
            c.execute("UPDATE plans SET status='expired' WHERE status='ready'")
            c.execute("UPDATE plans SET status='interrupted' WHERE status='executing'")
        self.reconcile()

    @contextmanager
    def connection(self):
        c = sqlite3.connect(self.db, timeout=30)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    def rows(self, sql, params=()):
        with self.connection() as c:
            return [dict(r) for r in c.execute(sql, params)]

    def one(self, sql, params=()):
        rows = self.rows(sql, params)
        if not rows:
            raise ValueError('记录不存在')
        return rows[0]

    def validate_roots(self, roots, excludes):
        out = []
        protected = [self.data_dir]
        if os.name == 'nt':
            protected += [Path(os.environ.get(k, 'C:/Windows')) for k in ('WINDIR', 'ProgramFiles', 'ProgramFiles(x86)', 'ProgramData')]
        if getattr(sys,'frozen',False):
            protected.append(Path(sys.executable).resolve().parent)
        for value in roots:
            if any(x.casefold() in SKIP_DIRS for x in Path(value).parts):
                raise ValueError('请勿扫描回收站目录')
            p = safe_path(value, directory=True)
            if p == Path(p.anchor) or any(inside(p, x) for x in protected):
                raise ValueError('请选择资料文件夹，不要选择磁盘根目录、系统或应用数据目录')
            if any(x.casefold() in SKIP_DIRS for x in p.parts):
                raise ValueError('请勿扫描回收站目录')
            if any(inside(p, x) for x in out):
                continue
            out = [x for x in out if not inside(x, p)]
            out.append(p)
        if not out:
            raise ValueError('请至少选择一个文件夹')
        ex = list(dict.fromkeys(safe_path(x) for x in excludes if x.strip()))
        for x in ex:
            if not io_path(x).exists():
                raise ValueError(f'排除路径不存在，请核对路径：{x}')
            if any(inside(p, x) for p in out):
                raise ValueError(f'排除范围包含扫描目录，请调整：{x}')
        ex += protected
        return out, ex

    def start_scan(self, config, background=True):
        roots, excludes = self.validate_roots(config.get('roots', []), config.get('excludes', []))
        config = {**config, 'roots': list(map(str, roots)), 'excludes': list(map(str, excludes))}
        mode = config.setdefault('mode','standard')
        if mode not in ('standard','ai'):
            raise ValueError('请选择常规扫描或 AI 图片扫描')
        if mode=='ai':
            # The image-only scan is independent of the last regular scan's
            # filters. Always keep explicit exclusions and private directories.
            from .preview import _SUFFIXES
            config.update(images=True,extensions=','.join(sorted(x[1:] for x in _SUFFIXES)),
                          min_size=0,strategy='prefilter',distance=6)
        if int(config.get('min_size', 0)) < 0 or int(config.get('distance', 6)) not in range(0, 33):
            raise ValueError('文件大小或图片距离参数无效')
        if config.get('strategy', 'prefilter') not in ('prefilter', 'full'):
            raise ValueError('无效的检测策略')
        if not self.work_lock.acquire(blocking=False):
            raise ValueError('已有任务正在执行，请等待结束或取消扫描')
        tid = uuid.uuid4().hex
        self.started[tid] = time.perf_counter()
        self.jobs[tid] = threading.Event()
        self.progress[tid] = dict(stage='enumerate', found=0, hashed=0, read_bytes=0, errors=0,
                                  groups=0, redundant=0, removable=0, elapsed=0, peak_memory=0, current='',
                                  processed=0, total=0)
        if mode=='ai':
            self.progress[tid].update(ai_valid=0,ai_cached=0,ai_skipped=0,ai_pairs=0,ai_error='')
        try:
            with self.connection() as c:
                c.execute('INSERT INTO tasks VALUES(?,?,?,?,?)', (tid, now(), 'running', json.dumps(config), '{}'))
        except BaseException:
            self.jobs.pop(tid,None)
            self.started.pop(tid,None)
            self.progress.pop(tid,None)
            self.work_lock.release()
            raise
        if background:
            threading.Thread(target=self._scan, args=(tid, config), daemon=True).start()
        else:
            self._scan(tid, config)
        return tid

    def _scan(self, tid, config):
        import psutil
        s = self.progress[tid]
        stop = self.jobs[tid].is_set
        allfiles, errors = [], []
        process = psutil.Process()
        next_sample = 0
        is_ai = config.get('mode')=='ai'
        analysis = None

        def report(path, error):
            errors.append((tid, str(path), str(error)))
            s['errors'] += 1

        def update(stage, path='', force=False):
            nonlocal next_sample
            if stop():
                raise InterruptedError('扫描已取消')
            tick = time.perf_counter()
            if force or tick >= next_sample or stage != s['stage']:
                s.update(stage=stage, current=str(path))
                s['peak_memory'] = max(s['peak_memory'], process.memory_info().rss)
                next_sample = tick + .12

        def visit(path):
            update('enumerate', path)

        def ai_progress(**changes):
            stage='ai_'+changes['stage'] if 'stage' in changes else s['stage']
            s.update({key:changes[key] for key in ('processed','total') if key in changes})
            path=''
            if 'skipped' in changes:
                s['ai_skipped']=changes['skipped']
                s['ai_cached']=changes['cached']
                s['ai_valid']=s['hashed']=s['processed']-changes['skipped']
                row=allfiles[s['processed']-1]
                path=row['path']
                if row['sha']:
                    s['read_bytes']+=row['size']
            update(stage,path)

        def track_group(records):
            # A single bucket may contain the entire scan. Publish completed
            # blocks even while its worker is busy, including any short tail.
            pending = 0
            for f in records:
                if stop():
                    raise InterruptedError('扫描已取消')
                yield f
                pending += 1
                if pending == 64:
                    with self.events_lock:
                        s['processed'] += pending
                        s['current'] = f['path']
                    pending = 0
            if pending:
                with self.events_lock:
                    s['processed'] += pending

        def hash_one(f):
            read_bytes = 0
            def read(n):
                nonlocal read_bytes
                read_bytes += n
            try:
                with scan_file(f['path']) as stream:
                    check_signature(os.fstat(stream.fileno()), f)
                    sha = digest(stream, read, stop)
                    check_signature(os.fstat(stream.fileno()), f)
                return f, sha, read_bytes, None
            except InterruptedError:
                raise
            except (OSError, ValueError) as e:
                return f, None, read_bytes, str(e)

        def verify(candidates):
            """Partition by byte equality, even for colliding digest values."""
            partitions, failures = [], []
            read_bytes = 0
            def read(n):
                nonlocal read_bytes
                read_bytes += n

            # Reuse just one verified read-only handle per bucket. A bucket
            # with many identical files no longer reopens its first file N times.
            with ExitStack() as cached:
                reference = first = None
                for f in track_group(candidates):
                    if not partitions:
                        partitions.append([f])
                        continue
                    try:
                        with scan_file(f['path']) as stream:
                            check_signature(os.fstat(stream.fileno()), f)
                            matched = False
                            for group in partitions:
                                while group:
                                    ref = group[0]
                                    try:
                                        if reference is not ref:
                                            cached.close()
                                            reference = None
                                            first = cached.enter_context(scan_file(ref['path']))
                                            reference = ref
                                        check_signature(os.fstat(first.fileno()), ref)
                                    except InterruptedError:
                                        raise
                                    except (OSError, ValueError) as e:
                                        # A stale first path must not hide later matches.
                                        failures.append((ref['path'], str(e)))
                                        group.pop(0)
                                        continue
                                    same = equal(first, stream, read, stop)
                                    check_signature(os.fstat(stream.fileno()), f)
                                    try:
                                        check_signature(os.fstat(first.fileno()), ref)
                                    except InterruptedError:
                                        raise
                                    except (OSError, ValueError) as e:
                                        failures.append((ref['path'], str(e)))
                                        group.pop(0)
                                        continue
                                    if same:
                                        group.append(f)
                                        matched = True
                                    break
                                if matched:
                                    break
                            if not matched:
                                partitions.append([f])
                    except InterruptedError:
                        raise
                    except (OSError, ValueError) as e:
                        failures.append((f['path'], str(e)))
            return candidates, partitions, failures, read_bytes

        def hash_pictures(group):
            # Only reuse the decoded pHash after byte-for-byte equality, never
            # based on the name, timestamp, size or SHA-256 alone.
            failures = []
            value = None
            for f in track_group(group):
                try:
                    with scan_file(f['path']) as stream:
                        check_signature(os.fstat(stream.fileno()), f)
                        if value is None:
                            with Image.open(stream) as im:
                                if im.width * im.height > 36_000_000 or max(im.size) > 65_535:
                                    raise ValueError('图片过大，已跳过相似度计算；精确检测不受影响')
                                decoded = str(imagehash.phash(ImageOps.exif_transpose(im)))
                            check_signature(os.fstat(stream.fileno()), f)
                            value = decoded
                    f['phash'] = value
                except InterruptedError:
                    raise
                except Exception as e:
                    failures.append((f['path'], str(e)))
            return group, failures

        status = 'failed'
        try:
            counts = defaultdict(int)
            for path, name, st in enumerate_files(config, visit, report, stop):
                rec = dict(id=uuid.uuid4().hex, task=tid, path=path, name=name,
                           **signature(st), sha=None, grp=None, phash=None)
                allfiles.append(rec)
                if not is_ai:
                    counts[st.st_size] += 1
                s['found'] = s['processed'] = len(allfiles)

            if is_ai:
                # No exact-match groups, copy selections or cleanup actions.
                # The engine owns this job, cancellation and timer throughout.
                analysis=ai_assist.analyze(self,tid,allfiles,stop,ai_progress,report)
                s.update(processed=0,total=len(allfiles))
                update('save',force=True)
                status='complete'
                return

            hashes = defaultdict(list)
            targets = allfiles if config.get('strategy') == 'full' else [
                f for f in allfiles if counts[f['size']] > 1]
            del counts
            s.update(processed=0, total=len(targets))
            update('hash', targets[0]['path'] if targets else '')
            for f, sha, n, failure in ordered_results(targets, hash_one, stop):
                update('hash', f['path'])
                s['processed'] += 1
                s['read_bytes'] += n
                if failure is not None:
                    report(f['path'], failure)
                    continue
                f['sha'] = sha
                hashes[(f['size'], sha)].append(f)
                s['hashed'] += 1
            del targets
            buckets = [g for g in hashes.values() if len(g) > 1]
            del hashes
            s.update(processed=0, total=sum(map(len, buckets)))
            update('verify', buckets[0][0]['path'] if buckets else '')
            for candidates, partitions, failures, n in ordered_results(buckets, verify, stop, batch=8):
                update('verify', candidates[-1]['path'])
                s['read_bytes'] += n
                for path, failure in failures:
                    report(path, failure)
                for group in partitions:
                    if len(group) < 2:
                        continue
                    gid = uuid.uuid4().hex
                    for f in group:
                        f['grp'] = gid
                    s['groups'] += 1
                    s['redundant'] += len(group)-1
                    s['removable'] += (len(group)-1) * group[0]['size']
            del buckets
            if config.get('images'):
                image_ext = ('.jpg', '.jpeg', '.png', '.bmp', '.webp', '.tif', '.tiff', '.gif')
                pictures = defaultdict(list)
                for f in allfiles:
                    if f['name'].lower().endswith(image_ext) and Path(f['name']).suffix:
                        pictures[f['grp'] or f['id']].append(f)
                if pictures:
                    s.update(processed=0, total=sum(map(len, pictures.values())))
                    update('images', next(iter(pictures.values()))[0]['path'])
                    import imagehash
                    from PIL import Image, ImageOps
                    for group, failures in ordered_results(list(pictures.values()), hash_pictures,
                                                           stop, batch=2, workers=2):
                        update('images', group[0]['path'])
                        for path, failure in failures:
                            report(path, failure)
            s.update(processed=0, total=len(allfiles))
            update('save', force=True)
            status = 'complete'
        except InterruptedError:
            status = 'cancelled'
        except Exception as e:
            if is_ai:
                if isinstance(e,RuntimeError) and str(e).startswith('无法加载本机 AI 模型'):
                    s['ai_error']=str(e)
                elif isinstance(e,(OSError,sqlite3.Error)):
                    s['ai_error']='无法读写本机分析数据，请检查剩余空间和文件权限。'
                else:
                    s['ai_error']='AI 图片扫描未完成，请查看异常记录后重试。'
            report('任务', e)
        finally:
            def discard_matches():
                s.update(groups=0, redundant=0, removable=0)
                for f in allfiles:
                    f['grp'] = None

            try:
                if status != 'complete':
                    discard_matches()
                with self.connection() as c:
                    for i in range(0, len(allfiles), 1024):
                        rows = allfiles[i:i+1024]
                        c.executemany('INSERT INTO files VALUES(:id,:task,:path,:name,:size,:mtime,:dev,:ino,:sha,:grp,:phash)', rows)
                        if status == 'complete':
                            s['processed'] += len(rows)
                    c.executemany('INSERT INTO errors(task,path,message) VALUES(?,?,?)', errors)
                # The file transaction (including its commit) belongs to scan
                # time. Publish the final status only after it has succeeded.
                with self.connection() as c:
                    if status == 'complete' and stop():
                        status = 'cancelled'
                        discard_matches()
                        c.execute('UPDATE files SET grp=NULL WHERE task=? AND grp IS NOT NULL', (tid,))
                    if is_ai and status=='complete':
                        ai_assist.publish(c,tid,*analysis)
                        if stop():
                            # Never retain a partial list from a cancelled run.
                            c.rollback()
                            status='cancelled'
                        else:
                            s['ai_pairs']=len(analysis[1])
                    with self.events_lock:
                        s.update(stage=status, current='', elapsed=round(time.perf_counter()-self.started.pop(tid),3))
                    c.execute('UPDATE tasks SET status=?,stats=? WHERE id=?',(status,json.dumps(s),tid))
            except Exception as e:
                s.update(stage='failed',storage_error=str(e),groups=0,redundant=0,removable=0)
                if is_ai:
                    s.update(ai_error='无法保存 AI 结果，请检查剩余空间和访问权限。',ai_pairs=0)
                with self.events_lock:
                    if tid in self.started:
                        s['elapsed'] = round(time.perf_counter()-self.started.pop(tid),3)
                try:
                    with self.connection() as c:
                        c.execute('UPDATE tasks SET status=?,stats=? WHERE id=?',('failed',json.dumps(s),tid))
                except sqlite3.Error:
                    pass
            finally:
                self.jobs.pop(tid,None)
                self.work_lock.release()

    def _stats(self, row):
        with self.events_lock:
            tid = row['id']
            if tid not in self.progress:
                return json.loads(row['stats'])
            result = self.progress[tid].copy()
            if tid in self.started:
                result['elapsed'] = round(time.perf_counter()-self.started[tid],3)
            return result


    def tasks(self):
        result=self.rows("""SELECT *,EXISTS(SELECT 1 FROM ai_runs WHERE task=tasks.id) AS has_ai
            FROM tasks ORDER BY created DESC,rowid DESC""")
        for r in result:
            r['config']=json.loads(r['config']);r['stats']=self._stats(r)
            r['has_ai']=bool(r['has_ai'])
        return result

    def task(self, tid):
        found=self.rows("""SELECT *,EXISTS(SELECT 1 FROM ai_runs WHERE task=tasks.id) AS has_ai
            FROM tasks WHERE id=?""",(tid,))
        if not found:return None
        t=found[0]
        t['config']=json.loads(t['config'])
        t['stats']=self._stats(t)
        t['has_ai']=bool(t['has_ai'])
        return t

    def clear_history(self):
        """Remove app records only. Never call the Shell or change scanned files here."""
        if not self.work_lock.acquire(False):
            raise ValueError('请等待当前操作完成，或先取消扫描')
        try:
            with self.connection() as db:
                db.execute('PRAGMA secure_delete=ON')
                db.execute('BEGIN IMMEDIATE')
                if db.execute("""SELECT 1 FROM operations WHERE kind!='recycle'
                                  AND state IN ('prepared','review') LIMIT 1""").fetchone():
                    raise ValueError('有未完成的文件操作，请先核对文件位置并重新启动')
                # Keep only the recovery and surviving-copy identities needed
                # for the bin. No task or scan results remain available by ID.
                db.execute("""INSERT OR IGNORE INTO bin_tasks
                    SELECT t.id, json_object('roots',json_extract(t.config,'$.roots'),
                        'excludes',json_extract(t.config,'$.excludes'))
                    FROM tasks t WHERE t.id IN (SELECT task FROM quarantine WHERE state='isolated')""")
                db.execute("""INSERT OR IGNORE INTO bin_files
                    SELECT f.id,f.task,f.path,f.size,f.mtime,f.dev,f.ino,f.sha,f.grp
                    FROM files f JOIN (
                        SELECT DISTINCT b.task,b.grp FROM files b JOIN quarantine q ON b.id=q.id
                        WHERE q.state='isolated'
                    ) wanted ON wanted.task=f.task AND wanted.grp=f.grp""")
                db.execute("""UPDATE bin_files SET path=q.restored_path FROM quarantine q
                    WHERE bin_files.id=q.id AND q.state='restored' AND q.restored_path IS NOT NULL""")
                db.execute("DELETE FROM bin_files WHERE id IN (SELECT id FROM quarantine WHERE state='purged')")
                db.execute("DELETE FROM quarantine WHERE state!='isolated'")
                for table in (*ai_assist.TABLES,'image_reviews','plans','operations','files','errors','tasks'):
                    db.execute('DELETE FROM '+table)
            self.progress.clear()
            with self.connection() as db:
                db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            return {'ok': True}
        finally:
            self.work_lock.release()

    def quarantine(self):
        # Do not hide a disconnected drive or missing file. Its recovery record
        # remains important even when the filesystem is currently unavailable.
        # 'single' marks files moved from the storage page, which have no verified twin.
        return self.rows("""SELECT q.*,EXISTS(SELECT 1 FROM bin_files b WHERE b.id=q.id AND b.grp='') AS single
                            FROM quarantine q WHERE state='isolated'
                            ORDER BY created DESC,rowid DESC""")

    def groups(self, tid):
        groups=defaultdict(list)
        for f in self.rows("""SELECT files.*, quarantine.restored_path,
                CASE WHEN EXISTS(SELECT 1 FROM operations o WHERE o.file_id=files.id
                    AND o.kind='recycle' AND o.state='complete') THEN 'recycled'
                    WHEN EXISTS(SELECT 1 FROM operations o WHERE o.file_id=files.id
                    AND o.state IN ('prepared','review')) THEN 'review'
                    ELSE COALESCE(quarantine.state,'original') END AS availability
                FROM files LEFT JOIN quarantine ON files.id=quarantine.id
                WHERE files.task=? AND files.grp IS NOT NULL ORDER BY files.size DESC,files.path""",(tid,)):
            if f['availability']=='restored' and f['restored_path'] and Path(f['restored_path'])!=Path(f['path']):
                f['availability']='renamed'
            groups[f['grp']].append(f)
        return [dict(id=k,files=v,size=v[0]['size'],sha=v[0]['sha']) for k,v in groups.items()]

    def plan(self, tid, selections):
        if not self.work_lock.acquire(False):raise ValueError('已有任务正在执行')
        try:
            return self._plan(tid,selections)
        finally:self.work_lock.release()

    def _plan(self, tid, selections):
        if not isinstance(tid,str) or not isinstance(selections,list):
            raise ValueError('请指定扫描任务和要处理的副本')
        task=self.task(tid)
        if not task or task['status']!='complete':raise ValueError('只有已完成的扫描才能生成清理计划')
        if task['config'].get('mode')=='ai':
            raise ValueError('AI 图片扫描仅供核对，不能生成清理计划')
        items=[];seen=set()
        for sel in selections:
            if not isinstance(sel,dict) or not isinstance(sel.get('keeper'),str) or not isinstance(sel.get('targets'),list):
                raise ValueError('每组至少留一份未勾选的文件')
            keeper=self.one('SELECT * FROM files WHERE id=? AND task=?',(sel['keeper'],tid))
            targets=sel.get('targets',[])
            if not targets:continue
            self.check_available(keeper)
            self.validate_file(keeper,task)
            if not keeper['grp']:raise ValueError('保留文件不属于精确重复组')
            if sel['keeper'] in targets:raise ValueError('每组必须保留至少一个有效副本')
            for fid in targets:
                if not isinstance(fid,str):raise ValueError('文件编号无效')
                f=self.one('SELECT * FROM files WHERE id=? AND task=?',(fid,tid))
                if fid in seen or f['grp']!=keeper['grp']:raise ValueError('重复选择或文件不在同一重复组')
                self.check_available(f)
                self.validate_file(f,task)
                seen.add(fid);items.append(dict(file=f,keeper=keeper))
        if not items:raise ValueError('请勾选要移到回收站的副本')
        if any(x['keeper']['id'] in seen for x in items):raise ValueError('每组至少留一份未勾选的文件')
        pid=uuid.uuid4().hex
        with self.connection() as c:
            c.execute('INSERT INTO plans VALUES(?,?,?,?,?,?)',(pid,tid,now(),time.time()+600,'ready',json.dumps(items)))
        return dict(id=pid,count=len(items),bytes=sum(x['file']['size'] for x in items),items=items)

    def check_available(self,f):
        if self.rows("""SELECT 1 FROM operations WHERE file_id=? AND
                (state IN ('prepared','review') OR (kind='recycle' AND state='complete'))
                UNION ALL SELECT 1 FROM quarantine WHERE id=? AND
                (state!='restored' OR (restored_path IS NOT NULL AND restored_path!=original))""",
                (f['id'],f['id'])):
            raise ValueError('文件已移动或需人工核对，请重新扫描')

    def validate_file(self,f,task):
        p=safe_path(f['path'])
        if not any(inside(p,Path(x)) for x in task['config']['roots']):raise ValueError('路径超出扫描范围')
        if any(inside(p,Path(x)) for x in task['config']['excludes']):raise ValueError('路径位于排除范围')
        if any(x.casefold() in SKIP_DIRS for x in p.parts):raise ValueError('不能直接处理回收站目录')
        check_signature(io_path(p).stat(),f)
        return p

    def log_op(self,batch,task,fid,kind,source,target,sha,size,state='prepared',error=''):
        oid=uuid.uuid4().hex
        with self.connection() as c:
            c.execute('INSERT INTO operations VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                      (oid,batch,task,fid,kind,str(source),str(target or ''),sha,size,state,now(),now(),str(error)))
        return oid

    def finish_op(self,oid,state,error=''):
        with self.connection() as c:c.execute('UPDATE operations SET state=?,updated=?,error=? WHERE id=?',(state,now(),str(error),oid))

    @contextmanager
    def verified_pair(self,item,task):
        f,k=item['file'],item['keeper']
        if (task['status']!='complete' or not f['grp'] or f['grp']!=k['grp'] or
                f['sha']!=k['sha'] or f['id']==k['id'] or (f['dev'],f['ino'])==(k['dev'],k['ino'])):
            raise ValueError('文件状态无效，请重新扫描')
        source=self.validate_file(f,task)
        self.validate_file(k,task)
        self.check_available(f)
        self.check_available(k)
        # Both handles stay locked while we move the duplicate by handle.
        with locked_file(k['path']) as keep:
            with locked_file(source,True) as candidate:
                check_signature(os.fstat(keep.fileno()),k)
                check_signature(os.fstat(candidate.fileno()),f)
                if digest(keep)!=k['sha'] or digest(candidate)!=f['sha'] or not equal(keep,candidate):
                    raise ValueError('内容复核失败，请重新扫描')
                check_signature(os.fstat(candidate.fileno()),f)
                check_signature(os.fstat(keep.fileno()),k)
                yield source,candidate

    def run_plan(self,pid):
        plan=self.one('SELECT * FROM plans WHERE id=?',(pid,))
        items=json.loads(plan['items'])
        def failed(f,why):
            self.log_op(pid,plan['task'],f['id'],'bin',f['path'],'',f['sha'],f['size'],'failed',why)
        if not self.work_lock.acquire(False):
            failed(items[0]['file'],'操作被拒绝，已有任务正在执行')
            raise ValueError('已有任务正在执行')
        try:
            # A conditional claim prevents a replay even if two requests both
            # read a ready plan shortly before the first execution finishes.
            with self.connection() as c:
                claimed=c.execute("""UPDATE plans SET status='executing'
                    WHERE id=? AND status='ready' AND expires>=?""",(pid,time.time())).rowcount
                if not claimed:
                    c.execute("UPDATE plans SET status='expired' WHERE id=? AND status='ready'",(pid,))
            if not claimed:
                failed(items[0]['file'],'拒绝重复提交或过期的计划')
                raise ValueError('计划已经执行或过期，请重新预览')
            task=self.task(plan['task'])
            results=[]
            # No file is moved if any item is already stale at confirmation.
            # Never keep unbounded numbers of open handles across the batch.
            for item in items:
                try:
                    with self.verified_pair(item,task):
                        pass
                except Exception as e:
                    why='复核未通过，整批未移动。'+str(e)
                    failed(item['file'],why)
                    with self.connection() as c:
                        c.execute("UPDATE plans SET status='failed' WHERE id=?",(pid,))
                    return [dict(path=x['file']['path'],ok=False,error=why if x is item else
                                 '计划中有文件未通过复核，未移动该副本') for x in items]
            for item in items:
                f=item['file']
                oid=None
                try:
                    with self.verified_pair(item,task) as (source,candidate):
                        target=bin_target(source,task)
                        oid=self.log_op(pid,task['id'],f['id'],'bin',source,target,f['sha'],f['size'])
                        rename_handle(candidate,source,target)
                    with self.connection() as c:
                        c.execute('INSERT OR REPLACE INTO quarantine VALUES(?,?,?,?,?,?,?,?,?,NULL)',
                                  (f['id'],task['id'],str(source),str(target),f['sha'],f['size'],'isolated',now(),now()))
                        c.execute("UPDATE operations SET state='complete',updated=? WHERE id=?",(now(),oid))
                    results.append(dict(path=str(source),ok=True))
                except Exception as e:
                    if oid:
                        try:
                            check_signature(io_path(source).stat(),f)
                            op_state='failed'
                        except (OSError,ValueError):
                            op_state='review'
                        self.finish_op(oid,op_state,e)
                    else:failed(f,e)
                    results.append(dict(path=f['path'],ok=False,error=str(e)))
                    results.extend(dict(path=x['file']['path'],ok=False,error='此前操作异常，已停止后续移动')
                                   for x in items[len(results):])
                    break
            status='done' if all(x['ok'] for x in results) else 'failed'
            with self.connection() as c:c.execute('UPDATE plans SET status=? WHERE id=?',(status,pid))
            return results
        finally:self.work_lock.release()

    def isolate_file(self,batch,path,mtime,roots=(),on_read=None,cancelled=None):
        """Move one chosen file to the bin. The caller holds work_lock.

        Unlike a cleanup plan there is no second copy, so the record says so (an empty
        group) and a purge asks for the user's word instead of a verified twin."""
        source=safe_path(path)
        if any(x.casefold() in SKIP_DIRS for x in source.parts):raise ValueError('不能直接处理回收站目录')
        with locked_file(source,True) as f:
            found=signature(os.fstat(f.fileno()))
            check_signature(os.fstat(f.fileno()),found)
            if found['mtime']!=str(mtime):raise ValueError('文件已变化，请重新分析')
            sha=digest(f,on_read,cancelled)
            check_signature(os.fstat(f.fileno()),found)
            root,target=bin_near(source,roots)
            tid,fid=uuid.uuid4().hex,uuid.uuid4().hex
            config=json.dumps(dict(source='storage',roots=[str(root)],excludes=[]))
            with self.connection() as c:
                c.execute('INSERT INTO bin_tasks VALUES(?,?)',(tid,config))
                c.execute('INSERT INTO bin_files VALUES(?,?,?,?,?,?,?,?,?)',
                          (fid,tid,str(source),found['size'],found['mtime'],found['dev'],found['ino'],sha,''))
            oid=self.log_op(batch,tid,fid,'bin',source,target,sha,found['size'])
            try:
                rename_handle(f,source,target)
            except Exception as e:
                try:
                    check_signature(io_path(source).stat(),found)
                    self.finish_op(oid,'failed',e)
                    with self.connection() as c:
                        c.execute('DELETE FROM bin_files WHERE id=?',(fid,))
                        c.execute('DELETE FROM bin_tasks WHERE id=?',(tid,))
                except (OSError,ValueError):
                    self.finish_op(oid,'review',e)
                raise
        with self.connection() as c:
            c.execute('INSERT INTO quarantine VALUES(?,?,?,?,?,?,?,?,?,NULL)',
                      (fid,tid,str(source),str(target),sha,found['size'],'isolated',now(),now()))
            c.execute("UPDATE operations SET state='complete',updated=? WHERE id=?",(now(),oid))
        return fid

    def bin_task(self,tid):
        task=self.task(tid)
        if task:return task
        row=self.one('SELECT * FROM bin_tasks WHERE id=?',(tid,))
        return dict(id=tid,config=json.loads(row['config']))

    def bin_record(self,qid,tid):
        rows=self.rows('SELECT * FROM files WHERE id=? AND task=?',(qid,tid))
        if rows:return rows[0]
        return self.one('SELECT * FROM bin_files WHERE id=? AND task=?',(qid,tid))

    def bin_source(self,q):
        if q['state']!='isolated':
            raise ValueError('文件已不在回收站中')
        recorded=self.bin_record(q['id'],q['task'])
        task=self.bin_task(q['task'])
        path=Path(q['path'])
        if (path.parent.name.casefold() not in PRIVATE_DIRS
                or str(path.parent.parent) not in task['config']['roots']
                or not inside(recorded['path'],path.parent.parent)
                or any(x.casefold() in SKIP_DIRS for x in Path(q['original']).parts)
                or q['original']!=recorded['path'] or q['sha']!=recorded['sha']
                or q['size']!=recorded['size'] or path!=safe_path(path)):
            raise ValueError('回收站路径与扫描记录不符，需人工核查')
        return path,recorded

    @staticmethod
    def forget_bin_group(c,recorded):
        # Once a cleared scan's last bin entry is handled, drop its auxiliary
        # recovery data. Remaining operations still get their original path
        # from quarantine until those operations are cleared as well.
        tid,grp=recorded['task'],recorded['grp']
        if not c.execute("""SELECT 1 FROM bin_files f JOIN quarantine q ON f.id=q.id
                WHERE f.task=? AND f.grp=? AND q.state='isolated' LIMIT 1""",(tid,grp)).fetchone():
            c.execute("DELETE FROM bin_files WHERE task=? AND grp=?",(tid,grp))
            c.execute("""DELETE FROM bin_tasks WHERE id=? AND NOT EXISTS
                         (SELECT 1 FROM bin_files WHERE task=?)""",(tid,tid))

    @contextmanager
    def retained_copy(self,recorded,task,isolated):
        """A purge also needs proof that there is still another usable copy."""
        table='files' if 'status' in task else 'bin_files'
        files=self.rows(f"""SELECT f.*,q.restored_path FROM {table} f LEFT JOIN quarantine q ON f.id=q.id
                           WHERE f.task=? AND f.grp=? AND f.id!=? AND f.sha=?
                           AND (q.state IS NULL OR q.state='restored')
                           AND NOT EXISTS (SELECT 1 FROM operations o WHERE o.file_id=f.id AND
                           (o.state IN ('prepared','review') OR (o.kind='recycle' AND o.state='complete')))
                           ORDER BY f.path""",
                        (task['id'],recorded['grp'],recorded['id'],recorded['sha']))
        for record in files:
            with ExitStack() as handles:
                try:
                    if (record['dev'],record['ino'])==(recorded['dev'],recorded['ino']):
                        continue
                    if record['restored_path']:
                        record['path']=record['restored_path']
                    path=self.validate_file(record,task)
                    keep=handles.enter_context(locked_file(path))
                    check_signature(os.fstat(keep.fileno()),record)
                    if not equal(keep,isolated):continue
                    check_signature(os.fstat(keep.fileno()),record)
                except (OSError,ValueError):
                    continue
                # Any error in the actual purge must propagate to the caller.
                yield
                return
        raise ValueError('无法确认同组还有可用副本，已停止删除。可先还原此文件。')

    def restore_or_purge(self,qid,kind,rename=None,*,expected_path=None,confirm=None):
        if kind not in ('restore','purge'):raise ValueError('操作类型无效')
        if kind=='purge' and confirm!='彻底删除':raise ValueError('请再次确认彻底删除')
        acquired=self.work_lock.acquire(False)
        oid=None
        q=None
        target=None
        try:
            q=self.one('SELECT * FROM quarantine WHERE id=?',(qid,))
            if not acquired:raise ValueError('已有任务正在执行')
            if q['state']!='isolated':raise ValueError('此文件已处理，请刷新回收站')
            if expected_path is not None and expected_path!=q['path']:
                raise ValueError('回收站记录已改变，请刷新后重新确认')
            if self.rows("SELECT 1 FROM operations WHERE file_id=? AND state IN ('prepared','review')",(qid,)):
                raise ValueError('该文件存在未完成的操作，请先按操作记录核对后重新启动')
            source,recorded=self.bin_source(q)
            task=self.bin_task(q['task'])
            if kind=='restore':
                target=Path(q['original'])
                if rename is not None and rename!='':
                    if (not isinstance(rename,str) or rename.endswith((' ','.')) or Path(rename).name!=rename
                            or rename.casefold() in SKIP_DIRS
                            or any(ord(x)<32 or x in '<>:"/\\|?*' for x in rename)):
                        raise ValueError('请输入合法的新文件名，不能包含路径')
                    target=target.with_name(rename)
                safe_path(target)
                if not io_path(target.parent).is_dir():raise ValueError('原文件夹不存在，请先重建原文件夹再还原')
                if io_path(target).exists():raise FileExistsError('原位置已有同名文件，请填写新文件名；不会覆盖')
                if io_path(target.parent).stat().st_dev!=io_path(source).stat().st_dev:raise ValueError('目标不在同一磁盘卷')
            with ExitStack() as other:
                with locked_file(source,True) as f:
                    check_signature(os.fstat(f.fileno()),recorded)
                    if digest(f)!=q['sha']:raise ValueError('回收站文件内容已变化，已停止操作')
                    if kind=='purge' and not (recorded['grp']=='' and task['config'].get('source')=='storage'):
                        other.enter_context(self.retained_copy(recorded,task,f))
                    check_signature(os.fstat(f.fileno()),recorded)
                    oid=self.log_op(uuid.uuid4().hex,q['task'],qid,kind,source,target,q['sha'],q['size'])
                    if kind=='restore':rename_handle(f,source,target)
                    else:delete_handle(f,source)
                if kind=='purge' and io_path(source).exists():
                    raise ValueError('暂时无法确认文件已清除，请重启核对')
            with self.connection() as c:
                c.execute('UPDATE quarantine SET state=?,updated=?,restored_path=? WHERE id=?',
                          ('restored' if target else 'purged',now(),str(target) if target else None,qid))
                c.execute("UPDATE operations SET state='complete',updated=? WHERE id=?",(now(),oid))
                self.forget_bin_group(c,recorded)
            return dict(ok=True,path=str(target)) if target else dict(ok=True)
        except Exception as e:
            if oid:self.finish_op(oid,'review',e)
            elif q:
                self.log_op(uuid.uuid4().hex,q['task'],qid,kind,q['path'],target,
                            q['sha'],q['size'],'failed',e)
            raise
        finally:
            if acquired:self.work_lock.release()

    def reconcile(self):
        for op in self.rows("SELECT * FROM operations WHERE state IN ('prepared','review')"):
            src=Path(op['source']);dst=Path(op['target']) if op['target'] else None
            try:
                if any(x.casefold()=='$recycle.bin' for p in (src,dst) if p for x in p.parts):
                    raise ValueError('旧版移动操作需人工核对')
                safe_path(src)
                if dst:safe_path(dst)
                recorded=self.bin_record(op['file_id'],op['task'])
                if op['kind']=='recycle':
                    if io_path(src).exists():
                        check_signature(io_path(src).stat(),recorded)
                        self.finish_op(op['id'],'failed','移动中断，原文件仍存在')
                    else:
                        self.finish_op(op['id'],'review','旧版操作中断，请手动核对原文件')
                    continue
                if op['kind']=='purge':
                    if io_path(src).is_file():
                        with locked_file(src) as f:
                            check_signature(os.fstat(f.fileno()),recorded)
                            if digest(f)!=op['sha']:raise ValueError('回收站文件指纹不一致')
                        self.finish_op(op['id'],'failed','清除未完成，回收站文件仍存在')
                    else:
                        # Absence may mean an unplugged drive, not a completed purge.
                        self.finish_op(op['id'],'review','清除中断，需核对回收站文件是否存在')
                    continue
                if not io_path(src).exists() and dst and io_path(dst).is_file():
                    with locked_file(dst) as f:
                        check_signature(os.fstat(f.fileno()),recorded)
                        if digest(f)!=op['sha']:raise ValueError('目标指纹不一致')
                    with self.connection() as c:
                        if op['kind'] in ('isolate','bin'):
                            c.execute('INSERT OR REPLACE INTO quarantine VALUES(?,?,?,?,?,?,?,?,?,NULL)',
                                      (op['file_id'],op['task'],op['source'],op['target'],op['sha'],op['size'],'isolated',op['created'],now()))
                        elif op['kind']=='restore':
                            c.execute("UPDATE quarantine SET state='restored',updated=?,restored_path=? WHERE id=?",(now(),op['target'],op['file_id']))
                            self.forget_bin_group(c,recorded)
                        else:raise ValueError('无法识别的操作，请核对原文件')
                        c.execute("UPDATE operations SET state='complete',updated=?,error=? WHERE id=?",
                                  (now(),'启动时核对完成',op['id']))
                elif io_path(src).exists() and dst and not io_path(dst).exists():
                    with locked_file(src) as f:
                        check_signature(os.fstat(f.fileno()),recorded)
                        if digest(f)!=op['sha']:raise ValueError('原位置指纹不一致')
                    self.finish_op(op['id'],'failed','移动未完成，原文件仍存在；请重新生成计划')
                else:self.finish_op(op['id'],'review','源与目标状态不明确，请人工核对')
            except Exception as e:self.finish_op(op['id'],'review',e)

    def review(self,tid,a,b,decision,*,ai=False):
        """Record an unordered pair for this scan. No file operation is created."""
        if decision not in ('similar','different','') or a==b or not all(isinstance(x,str) for x in (tid,a,b)):
            raise ValueError('请选择两张不同图片，并指定相似、不同或撤销')
        task=self.task(tid)
        if not task or task['status']!='complete':
            raise ValueError('请在扫描完成后核对图片')
        a,b=sorted((a,b))
        if decision:
            rows=self.rows("""SELECT f.* FROM files f LEFT JOIN quarantine q ON f.id=q.id
                WHERE f.task=? AND f.id IN (?,?) AND f.phash IS NOT NULL AND
                NOT EXISTS(SELECT 1 FROM operations o WHERE o.file_id=f.id AND (o.state IN ('prepared','review')
                    OR (o.kind='recycle' AND o.state='complete'))) AND
                (q.state IS NULL OR (q.state='restored' AND (q.restored_path IS NULL OR q.restored_path=f.path)))""",(tid,a,b))
            if len(rows)!=2 or (rows[0]['grp'] and rows[0]['grp']==rows[1]['grp']):
                raise ValueError('两张图片不在同一次扫描的相似候选中')
            if not ai and (int(rows[0]['phash'],16)^int(rows[1]['phash'],16)).bit_count()>32:
                raise ValueError('图片距离超过可核对范围')
            for f in rows:self.validate_file(f,task)
        with self.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            if not c.execute("SELECT 1 FROM tasks WHERE id=? AND status='complete'",(tid,)).fetchone():
                raise ValueError('该扫描记录已清除')
            ai_assist.sync_review(c,tid,a,b,decision,ai)
            if decision:
                c.execute('INSERT OR REPLACE INTO image_reviews VALUES(?,?,?,?,?)',(tid,a,b,decision,now()))
            else:
                c.execute('DELETE FROM image_reviews WHERE task=? AND a=? AND b=?',(tid,a,b))
        return {'decision':decision}

    def similar(self,tid,distance=6):
        task=self.task(tid)
        if not task or task['status']!='complete':
            return dict(pairs=[],truncated=False,images=0)
        # Pull only compact matching columns for the whole gallery. Resolve
        # complete paths and metadata just for visible pairs in one snapshot.
        with self.connection() as c:
            c.execute('BEGIN')
            rows = c.execute("""SELECT f.id,f.grp,f.phash FROM files f LEFT JOIN quarantine q ON f.id=q.id
                WHERE f.task=? AND f.phash IS NOT NULL AND
                    NOT EXISTS(SELECT 1 FROM operations o WHERE o.file_id=f.id AND (o.state IN ('prepared','review')
                        OR (o.kind='recycle' AND o.state='complete'))) AND
                (q.state IS NULL OR (q.state='restored' AND (q.restored_path IS NULL OR q.restored_path=f.path)))
                ORDER BY f.path""", (tid,))
            count, matches, truncated = picture_pairs(rows, distance)
            ids = list({fid for a, b, _ in matches for fid in (a, b)})
            files = {}
            for i in range(0, len(ids), 512):
                batch = ids[i:i+512]
                placeholders = ','.join('?' for _ in batch)
                for row in c.execute(f'SELECT * FROM files WHERE id IN ({placeholders})', batch):
                    files[row['id']] = dict(row)
            reviews = {(a, b): result for a, b, result in
                       c.execute('SELECT a,b,decision FROM image_reviews WHERE task=?', (tid,))}
        pairs = []
        for left, right, d in matches:
            a, b = files[left], files[right]
            if a['path'] > b['path']:
                a, b = b, a
            key = tuple(sorted((left, right)))
            pairs.append(dict(a=a, b=b, distance=d, decision=reviews.get(key, '')))
        pairs.sort(key=lambda x:x['distance'])
        return dict(pairs=pairs, truncated=truncated, images=count)

    def export_csv(self,tid=None):
        out=io.StringIO(newline='');writer=csv.writer(out)
        status={'original':'原位置','recycled':'旧版系统回收站','review':'需核查','isolated':'已移到回收站',
                'purged':'已彻底删除','restored':'已还原','renamed':'已改名还原','complete':'已完成',
                'prepared':'待核对','failed':'失败','cancelled':'已取消','interrupted':'已中断',
                'running':'扫描中','rejected':'已拒绝','skipped':'已跳过'}
        kinds={'recycle':'旧版系统回收站','bin':'移到回收站','isolate':'移到回收站','restore':'还原','purge':'彻底删除'}
        def cell(x):
            x=str(x if x is not None else '')
            return "'"+x if x.lstrip().startswith(('=','+','-','@')) or x.startswith(('\t','\r','\n')) else x
        if tid:
            task=self.task(tid)
            if not task:raise ValueError('扫描记录不存在')
            config,stats=task['config'],task['stats']
            standalone=config.get('mode')=='ai'
            if standalone:
                options=[('扫描模式','AI 图片扫描'),('扩展名',config['extensions'])]
                counters=[('found','找到图片数'),('ai_valid','有效图片数'),('ai_skipped','跳过图片数'),
                          ('ai_cached','复用特征数'),('ai_pairs','自动推荐对数')]
            else:
                writer.writerow(['重复组','路径','字节大小','SHA-256','状态','修改时间','还原位置'])
                for g in self.groups(tid):
                    for f in g['files']:
                        try:mtime=datetime.fromtimestamp(int(f['mtime'])/1e9).isoformat(timespec='seconds')
                        except (ValueError,OverflowError,OSError):mtime=f['mtime']
                        writer.writerow([cell(x) for x in (g['id'],f['path'],f['size'],f['sha'],
                            status.get(f['availability'],f['availability']),mtime,f['restored_path'])])
                writer.writerow([])
                options=[('策略','全量指纹' if config.get('strategy')=='full' else '大小预筛选'),
                         ('最小文件大小（字节）',config.get('min_size',0)),
                         ('扩展名',config.get('extensions') or '全部'),
                         ('相似图片','开启' if config.get('images') else '关闭')]
                counters=[('found','扫描文件数'),('hashed','计算 SHA-256 文件数'),('groups','重复组数'),
                          ('redundant','多余副本数'),('removable','可处理逻辑容量（字节）')]
            writer.writerow(['扫描概况','数值'])
            for key,value in [('任务编号',tid),('开始时间',task['created']),
                              ('状态',status.get(task['status'],task['status'])),*options]:
                writer.writerow([key,cell(value)])
            for path in config.get('roots',[]):writer.writerow(['扫描目录',cell(path)])
            for path in config.get('excludes',[]):writer.writerow(['排除路径',cell(path)])
            for key,label in [*counters,('errors','异常数'),('elapsed','扫描耗时（秒）'),
                              ('read_bytes','指纹与核验读取量（字节）'),
                              ('peak_memory','采样进程峰值内存（字节）')]:
                writer.writerow([label,cell(stats.get(key))])
            writer.writerow([]);writer.writerow(['异常路径','原因'])
            for r in self.rows('SELECT * FROM errors WHERE task=?',(tid,)):writer.writerow([cell(r['path']),cell(r['message'])])
            writer.writerow([]);writer.writerow(['图片 A','图片 B','汉明距离','人工标注','标注时间'])
            for r in self.rows("""SELECT a.path AS pa,b.path AS pb,a.phash AS ha,b.phash AS hb,r.decision,r.updated
                FROM image_reviews r JOIN files a ON r.a=a.id JOIN files b ON r.b=b.id
                WHERE r.task=? ORDER BY r.updated""",(tid,)):
                writer.writerow([cell(r['pa']),cell(r['pb']),(int(r['ha'],16)^int(r['hb'],16)).bit_count(),
                                 '相似' if r['decision']=='similar' else '不同',r['updated']])
            with self.connection() as db:
                db.execute('BEGIN')
                run=db.execute('SELECT summary FROM ai_runs WHERE task=?',(tid,)).fetchone()
                if run:
                    from .ai_vision import MODEL_ID,MODEL_NAME
                    lessons=ai_assist._lessons(db,MODEL_ID)
                    writer.writerow([])
                    matcher=json.loads(run[0]).get('matcher','旧版 AI 评分')
                    writer.writerow(['AI 图片扫描' if standalone else 'AI 辅助识别',
                                     MODEL_NAME,cell(matcher),'仅供核对，匹配分不是概率'])
                    writer.writerow(['图片 A','图片 B','汉明距离','基础分','当前匹配分','人工标注','已用于学习'])
                    for pair in ai_assist._ranked(db,tid,lessons,ai_assist._enabled(db)):
                        writer.writerow([cell(pair['a']['path']),cell(pair['b']['path']),pair['distance'],
                                         pair['base'],pair['score'],{'similar':'相似','different':'不同'}.get(pair['decision'],''),
                                         '是' if pair['learned'] else '否'])
            if standalone:
                return ('\ufeff'+out.getvalue()).encode('utf-8')
            writer.writerow([])
        writer.writerow(['操作编号','类型','原始文件','操作源路径','目标路径','字节大小','状态',
                         '开始时间','更新时间','详情','扫描任务','批次','SHA-256'])
        entries=self.operations(tid)
        for r in entries:
            if r['kind']=='recycle':r['target']='旧版系统回收站'
            r['kind']=kinds.get(r['kind'],r['kind'])
            r['state']=status.get(r['state'],r['state'])
            writer.writerow([cell(r[k]) for k in ('id','kind','original','source','target','size','state',
                                                   'created','updated','error','task','batch','sha')])
        writer.writerow([])
        writer.writerow(['操作统计','文件次数','逻辑容量（字节）'])
        for row in self.operation_totals(tid):
            writer.writerow(row)
        return ('\ufeff'+out.getvalue()).encode('utf-8')

    def operations(self,tid=None):
        return self.rows("""SELECT o.*,COALESCE(f.path,q.original,CASE WHEN o.kind='bin' THEN o.source END) AS original FROM operations o
            LEFT JOIN files f ON f.id=o.file_id LEFT JOIN quarantine q ON q.id=o.file_id
            WHERE (? IS NULL OR o.task=?) ORDER BY o.created DESC,o.rowid DESC""",(tid,tid))

    def operation_totals(self,tid=None):
        done={r['kind']:(r['n'],r['bytes']) for r in self.rows("""SELECT kind,count(*) n,sum(size) bytes
              FROM operations WHERE state='complete' AND (? IS NULL OR task=?) GROUP BY kind""",(tid,tid))}
        current=self.one("""SELECT count(*) n,COALESCE(sum(size),0) bytes FROM quarantine
                WHERE state='isolated' AND (? IS NULL OR task=?)""",(tid,tid))
        moved=tuple(sum(pair) for pair in zip(done.get('bin',(0,0)),done.get('isolate',(0,0))))
        return [('累计移到回收站',*moved),('累计还原',*done.get('restore',(0,0))),
                ('累计彻底删除',*done.get('purge',(0,0))),('当前回收站',current['n'],current['bytes'])]
