"""Local allowlist. No program name, command line or path is accepted from a remote peer."""
from dataclasses import dataclass,asdict
from pathlib import Path
import ctypes, hashlib, json, os, re, subprocess, sys, threading, winreg
from contextlib import contextmanager
import win32api,win32file,win32con,win32security,pywintypes
from controls import interactive
from startup import write_atomic

LIMIT=24
VALID=re.compile(r'[A-Za-zА-Яа-я0-9 ._()+-]{1,16}\Z')

def suggested(path):
    name=Path(path).stem.replace('ё','е').replace('Ё','Е')
    return ''.join(c for c in name if VALID.fullmatch(c))[:16].strip() or 'Программа'

def check_file(path):
    p=Path(path)
    if not p.is_absolute() or len(p.drive)!=2 or p.suffix.lower()!='.exe' or ':' in str(p)[2:]:
        raise ValueError('Выберите локальный файл .exe.')
    if ctypes.windll.kernel32.GetDriveTypeW(p.anchor)!=3:
        raise ValueError('Программа должна находиться на локальном диске.')
    real=p.resolve(strict=True)
    if not real.is_file() or real.suffix.lower()!='.exe' or len(real.drive)!=2 or ctypes.windll.kernel32.GetDriveTypeW(real.anchor)!=3:
        raise ValueError('Программа недоступна на локальном диске.')
    return real

def digest(p):
    with p.open('rb') as f:
        if f.read(2)!=b'MZ':raise ValueError('Файл не является приложением Windows.')
        f.seek(0)
        return hashlib.file_digest(f,'sha256').hexdigest()

@dataclass(frozen=True)
class Program:
    name:str
    path:str
    digest:str

def validate(items):
    if len(items)>LIMIT:raise ValueError('В списке уже 24 программы.')
    names=set()
    files=set()
    for item in items:
        if not VALID.fullmatch(item.name) or item.name!=item.name.strip() or not item.name.strip():
            raise ValueError('Название до 16 символов. Подойдут русские и английские буквы, цифры и пробел.')
        if item.name.casefold() in names or item.path.casefold() in files:
            raise ValueError('Это имя или приложение уже есть в списке.')
        names.add(item.name.casefold());files.add(item.path.casefold())
        if not re.fullmatch('[0-9a-f]{64}',item.digest):raise ValueError('Неверные данные программы.')

def inspect_program(path,name):
    p=check_file(path)
    item=Program(name.strip(),str(p),digest(p))
    validate([item])
    return item

def store(path,items):
    import win32crypt
    validate(items)
    raw=json.dumps([asdict(p) for p in items],ensure_ascii=False).encode()
    write_atomic(path,win32crypt.CryptProtectData(raw,'Pulse PC apps',None,None,None,1))

def load(path):
    import win32crypt
    if not path.exists():return ()
    if path.stat().st_size>256000:raise ValueError('Повреждён список программ.')
    data=win32crypt.CryptUnprotectData(path.read_bytes(),None,None,None,1)[1]
    result=tuple(Program(**row) for row in json.loads(data))
    validate(result)
    return result

STANDARD='standard'
FULL_DESKTOP='full-desktop'
ELEVATED='elevated'
_launch_lock=threading.Lock()

def desktop_mode():
    """Distinguish a normal user, a full administrator desktop and a separately elevated process."""
    if not ctypes.windll.shell32.IsUserAnAdmin():return STANDARD
    try:
        token=win32security.OpenProcessToken(win32api.GetCurrentProcess(),win32con.TOKEN_QUERY)
        try:
            if win32security.GetTokenInformation(token,win32security.TokenElevationType)!=1:
                return ELEVATED
        finally:token.Close()
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
            r'SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System') as policy:
            value,kind=winreg.QueryValueEx(policy,'EnableLUA')
        if kind==winreg.REG_DWORD and value==0:return FULL_DESKTOP
    except (OSError,pywintypes.error):
        pass
    return ELEVATED

def launch_error(exc):
    code=getattr(exc,'winerror',None)
    if code:
        why={2:'Файл удалён или обновлён. Добавьте его заново.',
             3:'Путь изменился. Добавьте файл заново.',
             5:'Windows отказала в доступе. Проверьте права на файл и журнал защиты Windows.',
             32:'Файл занят или обновляется. Повторите позже.',
             193:'Windows не распознала приложение. Выберите другой .exe.',
             216:'Эта версия приложения несовместима с Windows.',
             577:'Windows отклонила подпись файла.',
             740:'Windows требует подтверждения на ПК. Выберите программу и нажмите «Открыть на ПК» или добавьте её лаунчер.',
             1223:'Запуск отменён на ПК.'}.get(code)
        return f'Windows {code} · '+(why or ctypes.FormatError(code).strip())
    return str(exc) or 'Windows не приняла запрос на запуск.'

@contextmanager
def external_process():
    # Do not let an external program load DLLs from the PyInstaller unpack directory.
    with _launch_lock:
        if not getattr(sys,'frozen',False):
            yield
            return
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        setter=kernel.SetDllDirectoryW
        setter.argtypes=[ctypes.c_wchar_p];setter.restype=ctypes.c_int
        old=ctypes.create_unicode_buffer(32768)
        size=kernel.GetDllDirectoryW(len(old),old)
        if size>=len(old):raise OSError('Слишком длинный системный путь.')
        if not setter(None):raise ctypes.WinError(ctypes.get_last_error())
        try:yield
        finally:
            if not setter(old.value or None):raise ctypes.WinError(ctypes.get_last_error())

def _check_session(item,approved,local):
    if not interactive():raise PermissionError('Сеанс заблокирован. Разблокируйте ПК.')
    mode=desktop_mode()
    if mode==ELEVATED:
        raise PermissionError('Закройте Pulse PC и откройте его без повышения прав.')
    if mode==FULL_DESKTOP and not local and item not in approved:
        raise PermissionError('Для этого рабочего стола подтвердите программу в списке на ПК.')

def start(item,*,approved=()):
    """Watch path. No arguments, shell operations or requests for elevation."""
    return _launch(item,approved,False)

def open_here(item):
    """Local UI only, after the user confirms the displayed file on the desktop."""
    return _launch(item,(),True)

def _launch(item,approved,local):
    _check_session(item,approved,local)
    exe=check_file(item.path)
    if str(exe)!=item.path:
        raise PermissionError('Файл изменился. Добавьте приложение заново.')
    # Keep a read-only sharing handle until CreateProcess has opened the checked file.
    try:
        handle=win32file.CreateFile(str(exe),win32con.GENERIC_READ,win32con.FILE_SHARE_READ,
            None,win32con.OPEN_EXISTING,win32con.FILE_ATTRIBUTE_NORMAL,None)
    except pywintypes.error as e:
        raise ctypes.WinError(e.winerror) from e
    try:
        if digest(exe)!=item.digest:
            raise PermissionError('Файл изменился. Добавьте приложение заново.')
        with external_process():
            _check_session(item,approved,local)
            try:
                subprocess.Popen([str(exe)],executable=str(exe),shell=False,cwd=str(exe.parent),close_fds=True)
            except OSError as err:
                if not local or getattr(err,'winerror',None)!=740:raise
                _check_session(item,approved,True)
                os.startfile(str(exe),'open',cwd=str(exe.parent))
    finally:handle.Close()

