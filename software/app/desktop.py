"""Desktop lifecycle and native dialogs; no external browser is launched."""
import argparse
import ctypes
import hashlib
import json
import logging
import os
import secrets
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

from .look import THEMES, deep, saved_look

TITLE = '文件指纹 · 重复文件检测与清理'
# This ID must stay in sync with both shortcuts in packaging/setup.iss.
APP_USER_MODEL_ID = 'LiuShijie.FileFingerprint.Desktop'


def tint_title_bar(window, color):
    """Windows 11 paints the title bar in the color of the water. Older versions ignore it."""
    if os.name != 'nt':
        return
    try:
        handle = window.native.Handle.ToInt64()
        r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        attribute = ctypes.WinDLL('dwmapi').DwmSetWindowAttribute
        attribute.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32]
        for key, value in ((34, r | g << 8 | b << 16), (35, r | g << 8 | b << 16), (36, 0xFFFFFF)):
            attribute(handle, key, ctypes.byref(ctypes.c_uint32(value)), 4)
    except (AttributeError, OSError, ValueError):
        logging.warning('Title bar color not set', exc_info=True)


def set_taskbar_identity():
    """Let Explorer group the window and the installed shortcut together."""
    if os.name != 'nt':
        return
    try:
        set_id = ctypes.WinDLL('shell32').SetCurrentProcessExplicitAppUserModelID
        set_id.argtypes = [ctypes.c_wchar_p]
        set_id.restype = ctypes.c_long
        status = set_id(APP_USER_MODEL_ID)
        if status < 0:
            logging.warning('Taskbar identity not set: 0x%08X', status & 0xFFFFFFFF)
    except (AttributeError, OSError):
        logging.warning('Windows taskbar identity unavailable', exc_info=True)


def activate_existing(data):
    for _ in range(40):
        try:
            info=json.loads((data/'session.json').read_text(encoding='utf-8'))
            url,token=info['url'].split('#',1)
            req=urllib.request.Request(url+'api/activate',data=b'{}',headers={
                'Content-Type':'application/json','Cookie':'fp_session='+token,'X-Session':token})
            with urllib.request.urlopen(req,timeout=2):return True
        except (OSError,ValueError):time.sleep(.15)
    return False

class DesktopBridge:
    def __init__(self,engine):
        self._engine=engine
        self._window=None

    def _dialog(self,*args,**kwargs):
        # Windows common dialogs must run on the window's STA UI thread.
        from System import Action
        result={}
        def show():result['value']=self._window.create_file_dialog(*args,**kwargs)
        logging.info('Opening native file dialog')
        self._window.native.Invoke(Action(show))
        logging.info('Native file dialog closed')
        return result.get('value')

    def tint(self,theme,shown):
        if theme in THEMES and shown in ('light','dark'):tint_title_bar(self._window,deep(theme,shown))

    def pick_folder(self):
        import webview
        result=self._dialog(webview.FileDialog.FOLDER)
        return {'path':str(result[0]) if result else ''}

    def export_report(self,task=None):
        import webview
        from datetime import datetime
        result=self._dialog(webview.FileDialog.SAVE,
                    save_filename='文件指纹报告_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.csv',
                    file_types=('CSV 文件 (*.csv)',))
        if not result:return {'cancelled':True}
        target=Path(result[0])
        if target.suffix.lower()!='.csv':return {'error':'请使用.csv扩展名保存报告'}
        try:
            with target.open('xb') as f:f.write(self._engine.export_csv(task))
            return {'path':str(target)}
        except FileExistsError:return {'error':'该文件名已存在，请使用新的报告名称'}
        except OSError as e:return {'error':str(e)}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--headless',action='store_true',help='仅供自动测试使用')
    parser.add_argument('--no-browser',action='store_true',help=argparse.SUPPRESS)
    parser.add_argument('--data-dir')
    parser.add_argument('--port',type=int,default=0)
    parser.add_argument('--debug-port',type=int,default=0,help=argparse.SUPPRESS)
    args=parser.parse_args()
    headless=args.headless or args.no_browser
    data=Path(args.data_dir or Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'FileFingerprint').resolve()
    data.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(filename=data/'application.log',encoding='utf-8',level=logging.INFO)
    if not headless:
        set_taskbar_identity()
    mutex=None;server=None;worker=None;owned_session=False
    if os.name=='nt':
        k=ctypes.WinDLL('kernel32',use_last_error=True)
        k.CreateMutexW.restype=ctypes.c_void_p
        mutex=k.CreateMutexW(None,False,'Local\\FileFingerprint-'+hashlib.sha256(str(data).encode()).hexdigest()[:20])
        if ctypes.get_last_error()==183:
            if not activate_existing(data):ctypes.windll.user32.MessageBoxW(None,'已有实例正在启动或退出，请稍后再试。','文件指纹',0x40)
            k.CloseHandle(ctypes.c_void_p(mutex));return
    try:
        import uvicorn
        from .server import create_app
        base=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parents[1]))
        assets=base/'web' if getattr(sys,'frozen',False) else base/'frontend/dist'
        token=secrets.token_urlsafe(32)
        sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        sock.bind(('127.0.0.1',args.port));sock.listen(128)
        port=sock.getsockname()[1]
        holder={}
        def activate():
            window=holder.get('window')
            if window:window.restore();window.show()
            return window is not None
        def stop():
            window=holder.get('window')
            if window:window.destroy()
            elif server:server.should_exit=True
        api=create_app(data,assets,token,stop,activate,desktop=not headless)
        engine=api.state.engine
        # On Python 3.12 a connection reset by the browser can stay on the books forever.
        # Without a limit the process would then linger after its window is gone.
        server=uvicorn.Server(uvicorn.Config(api,host='127.0.0.1',port=port,log_config=None,access_log=False,
                                             timeout_graceful_shutdown=5))
        url=f'http://127.0.0.1:{port}/#'+token
        (data/'session.json').write_text(json.dumps(dict(url=url,pid=os.getpid(),desktop=not headless)),encoding='utf-8')
        owned_session=True
        if headless:server.run(sockets=[sock]);return
        import webview
        bridge=DesktopBridge(engine)
        webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER']=False
        webview.settings['ALLOW_FILE_URLS']=False
        webview.settings['ALLOW_DOWNLOADS']=False
        if args.debug_port:webview.settings['REMOTE_DEBUGGING_PORT']=args.debug_port
        worker=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=False);worker.start()
        for _ in range(300):
            if server.started:break
            if not worker.is_alive():raise RuntimeError('本机服务未能启动')
            time.sleep(.05)
        else:raise RuntimeError('本机服务启动超时')
        width,height=1320,900
        if os.name=='nt':
            from ctypes import wintypes
            area=wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(48,0,ctypes.byref(area),0):
                width=min(width,max(720,area.right-area.left-48))
                height=min(height,max(510,area.bottom-area.top-40))
        look=saved_look(engine)
        color=deep(look['theme'],look['shown'])
        window=webview.create_window(TITLE,url=url,js_api=bridge,width=width,height=height,
                         min_size=(720,510),text_select=True,background_color=color)
        bridge._window=window;holder['window']=window
        window.events.before_show+=lambda:tint_title_bar(window,color)
        def on_drop(event):
            paths = [item.get('pywebviewFullPath') for item in event.get('dataTransfer',{}).get('files', [])]
            window.evaluate_js("window.dispatchEvent(new CustomEvent('fp-folders',{detail:"+json.dumps(paths)+"}))")
        def enable_drop():
            from webview.dom import DOMEventHandler
            window.dom.document.on('drop',DOMEventHandler(on_drop,prevent_default=True))
        window.events.loaded+=enable_drop
        def closing():
            if engine.work_lock.locked():
                ai=api.state.ai
                ai_task=ai.activity()['task']
                if ai_task:
                    if not window.create_confirmation_dialog('AI 识别尚未结束','退出将取消本次 AI 识别，是否继续退出？'):return False
                    ai.cancel(ai_task)
                    if not engine.work_lock.acquire(timeout=10):return False
                    engine.work_lock.release()
                elif engine.jobs:
                    if not window.create_confirmation_dialog('扫描尚未结束','退出将取消当前扫描，是否继续退出？'):return False
                    for job in list(engine.jobs.values()):job.set()
                    if not engine.work_lock.acquire(timeout=10):return False
                    engine.work_lock.release()
                else:
                    ctypes.windll.user32.MessageBoxW(None,'正在处理文件，请等待操作结束后关闭。','文件指纹',0x40)
                    return False
            return True
        window.events.closing+=closing
        window.events.closed+=lambda:setattr(server,'should_exit',True)
        icon=base/'app.ico' if getattr(sys,'frozen',False) else base/'packaging/app.ico'
        webview.start(gui='edgechromium',debug=False,private_mode=True,
                      storage_path=str(data/'webview'),icon=str(icon))
    except Exception:
        logging.exception('启动失败')
        if os.name=='nt':ctypes.windll.user32.MessageBoxW(None,
                '软件窗口启动失败。请确认Microsoft Edge WebView2运行时可用。\n详细信息：'+str(data/'application.log'),'文件指纹',0x10)
        raise
    finally:
        if server:server.should_exit=True
        if worker:worker.join()
        if owned_session:
            try:(data/'session.json').unlink(missing_ok=True)
            except OSError:pass
        if mutex:ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(mutex))
