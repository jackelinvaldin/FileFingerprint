import secrets
import time
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, Request, HTTPException, Query
from fastapi.responses import Response, JSONResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from .engine import Engine
from .look import dress, saved_look
from .ai_assist import AiAssist
from .results import ResultPages
from .finder import FinderManager
from .storage import StorageManager
from .preview import image_response, finder_image_response

class Scan(BaseModel):
    mode: Literal['standard', 'ai'] = 'standard'
    roots: list[str] = Field(min_length=1,max_length=20)
    excludes: list[str] = Field(default_factory=list,max_length=100)
    min_size: int = Field(default=0,ge=0,le=2**53-1)
    extensions: str = ''
    images: bool = True
    strategy: str = 'prefilter'
    distance: int = Field(default=6,ge=0,le=32)

class Display(BaseModel):
    scale: int = Field(default=100,ge=100,le=130)
    motion: bool = True
    mode: Literal['auto', 'light', 'dark'] = 'auto'
    theme: Literal['ocean', 'jade', 'amber', 'rose', 'slate', 'aurora', 'lagoon', 'sunset'] = 'ocean'
    sound: bool = True
    fireworks: bool = True

class Find(BaseModel):
    model_config = ConfigDict(extra='forbid')
    roots: list[str] = Field(default_factory=list, max_length=20)
    all: StrictBool = False

class StorageItem(BaseModel):
    model_config = ConfigDict(extra='forbid')
    job: str
    id: str = Field(max_length=12)

class StorageMove(BaseModel):
    model_config = ConfigDict(extra='forbid')
    job: str
    ids: list[str] = Field(min_length=1, max_length=200)
    confirm: str = ''

class Learning(BaseModel):
    model_config = ConfigDict(extra='forbid')
    enabled: StrictBool | None = None
    reset: StrictBool = False

class ImagePair(BaseModel):
    a: str
    b: str

class ImageLabel(ImagePair):
    decision: Literal['similar','different','']

def create_app(data_dir, web_dir, token=None, exit_callback=None, activate_callback=None, desktop=False):
    token=token or secrets.token_urlsafe(32)
    engine=Engine(data_dir)
    pages=ResultPages(engine)
    ai=AiAssist(engine)
    finder=FinderManager(engine.data_dir)
    storage=StorageManager(engine)
    @asynccontextmanager
    async def lifespan(_):
        try:
            yield
        finally:
            finder.clear()
            storage.close()
    api=FastAPI(title='文件指纹',docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
    api.state.engine=engine
    api.state.ai=ai
    api.state.finder=finder
    api.state.storage=storage
    api.state.token=token

    @api.middleware('http')
    async def guard(request:Request,call_next):
        host=request.headers.get('host','')
        if host.split(':')[0] not in ('127.0.0.1','localhost','testserver'):
            return JSONResponse({'detail':'仅允许本机访问'},status_code=403)
        origin=request.headers.get('origin')
        if origin and origin!=str(request.base_url).rstrip('/'):
            return JSONResponse({'detail':'请求来源不匹配'},status_code=403)
        if request.url.path.startswith('/api/') and request.url.path!='/api/bootstrap':
            if not secrets.compare_digest(request.cookies.get('fp_session',''),token):
                return JSONResponse({'detail':'会话失效，请通过桌面快捷方式重新打开'},status_code=401)
            if request.method not in ('GET','HEAD') and not secrets.compare_digest(request.headers.get('x-session',''),token):
                return JSONResponse({'detail':'操作校验失败，请重新打开程序'},status_code=403)
        response=await call_next(request)
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='no-referrer'
        response.headers['Content-Security-Policy']="default-src 'self'; img-src 'self' blob: data:; font-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        if request.url.path.startswith('/api/'):response.headers['Cache-Control']='no-store'
        return response

    @api.exception_handler(ValueError)
    async def value_error(request,exc):return JSONResponse({'detail':str(exc)},status_code=400)
    @api.exception_handler(OSError)
    async def os_error(request,exc):return JSONResponse({'detail':str(exc)},status_code=409)

    @api.post('/api/bootstrap')
    def bootstrap(payload:dict):
        if not secrets.compare_digest(str(payload.get('token','')),token):raise HTTPException(403,'打开链接已过期，请从桌面启动')
        r=JSONResponse({'ok':True})
        r.set_cookie('fp_session',token,httponly=True,samesite='strict')
        return r

    @api.get('/api/session')
    def session():
        settings=engine.rows("SELECT value FROM preferences WHERE key='display'")
        display=Display.model_validate_json(settings[0]['value']) if settings else Display()
        return dict(token=token,version='3.3.0',data_dir=str(engine.data_dir),desktop=desktop,display=display,
                    ai_task=ai.activity()['task'])

    @api.post('/api/display')
    def display(settings:Display):
        with engine.connection() as db:
            db.execute("INSERT OR REPLACE INTO preferences VALUES ('display', ?)",(settings.model_dump_json(),))
        return settings

    @api.post('/api/finder/start')
    def start_finder(payload:Find):
        return dict(id=finder.start(payload.roots,payload.all).id)

    @api.get('/api/finder')
    def find_files(q:str=Query('',max_length=2048),extensions:str=Query('',max_length=4096),
                   page:int=Query(1,ge=1),limit:int=Query(50,ge=1,le=200)):
        return finder.search(q,extensions,page,limit)

    @api.post('/api/finder/{job_id}/cancel')
    def cancel_finder(job_id:str):
        return dict(ok=finder.cancel(job_id))

    @api.post('/api/finder/clear')
    def clear_finder():
        finder.clear()
        return dict(ok=True)

    @api.post('/api/finder/files/{fid}/reveal')
    def reveal_file(fid:str):
        return finder.reveal(fid)

    @api.get('/api/finder/files/{fid}/image')
    def find_image(fid:str,size:str='thumb'):
        return finder_image_response(finder,fid,size)

    @api.get('/api/storage/drives')
    def storage_drives():
        from .storage import drives
        return drives()
    @api.post('/api/storage/start')
    def start_storage(payload:Find):
        return dict(id=storage.start(payload.roots,payload.all).id)
    @api.get('/api/storage')
    def storage_state(node:int=Query(0,ge=0,le=2**31-1),limit:int=Query(60,ge=1,le=5000)):
        return storage.state(node,limit)
    @api.get('/api/storage/files')
    def storage_files(job:str,node:int=Query(0,ge=0,le=2**31-1),kind:str='',days:int=Query(0,ge=0,le=36500),
                      offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=200)):
        return storage.files(job,node,kind,days,offset,limit)
    @api.get('/api/storage/places')
    def storage_places(job:str):
        return storage.places(job)
    @api.post('/api/storage/{job_id}/cancel')
    def cancel_storage(job_id:str):
        return dict(ok=storage.cancel(job_id))
    @api.post('/api/storage/clear')
    def clear_storage():
        storage.clear()
        return dict(ok=True)
    @api.post('/api/storage/reveal')
    def reveal_storage(payload:StorageItem):
        return storage.reveal(payload.job,payload.id)
    @api.post('/api/storage/move')
    def move_storage(payload:StorageMove):
        return storage.move(payload.job,payload.ids,payload.confirm)
    @api.get('/api/storage/move')
    def storage_moving():
        return storage.moving()
    @api.post('/api/storage/move/stop')
    def stop_storage_move():
        return storage.stop_moving()

    @api.post('/api/activate')
    def activate():return dict(ok=bool(activate_callback and activate_callback()))

    @api.post('/api/pick-folder')
    def pick_folder():
        code='''Add-Type -AssemblyName System.Windows.Forms
$owner=New-Object System.Windows.Forms.Form
$owner.TopMost=$true
$dlg=New-Object System.Windows.Forms.FolderBrowserDialog
$dlg.Description='选择要检测的文件夹'
$dlg.ShowNewFolderButton=$false
if($dlg.ShowDialog($owner) -eq 'OK'){[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;[Console]::Write($dlg.SelectedPath)}
$dlg.Dispose();$owner.Dispose()'''
        import base64
        proc=subprocess.run(['powershell.exe','-NoProfile','-STA','-EncodedCommand',base64.b64encode(code.encode('utf-16-le')).decode()],
                             capture_output=True,timeout=180,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if proc.returncode:raise ValueError('文件夹选择器未能打开，请手动粘贴路径')
        return dict(path=proc.stdout.decode('utf-8-sig').strip())

    @api.post('/api/scans')
    def scan(config:Scan):return dict(id=engine.start_scan(config.model_dump()))
    @api.get('/api/scans')
    def tasks():return engine.tasks()
    @api.get('/api/scans/{tid}/progress')
    def progress(tid:str,wait:bool=False):
        # End the poll as soon as the worker finishes. No SQLite query per tick.
        if wait:
            deadline=time.monotonic()+.38
            while tid in engine.jobs and time.monotonic()<deadline:
                time.sleep(.025)
        t=engine.task(tid)
        if not t:raise ValueError('任务不存在')
        return t
    @api.get('/api/scans/{tid}/results')
    def results(tid:str,page:int=Query(1,ge=1),sort:Literal['size','name','count']='size',
                q:str=Query('',max_length=2048)):
        return pages.groups(tid,page,sort,q)
    @api.get('/api/scans/{tid}/groups/{gid}/members')
    def members(tid:str,gid:str,offset:int=Query(0,ge=0,le=2**53-1),q:str=Query('',max_length=2048)):
        return pages.members(tid,gid,offset,q)
    @api.get('/api/scans/{tid}/groups/{gid}/available')
    def available(tid:str,gid:str):
        return pages.active_ids(tid,gid)
    @api.get('/api/scans/{tid}/gallery')
    def gallery(tid:str,q:str=Query('',max_length=2048),offset:int=Query(0,ge=0,le=2**53-1),limit:int=Query(48,ge=1,le=100)):
        return pages.photos(tid,q,offset,limit)
    @api.get('/api/scans/{tid}/errors')
    def errors(tid:str):
        return engine.rows('SELECT * FROM errors WHERE task=? LIMIT 500',(tid,))
    @api.get('/api/scans/{tid}')
    def task(tid:str):
        t=engine.task(tid)
        if not t:raise ValueError('任务不存在')
        return dict(task=t,groups=engine.groups(tid),errors=engine.rows('SELECT * FROM errors WHERE task=? LIMIT 500',(tid,)))
    @api.post('/api/scans/{tid}/cancel')
    def cancel(tid:str):
        e=engine.jobs.get(tid)
        if e:e.set()
        return dict(ok=bool(e))
    @api.get('/api/scans/{tid}/similar')
    def similar(tid:str,distance:int=6):
        if distance not in range(0,33):raise ValueError('距离须在0至32之间')
        return engine.similar(tid,distance)
    @api.get('/api/ai/activity')
    def ai_activity():
        return ai.activity()
    @api.get('/api/scans/{tid}/ai')
    def ai_status(tid:str):
        return ai.status(tid)
    @api.post('/api/scans/{tid}/ai/start')
    def ai_start(tid:str):
        return ai.start(tid)
    @api.post('/api/scans/{tid}/ai/cancel')
    def ai_cancel(tid:str):
        return ai.cancel(tid)
    @api.post('/api/scans/{tid}/ai/learning')
    def ai_learning(tid:str,settings:Learning):
        return ai.settings(tid,settings.enabled,settings.reset)
    @api.post('/api/scans/{tid}/ai/review')
    def ai_review(tid:str,payload:ImageLabel):
        engine.review(tid,payload.a,payload.b,payload.decision,ai=True)
        return ai.status(tid)
    @api.post('/api/scans/{tid}/ai/pair')
    def ai_pair(tid:str,payload:ImagePair):
        return ai.choose(tid,payload.a,payload.b)
    @api.get('/api/scans/{tid}/photos')
    def photos(tid:str):
        task=engine.task(tid)
        if not task or task['status']!='complete':return []
        files=engine.rows("""SELECT f.id,f.name,f.path,f.size,f.mtime FROM files f
            LEFT JOIN quarantine q ON q.id=f.id WHERE f.task=?
            AND (?=0 OR f.phash IS NOT NULL)
            AND NOT EXISTS (SELECT 1 FROM operations o WHERE o.file_id=f.id AND
                (o.state IN ('prepared','review') OR (o.kind='recycle' AND o.state='complete')))
            AND (q.state IS NULL OR (q.state='restored' AND (q.restored_path IS NULL OR q.restored_path=f.path)))
            ORDER BY f.path""",(tid,task['config'].get('mode')=='ai'))
        return [f for f in files if Path(f['name']).suffix.lower() in {'.jpg','.jpeg','.png','.gif','.bmp','.webp','.tif','.tiff'}]
    @api.post('/api/scans/{tid}/review')
    def review(tid:str,payload:dict):
        return engine.review(tid,payload.get('a',''),payload.get('b',''),payload.get('decision',''))
    @api.get('/api/images/{fid}')
    def image(fid:str,size:str='compare'):
        return image_response(engine,fid,size)

    @api.post('/api/history/clear')
    def clear_history(payload:dict):
        if payload.get('confirm')!='清空全部记录':raise ValueError('请确认清空全部记录')
        result = engine.clear_history()
        ai.clear()
        pages.index.cache_clear()
        finder.clear()
        storage.clear()
        return result

    @api.post('/api/plans')
    def plan(payload:dict):return engine.plan(payload.get('task',''),payload.get('selections',[]))
    @api.post('/api/plans/{pid}/execute')
    def execute(pid:str,payload:dict):
        if payload.get('confirm')!='移到回收站':raise ValueError('请确认移到回收站')
        return engine.run_plan(pid)
    @api.get('/api/bin')
    def bin_items():return engine.quarantine()
    @api.get('/api/bin/{qid}/image')
    def bin_image(qid:str,size:str='compare'):
        from .preview import bin_image_response
        return bin_image_response(engine,qid,size)
    @api.post('/api/bin/{qid}/restore')
    def restore(qid:str,payload:dict):
        if not payload.get('path'):raise ValueError('请刷新回收站后重新确认')
        return engine.restore_or_purge(qid,'restore',payload.get('rename'),expected_path=payload['path'])
    @api.post('/api/bin/{qid}/purge')
    def purge(qid:str,payload:dict):
        if not payload.get('path'):raise ValueError('请刷新回收站后重新确认')
        return engine.restore_or_purge(qid,'purge',expected_path=payload['path'],confirm=payload.get('confirm'))

    @api.get('/api/operations')
    def operations():return engine.operations()
    @api.get('/api/export')
    def export(task:str|None=None):
        return Response(engine.export_csv(task),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="fingerprint-report.csv"'})
    @api.post('/api/exit')
    def exit_app():
        if engine.work_lock.locked():raise ValueError('请等待当前操作结束，或先取消扫描')
        if exit_callback:__import__('threading').Timer(.5,exit_callback).start()
        return dict(ok=True)
    web=Path(web_dir)
    index=web/'index.html'
    if index.is_file():
        @api.get('/')
        def page():
            html=dress(index.read_text(encoding='utf-8'),saved_look(engine))
            return HTMLResponse(html,headers={'Cache-Control':'no-store'})
    if web.is_dir():api.mount('/',StaticFiles(directory=web,html=True),name='web')
    return api

