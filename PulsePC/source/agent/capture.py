"""User-selected DirectX counter. Only PID, an ephemeral channel name and numbers cross the boundary."""
import os,mmap,time,uuid,struct,hashlib,subprocess
from pathlib import Path
import psutil
import win32gui,win32event,win32process,win32con
from win32com.shell import shell,shellcon
from frames_hash import EXPECTED

HONKAI={'starrail.exe','bh3.exe','honkaiimpact3rd.exe'}
LAUNCHERS={'hyp.exe','hoyoplay.exe','launcher.exe'}
HELPER=Path(__file__).with_name('PulseFrames.exe')

def verified():
    try:return HELPER.is_file() and hashlib.sha256(HELPER.read_bytes()).hexdigest()==EXPECTED
    except OSError:return False

def self_test():
    if not verified():raise RuntimeError('PulseFrames integrity check failed')
    subprocess.run([str(HELPER),'--self-test'],check=True,timeout=12,creationflags=subprocess.CREATE_NO_WINDOW)

def windows():
    apps={}
    def remember(pid,only_user=False):
        try:
            if pid==os.getpid() or pid in apps:return
            p=psutil.Process(pid)
            if only_user and p.username()!=owner:return
            name=p.name()
            if name.lower() in LAUNCHERS or name.lower() in ('explorer.exe','shellexperiencehost.exe','pulsepc.exe','dwm.exe'):return
            apps[pid]=(name,pid,p.create_time())
        except (psutil.Error,OSError,win32gui.error):pass
    def add(hwnd,_):
        try:
            if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd):
                remember(win32process.GetWindowThreadProcessId(hwnd)[1])
        except (OSError,win32gui.error):pass
        return True
    try:win32gui.EnumWindows(add,None)
    except (OSError,win32gui.error):pass
    if not apps:
        owner=psutil.Process().username()
        for pid in psutil.pids():remember(pid,True)
    for proc in psutil.process_iter(['pid','name']):
        if (proc.info.get('name') or '').lower() in HONKAI:remember(proc.pid)
    return sorted(apps.values(),key=lambda x:(x[0].lower() not in HONKAI,x[0].lower()))


def explanation(code):
    return {
        0:'Измерение завершено.',
        5:'Windows не дала доступ к ETW. Откройте «FPS · игра» и выберите запрос прав только для PulseFrames.',
        13:'Не удалось открыть сеанс счётчика. Проверьте .NET Framework 4.8 и системный журнал Windows.',
        87:'Windows не приняла параметры ETW или игра уже закрылась.',
        183:'Сеанс уже занят. Повторите запуск.',
        1168:'Игра больше не запущена. Выберите её заново.',
        1450:'Windows исчерпала доступные сеансы ETW.',
        995:'Поток кадров остановлен Windows.',
    }.get(code,'Не удалось начать измерение. Можно подключить обновляемый CSV.')

class Capture:
    def __init__(self,game,elevated=False):
        self.name,pid,started=game
        self.elevated=elevated
        if not verified():raise ValueError('Счётчик повреждён. Распакуйте официальную сборку заново.')
        if self.name.lower() in LAUNCHERS:raise ValueError('Выберите процесс самой игры.')
        try:
            if psutil.Process(pid).create_time()!=started:raise ValueError('Выберите игру заново.')
        except psutil.Error:raise ValueError('Игра уже закрыта. Выберите её заново.')
        channel=uuid.uuid4().hex
        self.mem=mmap.mmap(-1,32,tagname='Local\\PulseFrames-'+channel)
        try:
            self.beat=1
            struct.pack_into('<i',self.mem,0,self.beat)
            launch=shell.ShellExecuteEx(fMask=shellcon.SEE_MASK_NOCLOSEPROCESS|0x400,
                lpVerb='runas' if elevated else 'open',lpFile=str(HELPER),
                lpParameters=str(int(pid))+' '+channel,lpDirectory=str(HELPER.parent),nShow=win32con.SW_HIDE)
            self.handle=launch['hProcess']
            self.began=time.monotonic()
        except Exception:
            self.mem.close()
            raise

    def result(self):
        if win32event.WaitForSingleObject(self.handle,0)!=win32event.WAIT_OBJECT_0:return None
        return win32process.GetExitCodeProcess(self.handle)

    def sample(self):
        self.beat=self.beat%1000000000+1
        struct.pack_into('<i',self.mem,0,self.beat)
        rate,ready,echo=struct.unpack_from('<iii',self.mem,4)
        if not ready:return None,'запуск счётчика DirectX…'
        if not 0<=(self.beat-echo)%1000000000<=4:return None,'жду ответа счётчика'
        if 0<rate<4095:return rate,'идёт измерение DirectX'
        if time.monotonic()-self.began>8:return None,'нет событий DirectX. Вернитесь в игру и проверьте выбранный процесс.'
        return None,'жду кадры игры'
    def close(self):
        if not self.mem.closed:
            struct.pack_into('<i',self.mem,0,0)
            self.mem.close()
            self.handle.Close()
