"""Opt-in startup for the current Windows user. No background service or admin task."""
import hashlib
import hmac
import os
from pathlib import Path
import tempfile
import uuid

LABEL='Pulse PC • CMF Watch Pro 2'
ARG='--autostart'

def shell_link():
    import pythoncom
    from win32com.shell import shell
    return pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None,
        pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)

def get_startup():
    from win32com.shell import shell,shellcon
    return Path(shell.SHGetFolderPath(0,shellcon.CSIDL_STARTUP,None,0))

def write_atomic(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        temp=Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except Exception:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:os.replace(temp,path)
    finally:temp.unlink(missing_ok=True)

def signature(state,site):
    context=b'PulsePC:allow-power:v2\0'+state.header.encode('ascii')+b'\0'+site.encode('ascii')+b'\0'+(state.channel_key or b'')
    if state.funnel_site:context+=b'\0funnel'
    return hmac.digest(state.key,context,'sha256').hex().encode('ascii')

def mode_signature(state,site):
    context=b'PulsePC:allow-funnel:v1\0'+state.header.encode('ascii')+b'\0'+site.encode('ascii')
    return hmac.digest(state.key,context,'sha256').hex().encode('ascii')

class Startup:
    def __init__(self,home=None,folder=None):
        self.home=Path(home) if home else Path(os.environ['LOCALAPPDATA'])/'PulsePC'
        self.folder=Path(folder) if folder else get_startup()
        if not self.folder.is_absolute():raise ValueError('Не найдена папка автозагрузки')
        self.link=self.folder/'Pulse PC.lnk'
        self.grant=self.home/'remember-power.dat'
        self.mode=self.home/'funnel.dat'
        self.target=self.home/'app-2.0-stable'/'PulsePC.exe'
        self.previous=self.home/'app-2.0-beta5.1'/'PulsePC.exe'

    def registered(self,target=None):
        if not self.link.is_file():return False
        import pythoncom
        link=shell_link()
        link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(self.link),0)
        return (link.GetDescription()==LABEL and link.GetArguments()==ARG and
                Path(link.GetPath(4)[0])==(target or self.target))

    def owned(self):
        return self.registered() or self.registered(self.previous) or any(
            self.registered(self.home/v/'PulsePC.exe') for v in ('app-1.2','app-1.3','app-2.0','app-2.0-beta2','app-2.0-beta3','app-2.0-beta4','app-2.0-beta5'))

    def enabled(self):
        return self.registered() and self.target.is_file()

    def install(self,exe):
        import pythoncom
        if self.link.exists() and not self.owned():
            raise FileExistsError('Ярлык с таким именем уже занят другой программой.')
        exe=Path(exe).resolve(strict=True)
        if exe.name.lower()!='pulsepc.exe' or not exe.is_file():
            raise ValueError('Запустите PulsePC.exe из распакованного архива.')
        self.forget()
        if exe!=self.target:
            content=exe.read_bytes()
            if content[:2]!=b'MZ':raise ValueError('Не удалось проверить файл PulsePC.exe.')
            write_atomic(self.target,content)
            if self.target.read_bytes()!=content:raise OSError('Ошибка проверки копии Pulse PC.')
            for rel in ('START.html','guide/main.png','guide/confirm.png','guide/count.png','guide/perf.png','guide/menu.png','guide/media.png','guide/windows.png','guide/apps.png','guide/pair.png','guide/launch.png'):
                src=exe.parent/rel
                if src.is_file():write_atomic(self.target.parent/rel,src.read_bytes())
        self.folder.mkdir(exist_ok=True,parents=True)
        # Only the completed shortcut gets the .lnk extension in the Startup directory.
        tmp=self.folder/('PulsePC-'+uuid.uuid4().hex+'.tmp')
        link=shell_link()
        link.SetPath(str(self.target))
        link.SetArguments(ARG)
        link.SetWorkingDirectory(str(self.target.parent))
        link.SetDescription(LABEL)
        link.SetIconLocation(str(self.target),0)
        try:
            link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(tmp),0)
            if self.link.exists() and not self.owned():raise FileExistsError('Ярлык уже занят.')
            os.replace(tmp,self.link)
        finally:tmp.unlink(missing_ok=True)
        if not self.enabled():raise OSError('Не получилось проверить ярлык автозапуска.')

    def disable(self):
        self.forget()
        if self.link.exists():
            if not self.owned():raise ValueError('Ярлык принадлежит другой программе.')
            self.link.unlink()

    def set_funnel(self,state,enabled):
        with state.lock:
            if state.closed or state.pending!='-':raise ValueError('Сначала отмените таймер.')
            if enabled and not state.site:raise ValueError('Сначала подключитесь к Tailscale на ПК.')
            self.forget()
            if enabled:
                site=state.site
                write_atomic(self.mode,site.encode('ascii')+b'\n'+mode_signature(state,site))
                if self.funnel_site(state)!=site:raise OSError('Не удалось сохранить выбор Funnel.')
            else:self.mode.unlink(missing_ok=True)
            state.switch(state.site if enabled else None)

    def funnel_site(self,state):
        try:
            if self.mode.stat().st_size>200:return None
            site,proof=self.mode.read_bytes().split(b'\n')
            site=site.decode('ascii')
            if hmac.compare_digest(proof,mode_signature(state,site)):return site
        except (ValueError,OSError):pass
        return None

    def remember(self,state):
        if not state.channel_key or not self.enabled() or not state.site or state.closed or (state.funnel_site and state.funnel_site!=state.site):
            raise ValueError('Сначала включите автозапуск и подключите Tailscale.')
        write_atomic(self.grant,signature(state,state.site))
        if not self.allowed(state):raise OSError('Не удалось проверить разрешение.')

    def allowed(self,state):
        try:
            if not state.channel_key or not state.site or state.closed or not self.enabled():return False
            if self.grant.stat().st_size!=64:return False
            return hmac.compare_digest(self.grant.read_bytes(),signature(state,state.site))
        except Exception:return False

    def forget(self):
        self.grant.unlink(missing_ok=True)

class Reconnect:
    """Every attempt runs in the UI event loop. There is only one foreground Serve process."""
    def __init__(self):
        self.due=None
        self.failures=0

    def ready(self):
        self.failures=0
        self.due=None

    def failed(self,now):
        delay=min(60,3*2**min(5,self.failures))
        self.failures+=1
        self.due=now+delay
        return delay

    def take(self,now):
        if self.due is None or now<self.due:return False
        self.due=None
        return True

