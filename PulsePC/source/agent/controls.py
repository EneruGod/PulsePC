"""Fixed commands for the interactive Windows desktop. Never accepts raw key codes or text."""
import ctypes as ct
from ctypes import wintypes as wt

MEDIA=1
DESKTOP=2
MEDIA_KEYS={'+':0xAF,'-':0xAE,'u':0xAD,'t':0xB3,'n':0xB0,'p':0xB1}
SHORTCUTS={'a':(0x12,9),'d':(0x5B,0x44),'f':(0x5B,0x2C),
           'h':(0x5B,0x11,0x25),'k':(0x5B,0x11,0x27)}
NAMES={'+':'Громкость +','-':'Громкость −','u':'Звук','t':'Пуск / пауза','n':'Следующий трек','p':'Предыдущий трек',
       'a':'Смена окна','d':'Рабочий стол','f':'Снимок экрана','h':'Стол слева','k':'Стол справа','z':'Блокировка',
       'q':'Точка экрана','m':'Движение','g':'Перетаскивание','l':'Левая кнопка','b':'Двойной клик','j':'Правая кнопка','w':'Прокрутка'}

def permission(op,x,y):
    if op not in NAMES:return 0
    if op=='q':return DESKTOP if 0<=x<=10000 and 0<=y<=10000 else 0
    if op in ('m','g'):
        return DESKTOP if max(abs(x),abs(y))<=1024 and (x or y) else 0
    if op=='w':return DESKTOP if x==0 and 1<=abs(y)<=5 else 0
    if x or y:return 0
    return MEDIA if op in MEDIA_KEYS else DESKTOP

class Mouse(ct.Structure):
    _fields_=[('dx',wt.LONG),('dy',wt.LONG),('data',wt.DWORD),('flags',wt.DWORD),('time',wt.DWORD),('extra',ct.c_size_t)]
class Key(ct.Structure):
    _fields_=[('vk',wt.WORD),('scan',wt.WORD),('flags',wt.DWORD),('time',wt.DWORD),('extra',ct.c_size_t)]
class Data(ct.Union):
    _fields_=[('mouse',Mouse),('key',Key)]
class Input(ct.Structure):
    _fields_=[('type',wt.DWORD),('data',Data)]

def mouse(flags,x=0,y=0,data=0):
    return Input(0,Data(mouse=Mouse(x,y,data&0xffffffff,flags,0,0)))
def key(vk,up=False):
    extended=vk in (0x25,0x27,0x2C,0x5B) or vk in MEDIA_KEYS.values()
    return Input(1,Data(key=Key(vk,0,int(extended)|(2 if up else 0),0,0)))

def events(op,x,y):
    if not permission(op,x,y):raise ValueError('Неверные параметры')
    if op in MEDIA_KEYS or op in SHORTCUTS:
        chord=(MEDIA_KEYS[op],) if op in MEDIA_KEYS else SHORTCUTS[op]
        return [key(v) for v in chord]+[key(v,True) for v in reversed(chord)]
    if op=='q':return [mouse(0x8001,round(x*65535/10000),round(y*65535/10000))]
    if op=='l':return [mouse(2),mouse(4)]
    if op=='b':return [mouse(2),mouse(4)]*2
    if op=='j':return [mouse(8),mouse(16)]
    if op=='w':return [mouse(0x800,data=120*y)]
    if op in ('g','m'):
        # A drag starts and ends in a single batch. A lost connection cannot leave it held.
        steps=min(24,1+max(abs(x),abs(y))//12)
        moves=[mouse(1,x*i//steps-x*(i-1)//steps,y*i//steps-y*(i-1)//steps) for i in range(1,steps+1)]
        return [mouse(2),*moves,mouse(4)] if op=='g' else moves
    raise ValueError('Неподдерживаемая команда')

def interactive():
    u=ct.windll.user32
    u.OpenInputDesktop.argtypes=(wt.DWORD,wt.BOOL,wt.DWORD)
    u.OpenInputDesktop.restype=wt.HANDLE
    u.CloseDesktop.argtypes=(wt.HANDLE,)
    u.GetUserObjectInformationW.argtypes=(wt.HANDLE,ct.c_int,ct.c_void_p,wt.DWORD,ct.POINTER(wt.DWORD))
    desktop=u.OpenInputDesktop(0,False,1)
    if not desktop:return False
    try:
        name=ct.create_unicode_buffer(256)
        size=wt.DWORD()
        return bool(u.GetUserObjectInformationW(desktop,2,name,ct.sizeof(name),ct.byref(size)) and name.value.lower()=='default')
    finally:u.CloseDesktop(desktop)

def execute(op,x,y):
    if not permission(op,x,y) or not interactive():raise PermissionError('Ввод недоступен')
    u=ct.windll.user32
    if op=='z':
        if not u.LockWorkStation():raise OSError('Windows не заблокирована')
        return
    if any(u.GetAsyncKeyState(v)&0x8000 for v in (1,2,0x10,0x11,0x12,0x5B,0x5C)):
        raise PermissionError('Локальные клавиши заняты')
    items=events(op,x,y)
    arr=(Input*len(items))(*items)
    sent=u.SendInput(len(arr),arr,ct.sizeof(Input))
    if sent!=len(arr):
        if sent:
            releases=[i for i in items[sent:] if (i.type==1 and i.data.key.flags&2) or (i.type==0 and i.data.mouse.flags in (4,16))]
            if releases:u.SendInput(len(releases),(Input*len(releases))(*releases),ct.sizeof(Input))
        raise OSError('Windows не приняла ввод')

