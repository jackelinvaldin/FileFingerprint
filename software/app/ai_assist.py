"""Read-only AI picture scans and backwards-compatible 2.7 result review."""
import json
import logging
import os
import sqlite3
import tempfile
import threading
import time
from contextlib import contextmanager

from .filesystem import check_signature, digest, locked_file
from .results import _LIVE
from .scan_io import scan_file

MATCHER = '同源判别模型 v1'

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_runs(
    task TEXT PRIMARY KEY, model TEXT NOT NULL, summary TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ai_candidates(
    task TEXT NOT NULL, a TEXT NOT NULL, b TEXT NOT NULL,
    content_key TEXT NOT NULL, features TEXT NOT NULL, manual INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(task,a,b));
CREATE TABLE IF NOT EXISTS ai_cache(
    model TEXT NOT NULL, sha TEXT NOT NULL, vector BLOB NOT NULL, phash TEXT, crop TEXT,
    PRIMARY KEY(model,sha));
CREATE TABLE IF NOT EXISTS ai_lessons(
    task TEXT NOT NULL, a TEXT NOT NULL, b TEXT NOT NULL,
    model TEXT NOT NULL, content_key TEXT NOT NULL, features TEXT NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN ('similar','different')), PRIMARY KEY(task,a,b));
CREATE INDEX IF NOT EXISTS lesson_content ON ai_lessons(model,content_key);
CREATE TABLE IF NOT EXISTS preferences(key TEXT PRIMARY KEY,value TEXT NOT NULL);
"""
TABLES = ('ai_lessons', 'ai_candidates', 'ai_runs', 'ai_cache')
# Keep the most recently computed vectors. They never establish file equality.
_CACHE_LIMIT = 16384
_DEFAULT = dict(status='idle', stage='load', processed=0, total=0, cached=0, skipped=0, matcher='',
                error='', truncated=False, elapsed=0)


def _enabled(db):
    row = db.execute("SELECT value FROM preferences WHERE key='ai_learning'").fetchone()
    return not row or row[0] == '1'


def _lessons(db, model):
    # A rescan or renamed copy of the same content cannot multiply its weight.
    # Undoing the latest decision restores the previous scan's example, if any.
    return db.execute("""SELECT task,a,b,features,decision FROM ai_lessons
        WHERE rowid IN (SELECT max(rowid) FROM ai_lessons WHERE model=? GROUP BY content_key)
        ORDER BY rowid""", (model,)).fetchall()


def _learning(db, lessons):
    positive = sum(r['decision'] == 'similar' for r in lessons)
    return dict(enabled=_enabled(db), similar=positive, different=len(lessons)-positive)


def sync_review(db, tid, a, b, decision, ai):
    """Run inside the same write transaction as the shared manual label."""
    if ai:
        from .ai_vision import MODEL_ID
        pair = db.execute("""SELECT c.content_key,c.features FROM ai_candidates c
            JOIN ai_runs r ON c.task=r.task WHERE r.model=? AND c.task=? AND c.a=? AND c.b=?""",
            (MODEL_ID, tid, a, b)).fetchone()
        if not pair:
            raise ValueError('请在 AI 检测结果中选择一对图片')
        if decision and _enabled(db):
            db.execute('INSERT OR REPLACE INTO ai_lessons VALUES(?,?,?,?,?,?,?)',
                       (tid, a, b, MODEL_ID, pair[0], pair[1], decision))
            return
    # An undo, a conflicting correction in the original mode, or a correction
    # while learning is paused must not leave a contradictory training signal.
    db.execute('DELETE FROM ai_lessons WHERE task=? AND a=? AND b=? AND decision!=?',
               (tid, a, b, decision))


def _visible(db, tid):
    """Only expose available, non-recycled members of this scan."""
    records = db.execute(f"""SELECT f.id,f.name,f.path,f.size,f.mtime,f.phash
        FROM files f LEFT JOIN quarantine q ON q.id=f.id
        WHERE f.id IN (SELECT a FROM ai_candidates WHERE task=?
                       UNION SELECT b FROM ai_candidates WHERE task=?)
        AND f.task=? AND {_LIVE}""", (tid, tid, tid))
    return {row['id']:dict(row) for row in records}


def _ranked(db, tid, lessons, enabled):
    from .ai_rank import Learner
    model = Learner([(json.loads(r['features']), r['decision']) for r in lessons] if enabled else [])
    taught = {(r['a'],r['b']) for r in lessons if r['task'] == tid}
    files = _visible(db,tid)
    output = []
    for a,b,features,decision,manual in db.execute("""SELECT c.a,c.b,c.features,r.decision,c.manual
        FROM ai_candidates c LEFT JOIN image_reviews r
        ON r.task=c.task AND r.a=c.a AND r.b=c.b WHERE c.task=?""",(tid,)):
        if a not in files or b not in files:
            continue
        left, right = sorted((files[a], files[b]), key=lambda f:f['path'])
        feature = json.loads(features)
        base = float(model.base(feature))
        score = float(model.score(feature)) if enabled else base
        distance = (int(left['phash'],16) ^ int(right['phash'],16)).bit_count()
        output.append(dict(a=left,b=right,score=score,base=base,distance=distance,
                           decision=decision or '', learned=(a,b) in taught,manual=bool(manual)))
    output.sort(key=lambda pair:(-pair['score'], -pair['base'],pair['a']['path'],pair['b']['path']))
    return output


@contextmanager
def _matrix(directory, n, dim):
    """Bound peak RAM for large albums. TemporaryFile is unlinked on close."""
    import numpy as np
    if n <= 8192:
        yield np.empty((n,dim), dtype=np.float32)
        return
    with tempfile.TemporaryFile(dir=directory) as file:
        vectors = np.memmap(file,dtype=np.float32,mode='w+',shape=(n,dim))
        try:
            yield vectors
        finally:
            vectors._mmap.close()


def _image_vector(row, db, stopped, vision, pending=None):
    """Hash and describe a single guarded file; a new scan has no pHash yet."""
    from PIL import Image, ImageOps
    from .preview import _FORMATS, _MAX_BYTES, _MAX_PIXELS
    import numpy as np
    if row['size'] > _MAX_BYTES:
        raise ValueError('图片超过 64 MB，已跳过识别')
    opener = scan_file if row['phash'] is None else locked_file
    with opener(row['path']) as stream:
        check_signature(os.fstat(stream.fileno()),row)
        sha = digest(stream,cancelled=stopped)
        if row['sha'] and row['sha'] != sha:
            raise ValueError('图片内容已变动')
        cached = pending.get(sha) if pending else None
        if not cached:
            cached = db.execute('SELECT vector,phash,crop FROM ai_cache WHERE model=? AND sha=?',
                                (vision.MODEL_ID,sha)).fetchone()
        if cached and len(cached[0]) == vision.DIM*4:
            vec = np.frombuffer(cached[0],dtype='<f4')
            # A 2.7 cache row may lack the pHash. Backfill it on first use.
            phash = row['phash'] or cached[1]
            if (all(isinstance(h,str) and len(h)==width and
                    all(c in '0123456789abcdef' for c in h) for h,width in ((phash,16),(cached[2],32))) and
                    np.isfinite(vec).all() and abs(np.linalg.norm(vec)-1)<.002):
                check_signature(os.fstat(stream.fileno()),row)
                row['phash'] = phash
                row['crop'] = cached[2]
                return sha,vec,True
        stream.seek(0)
        phash = row['phash']
        try:
            with Image.open(stream,formats=_FORMATS) as im:
                if im.width*im.height>_MAX_PIXELS or max(im.size)>65535:
                    raise ValueError('图片尺寸过大，已跳过识别')
                if not phash:
                    # One decode supplies both fingerprints. Use the original
                    # orientation-aware resolution for the same pHash as 2.7.
                    import imagehash
                    ImageOps.exif_transpose(im,in_place=True)
                    phash = str(imagehash.phash(im))
                    im.thumbnail((768,768),Image.Resampling.LANCZOS)
                else:
                    im.thumbnail((768,768),Image.Resampling.LANCZOS)
                    ImageOps.exif_transpose(im,in_place=True)
                if im.has_transparency_data:
                    with im.convert('RGBA') as rgba:
                        rgb=Image.new('RGB',im.size,'white')
                        rgb.paste(rgba,mask=rgba.getchannel('A'))
                else:
                    rgb=im.convert('RGB')
        except (InterruptedError,MemoryError,ImportError,ValueError):
            raise
        except Exception as exc:
            # Damaged files may trigger several different PIL plug-in errors.
            raise ValueError('图片损坏、无法读取或格式不受支持') from exc
        with rgb:
            if stopped():
                raise InterruptedError
            from .ai_matcher import crop_hash
            row['crop'] = crop_hash(rgb)
            vec = np.asarray(vision.describe(rgb),dtype='<f4')
        check_signature(os.fstat(stream.fileno()),row)
        if vec.shape != (vision.DIM,) or not np.isfinite(vec).all():
            raise RuntimeError('视觉模型输出无效')
        row['phash'] = phash
        return sha,vec,False


def _flush_cache(db, pending, model):
    if not pending:
        return
    db.executemany('INSERT OR REPLACE INTO ai_cache(model,sha,vector,phash,crop) VALUES(?,?,?,?,?)',
                   ((model,sha,*record) for sha,record in pending.items()))
    db.execute("""DELETE FROM ai_cache WHERE rowid <= (
        SELECT rowid FROM ai_cache ORDER BY rowid DESC LIMIT 1 OFFSET ?)""",(_CACHE_LIMIT,))
    db.commit()
    pending.clear()


def analyze(engine, tid, rows, stopped, update, report=None):
    """Shared inference. Caller owns the scan lock and publishes one full result.

    A standalone scan passes freshly enumerated rows. A 2.7 rerun passes one
    live representative per byte-verified group, already carrying a pHash.
    """
    from . import ai_vision as vision
    from .ai_rank import candidates
    start = time.perf_counter()
    total = len(rows)
    update(stage='load', processed=0, total=total)
    if total:
        vision.ready()
        from .ai_matcher import load
        load()
    valid, pending, crops = [], {}, []
    skipped=cached=0
    with _matrix(engine.data_dir,total,vision.DIM) as vectors:
        update(stage='extract', processed=0, total=total)
        with engine.connection() as db:
            for index,row in enumerate(rows):
                if stopped():
                    raise InterruptedError
                try:
                    sha,vec,hit=_image_vector(row,db,stopped,vision,pending)
                except InterruptedError:
                    raise
                except (OSError, ValueError, SyntaxError, OverflowError) as exc:
                    skipped+=1
                    if report:
                        report(row['path'],exc)
                else:
                    row['sha']=sha
                    vectors[len(valid)]=vec
                    valid.append((row['id'],row['phash'],sha))
                    crops.append(row['crop'])
                    if hit:
                        cached+=1
                    else:
                        pending[sha]=(vec.tobytes(),row['phash'],row['crop'])
                        if len(pending)>=64:
                            _flush_cache(db,pending,vision.MODEL_ID)
                update(processed=index+1,skipped=skipped,cached=cached)
            _flush_cache(db,pending,vision.MODEL_ID)
        pairs=[]
        truncated=False
        if len(valid)>1:
            update(stage='match', processed=0,total=len(valid)*(len(valid)-1)//2)
            pairs,truncated=candidates(vectors[:len(valid)], [f[1] for f in valid], crops=crops,
                cancel=stopped,progress=lambda done,n:update(processed=int(done),total=int(n)))
        records=[]
        for i,j,feature in pairs:
            if stopped():
                raise InterruptedError
            a,b=sorted((valid[i][0],valid[j][0]))
            content=''.join(sorted((valid[i][2],valid[j][2])))
            records.append((tid,a,b,content,json.dumps(feature,allow_nan=False)))
    summary=dict(status='complete',stage='complete',processed=total,total=total,
                 skipped=skipped,cached=cached,error='',truncated=bool(truncated),
                 matcher=MATCHER,elapsed=round(time.perf_counter()-start,3))
    return summary, records, valid


def publish(db, tid, summary, records, valid):
    """Caller wraps this and the final status in the same transaction."""
    from .ai_vision import MODEL_ID
    db.execute('DELETE FROM ai_candidates WHERE task=? AND manual=0',(tid,))
    chosen=db.execute('SELECT a,b,content_key FROM ai_candidates WHERE task=?',(tid,)).fetchall()
    if chosen:
        keys={fid:sha for fid,_,sha in valid}
        invalid=[(tid,a,b) for a,b,key in chosen
                 if a not in keys or b not in keys or ''.join(sorted((keys[a],keys[b])))!=key]
        db.executemany('DELETE FROM ai_candidates WHERE task=? AND a=? AND b=?',invalid)
    db.executemany("""INSERT OR REPLACE INTO ai_candidates
        (task,a,b,content_key,features,manual) VALUES(?,?,?,?,?,0)""",records)
    db.execute('INSERT OR REPLACE INTO ai_runs VALUES(?,?,?)',
               (tid,MODEL_ID,json.dumps(summary)))


class AiAssist:
    def __init__(self,engine):
        self.engine = engine
        self.lock = threading.RLock()
        self.active = None
        self.cancel_event = threading.Event()
        self.states = {}

    def activity(self):
        with self.lock:
            return dict(task=self.active)

    def clear(self):
        with self.lock:
            self.states.clear()

    def _task(self,tid):
        task = self.engine.task(tid)
        if not task or task['status']!='complete' or not task['config'].get('images'):
            raise ValueError('请先开启“同时查找相似图片”并完成扫描')
        return task

    def status(self,tid):
        from .ai_vision import MODEL_NAME, MODEL_ID
        task=self._task(tid)
        with self.lock:
            state=self.states.get(tid,{}).copy()
        with self.engine.connection() as db:
            db.execute('BEGIN')
            prior=db.execute('SELECT summary FROM ai_runs WHERE task=? AND model=?',
                             (tid,MODEL_ID)).fetchone()
            if not state and prior:
                state=json.loads(prior[0])
            if task['config'].get('mode')=='ai':
                state['elapsed']=task['stats']['elapsed']
            pairs=[]
            if state.get('status')=='complete' and prior:
                lessons=_lessons(db,MODEL_ID)
                learning=_learning(db,lessons)
                pairs=_ranked(db,tid,lessons,learning['enabled'])
            else:
                # During inference the UI polls for progress, not for training
                # feature vectors. Do not fetch every saved sample each time.
                learning=dict(enabled=_enabled(db),similar=0,different=0)
                for label,n in db.execute("""SELECT decision,count(*) FROM ai_lessons
                    WHERE rowid IN (SELECT max(rowid) FROM ai_lessons WHERE model=? GROUP BY content_key)
                    GROUP BY decision""",(MODEL_ID,)):
                    learning[label]=n
            return {**_DEFAULT,**state,'pairs':pairs,'model':MODEL_NAME,'learning':learning}

    def settings(self,tid,enabled,reset):
        self._task(tid)
        with self.engine.connection() as db:
            if reset and enabled is None:
                db.execute('PRAGMA secure_delete=ON')
                db.execute('DELETE FROM ai_lessons')
            elif not reset and isinstance(enabled,bool):
                db.execute("INSERT OR REPLACE INTO preferences VALUES('ai_learning',?)",
                           ('1' if enabled else '0',))
            else:
                raise ValueError('请选择开关或重置学习')
        return self.status(tid)

    def choose(self,tid,a,b):
        """Examine a chosen pair even when it falls below the suggestion cutoff.

        Selecting two pictures is not a positive or negative label. Lessons
        can only be created by a separate, explicit review.
        """
        from . import ai_vision as vision
        from .ai_rank import pair_features
        if a==b:
            raise ValueError('请选择两张不同图片')
        a,b=sorted((a,b))
        if not self.engine.work_lock.acquire(blocking=False):
            raise ValueError('请先等待当前任务结束')
        try:
            task=self._task(tid)
            with self.engine.connection() as db:
                if not db.execute('SELECT 1 FROM ai_runs WHERE task=? AND model=?',
                                  (tid,vision.MODEL_ID)).fetchone():
                    raise ValueError('请先完成本次 AI 识别')
                rows=[dict(row) for row in db.execute(f"""SELECT f.* FROM files f
                    LEFT JOIN quarantine q ON q.id=f.id
                    WHERE f.task=? AND f.id IN (?,?) AND f.phash IS NOT NULL AND {_LIVE}
                    ORDER BY f.id""",(tid,a,b))]
                if len(rows)!=2:
                    raise ValueError('图片不可用，请重新选择已成功提取指纹的图片')
                if rows[0]['grp'] and rows[0]['grp']==rows[1]['grp']:
                    raise ValueError('这两张图片完全相同，已在“完全重复”中归组。请换一张。')
                descriptions=[]
                for row in rows:
                    self.engine.validate_file(row,task)
                    descriptions.append(_image_vector(row,db,lambda:False,vision))
                if descriptions[0][0]==descriptions[1][0] and task['config'].get('mode')!='ai':
                    raise ValueError('图片内容相同，请换一张')
                features=pair_features(descriptions[0][1],descriptions[1][1],
                                       rows[0]['phash'],rows[1]['phash'],
                                       crops=[row['crop'] for row in rows])
                content=''.join(sorted(d[0] for d in descriptions))
                db.execute("""INSERT OR IGNORE INTO ai_candidates
                    (task,a,b,content_key,features,manual) VALUES(?,?,?,?,?,1)""",
                    (tid,a,b,content,json.dumps(features,allow_nan=False)))
        finally:
            self.engine.work_lock.release()
        return self.status(tid)

    def start(self,tid):
        if not self.engine.work_lock.acquire(blocking=False):
            raise ValueError('请先等待当前任务结束或取消当前任务')
        try:
            if self._task(tid)['config'].get('mode')=='ai':
                raise ValueError('请从“新建扫描”重新开始 AI 图片扫描')
            with self.lock:
                self.active=tid
                self.cancel_event.clear()
                self.states[tid]={**_DEFAULT,'status':'running'}
            threading.Thread(target=self._run,args=(tid,),name='image-assist',daemon=True).start()
        except BaseException:
            with self.lock:
                self.active=None
                self.states.pop(tid,None)
            self.engine.work_lock.release()
            raise
        return self.status(tid)

    def cancel(self,tid):
        with self.lock:
            if self.active==tid:
                self.cancel_event.set()
        return self.status(tid)

    def _run(self,tid):
        start=time.perf_counter()
        final=dict(status='failed',error='AI 识别未完成，请重试。指纹比对结果仍可使用。')
        stopped=self.cancel_event.is_set
        def update(**changes):
            if stopped():
                raise InterruptedError
            with self.lock:
                self.states[tid].update(**changes,elapsed=round(time.perf_counter()-start,3))
        try:
            # Select one live representative per byte-verified group. The group
            # key is never inferred from embedding similarity or from pHash.
            rows=self.engine.rows(f"""SELECT f.*,min(f.path) AS first_path
                FROM files f LEFT JOIN quarantine q ON q.id=f.id
                WHERE f.task=? AND f.phash IS NOT NULL AND {_LIVE}
                GROUP BY coalesce(f.grp,f.id) ORDER BY first_path""",(tid,))
            summary,records,valid=analyze(self.engine,tid,rows,stopped,update)
            with self.engine.connection() as db:
                if stopped():
                    raise InterruptedError
                publish(db,tid,summary,records,valid)
                if stopped():
                    raise InterruptedError
            summary['elapsed']=round(time.perf_counter()-start,3)
            with self.engine.connection() as db:
                db.execute('UPDATE ai_runs SET summary=? WHERE task=?',(json.dumps(summary),tid))
            final=summary
        except InterruptedError:
            final=dict(status='cancelled',error='')
        except Exception as exc:
            logging.exception('AI analysis failed')
            if isinstance(exc,(sqlite3.Error,OSError)):
                final['error']='无法读写本机分析数据，请检查剩余空间和访问权限。'
            elif isinstance(exc,RuntimeError) and str(exc).startswith('无法加载本机 AI 模型'):
                final['error']=str(exc)
        finally:
            with self.lock:
                self.active=None
                self.states[tid].update(final)
                self.engine.work_lock.release()

