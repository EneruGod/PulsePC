"""Fixed commands for the interactive Windows desktop. Never accepts raw key codes or text."""
import ctypes as ct
from ctypes import wintypes as wt

MEDIA=1
DESKTOP=2
APPS=4
MEDIA_KEYS={'+':0xAF,'-':0xAE,'u':0xAD,'t':0xB3,'n':0xB0,'p':0xB1}
SHORTCUTS={'a':(0x12,9),'d':(0x5B,0x44),'f':(0x5B,0x2C),
           'h':(0x5B,0x11,0x25),'k':(0x5B,0x11,0x27)}
NAMES={'+':'Громкость +','-':'Громкость −','u':'Звук','t':'Пуск / пауза','n':'Следующий трек','p':'Предыдущий трек',
       'a':'Смена окна','d':'Рабочий стол','f':'Снимок экрана','h':'Стол слева','k':'Стол справа','z':'Блокировка'}

def permission(op):
    if op not in NAMES:return 0
    return MEDIA if op in MEDIA_KEYS else DESKTOP

class Alignment(ct.Union):
    _fields_=[('size',ct.c_byte*32),('align',ct.c_size_t)]

class Key(ct.Structure):
    _fields_=[('vk',wt.WORD),('scan',wt.WORD),('flags',wt.DWORD),('time',wt.DWORD),('extra',ct.c_size_t)]
class Data(ct.Union):
    _fields_=[('alignment',Alignment),('key',Key)]
class Input(ct.Structure):
    _fields_=[('type',wt.DWORD),('data',Data)]

def key(vk,up=False):
    extended=vk in (0x25,0x27,0x2C,0x5B) or vk in MEDIA_KEYS.values()
    return Input(1,Data(key=Key(vk,0,int(extended)|(2 if up else 0),0,0)))

def events(op):
    if not permission(op):raise ValueError('Неверные параметры')
    if op in MEDIA_KEYS or op in SHORTCUTS:
        chord=(MEDIA_KEYS[op],) if op in MEDIA_KEYS else SHORTCUTS[op]
        return [key(v) for v in chord]+[key(v,True) for v in reversed(chord)]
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

def execute(op):
    if not permission(op) or not interactive():raise PermissionError('Ввод недоступен')
    u=ct.windll.user32
    if op=='z':
        if not u.LockWorkStation():raise OSError('Windows не заблокирована')
        return
    if any(u.GetAsyncKeyState(v)&0x8000 for v in (0x10,0x11,0x12,0x5B,0x5C)):
        raise PermissionError('Локальные клавиши заняты')
    items=events(op)
    arr=(Input*len(items))(*items)
    sent=u.SendInput(len(arr),arr,ct.sizeof(Input))
    if sent!=len(arr):
        if sent:
            releases=[i for i in items[sent:] if (i.type==1 and i.data.key.flags&2)]
            if releases:u.SendInput(len(releases),(Input*len(releases))(*releases),ct.sizeof(Input))
        raise OSError('Windows не приняла ввод')

