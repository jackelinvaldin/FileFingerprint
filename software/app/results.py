"""Small result pages for the desktop UI. Scan reports still use the full snapshot."""
from functools import lru_cache

# The group index contains only immutable scan membership. Always read live file
# state again when a page is opened, including after a restore or recycle.
_STATE = """CASE WHEN EXISTS(SELECT 1 FROM operations o WHERE o.file_id=f.id
                  AND o.kind='recycle' AND o.state='complete') THEN 'recycled'
             WHEN EXISTS(SELECT 1 FROM operations o WHERE o.file_id=f.id
                  AND o.state IN ('prepared','review')) THEN 'review'
             WHEN q.state='restored' AND q.restored_path IS NOT NULL
                  AND q.restored_path!=f.path THEN 'renamed'
             ELSE COALESCE(q.state,'original') END"""
_LIVE = """NOT EXISTS(SELECT 1 FROM operations o WHERE o.file_id=f.id
              AND (o.state IN ('prepared','review') OR (o.kind='recycle' AND o.state='complete')))
           AND (q.state IS NULL OR (q.state='restored' AND
              (q.restored_path IS NULL OR q.restored_path=f.path)))"""
_IMAGE = """((length(f.name)>4 AND lower(substr(f.name,-4)) IN ('.jpg','.png','.bmp','.gif','.tif'))
          OR (length(f.name)>5 AND lower(substr(f.name,-5)) IN ('.jpeg','.webp','.tiff')))"""
_FROM = " FROM files f LEFT JOIN quarantine q ON q.id=f.id WHERE f.task=? "
_PER_GROUP = 50
_PAGE_SIZE = 12


class ResultPages:
    def __init__(self, engine):
        self.engine = engine
        # Index only supported pictures. Reading the first few thumbnails in
        # history shouldn't require a scan of all the non-image files.
        with engine.connection() as db:
            db.execute('CREATE INDEX IF NOT EXISTS task_photos ON files(task,path) WHERE ' +
                       _IMAGE.replace('f.name','name'))
        # One sort order per currently viewed task, never cache file contents.
        self.index = lru_cache(maxsize=1)(self._index)

    def _index(self, tid, sort):
        with self.engine.connection() as db:
            # SQLite returns name from the row with the minimum path. Only
            # aggregate, never deserialize the complete rows to paint page 1.
            groups = db.execute("""SELECT grp, size, COUNT(*), MIN(path), name
                 FROM files WHERE task=? AND grp IS NOT NULL GROUP BY grp""",(tid,)).fetchall()
        if sort=='name':
            def name_key(g):
                try:
                    return g[4].casefold().encode('gb18030'),g[3]
                except UnicodeError:
                    return g[4].encode('utf-8','replace'),g[3]
            groups.sort(key=name_key)
        elif sort=='count':
            groups.sort(key=lambda g:(-g[2],-g[1],g[3]))
        else:
            groups.sort(key=lambda g:(-(g[2]-1)*g[1],-g[1],g[3]))
        return groups

    def _members(self, db, tid, gid, offset, key=''):
        # Put a matching member in view even in a 100,000-member group.
        # This display order must not change the automatic choice of keeper.
        order = 'matches(f.path) DESC, f.path' if key else 'f.path'
        return [dict(row) for row in db.execute(
            f"""SELECT f.id,f.name,f.path,f.mtime,f.size,f.sha,q.restored_path,
                {_STATE} AS availability {_FROM} AND f.grp=? ORDER BY {order} LIMIT ? OFFSET ?""",
            (tid,gid,_PER_GROUP,offset))]

    def members(self, tid, gid, offset, query=''):
        key = query.strip().casefold()
        with self.engine.connection() as db:
            if key:
                db.create_function('matches',1,lambda path:int(key in path.casefold()))
            return self._members(db,tid,gid,offset,key)

    def active_ids(self, tid, gid):
        with self.engine.connection() as db:
            return [row[0] for row in db.execute(
                f"SELECT f.id {_FROM} AND f.grp=? AND {_LIVE} ORDER BY f.path",(tid,gid))]

    def groups(self, tid, page, sort, query):
        task = self.engine.task(tid)
        if not task or task['status']!='complete':
            raise ValueError('当前任务没有完整的检测结果')
        groups = self.index(tid,sort)
        key = query.strip().casefold()
        with self.engine.connection() as db:
            if key:
                db.create_function('matches',1,lambda path: int(key in path.casefold()))
                ids = {r[0] for r in db.execute(
                    'SELECT DISTINCT grp FROM files WHERE task=? AND grp IS NOT NULL AND matches(path)',(tid,))}
                groups = [g for g in groups if g[0] in ids]
            count = len(groups)
            start = (page-1)*_PAGE_SIZE
            visible = []
            for gid,size,n,_,_ in groups[start:start+_PAGE_SIZE]:
                files = self._members(db,tid,gid,0,key)
                if not files:continue
                if n>len(files):
                    live = db.execute(f"SELECT COUNT(*) {_FROM} AND f.grp=? AND {_LIVE}",(tid,gid)).fetchone()[0]
                else:
                    live = sum(f['availability'] in ('original','restored') for f in files)
                visible.append(dict(id=gid,sha=files[0]['sha'],size=size,count=n,live=live,files=files))
        return dict(groups=visible,total=count,page=page,limit=_PAGE_SIZE,
                    redundant=sum(g[2]-1 for g in groups) if key else task['stats']['redundant'],
                    removable=sum((g[2]-1)*g[1] for g in groups) if key else task['stats']['removable'])

    def photos(self, tid, query, offset, limit):
        task=self.engine.task(tid)
        if not task or task['status']!='complete':
            return dict(total=0,files=[])
        key=query.strip().casefold()
        where=f"{_FROM} AND {_IMAGE} AND {_LIVE}"
        if task['config'].get('mode')=='ai':
            where+=' AND f.phash IS NOT NULL'
        with self.engine.connection() as db:
            if key:
                db.create_function('matches',1,lambda path:int(key in path.casefold()))
                where+=' AND matches(f.path)'
            total=db.execute('SELECT COUNT(*)'+where,(tid,)).fetchone()[0]
            files=[dict(r) for r in db.execute(
                "SELECT f.id,f.name,f.path,f.size,f.mtime"+where+" ORDER BY f.path LIMIT ? OFFSET ?",
                (tid,limit,offset))]
        return dict(total=total,files=files)

