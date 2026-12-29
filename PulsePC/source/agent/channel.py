"""Pulse PC 3 wire format. Only an opaque challenge, a page and a slot cross the boundary."""
import hashlib,hmac,secrets,struct,subprocess
from nacl.bindings import crypto_aead_xchacha20poly1305_ietf_encrypt as encrypt
from nacl.bindings import crypto_aead_xchacha20poly1305_ietf_decrypt as decrypt
from nacl.exceptions import CryptoError
from controls import MEDIA,DESKTOP,APPS,permission,NAMES
from startup import write_atomic

HELLO=b'PulsePC3'
REQUEST=b'WatchPC3'
def derive(secret):
    if len(secret)!=16:raise ValueError('Код должен содержать 32 знака.')
    return hashlib.blake2b(secret,digest_size=32).digest()

def save_key(path,key):
    import win32crypt
    write_atomic(path,win32crypt.CryptProtectData(key,'Pulse PC E2E',None,None,None,1))

def load_key(path):
    import win32crypt
    if not path.exists():return None
    data=win32crypt.CryptUnprotectData(path.read_bytes(),None,None,None,1)[1]
    if len(data)!=32:raise ValueError('Некорректный ключ')
    return data

class Channel:
    def init_channel(self):
        self.channel_key=None
        self.sessions={}
        self.programs=()
        self.approved=None
        self.app_message=''
        self.app_failed=False
        self.launcher=None
        self.last_run=-1e9

    def change_key(self,key):
        with self.lock:
            if self.pending!='-' or self.closed:raise ValueError('Сначала отмените таймер.')
            if len(key)!=32:raise ValueError('Неверный ключ')
            self.reset_controls()
            self.set_live(False)
            self.sessions.clear()
            self.last_seen=-1e9
            self.channel_key=key

    def set_programs(self,items):
        from programs import validate
        with self.lock:
            validate(items)
            items=tuple(items)
            if self.approved is not None and self.programs!=items:
                self.enable(APPS,False)
                self.app_message='Список изменился. Снова разрешите запуск и отметьте нужные программы.'
            self.programs=items
            if self.pending=='-':self.challenges.clear()
            if not items:self.permissions &= ~APPS

    def approve_session(self,items):
        """Only reachable from the local desktop, never deserialized from a watch message."""
        with self.lock:
            items=tuple(items)
            if (self.closed or self.pending!='-' or not items or not self.channel_key or
                any(item not in self.programs for item in items)):
                raise ValueError('Проверьте список, подключение и таймер питания.')
            self.enable(APPS,True)
            self.approved=tuple(p for p in self.programs if p in items)

    def visible_programs(self):
        if not self.access()&APPS:return ()
        return self.programs if self.approved is None else self.approved

    def hello(self):
        # No telemetry or command in a bootstrap response.
        nonce=b'H'+secrets.token_bytes(23)
        if len(self.sessions)>=16:del self.sessions[next(iter(self.sessions))]
        self.sessions[nonce[1:16]]=0
        return nonce+encrypt(bytes(80),HELLO,nonce,self.channel_key)

    def reply(self,request,page,result):
        now=self.now()
        self.challenges={k:v for k,v in self.challenges.items() if 0<=now-v[0]<20}
        if len(self.challenges)>=16:del self.challenges[next(iter(self.challenges))]
        nonce=b'S'+secrets.token_bytes(23)
        challenge=secrets.token_bytes(12)
        items=self.visible_programs()
        page=min(page,max(0,(len(items)-1)//3))
        visible=items[3*page:3*page+3]
        self.challenges[challenge]=(now,page,visible)
        data=bytearray(80)
        data[:5]=bytes((3,self.access(),int(self.live),ord(self.pending),self.remaining()))
        *metrics,fps=self.metrics()
        data[5:14]=bytes(255 if v is None else min(254,max(0,int(v))) for v in (*self.readings(),*metrics))
        struct.pack_into('>H',data,14,65535 if fps is None else min(65534,max(0,int(fps))))
        data[16:28]=challenge
        data[28:30]=bytes((len(items),page))
        for i,item in enumerate(visible):
            data[30+16*i:46+16*i]=item.name.encode('cp1251').ljust(16,b'\0')
        data[78]=result
        return nonce+encrypt(bytes(data),request,nonce,self.channel_key)

    def apply_command(self,op,page,slot,value):
        if op=='v':return 0 if not slot and not any(value) else 1
        issued=self.challenges.pop(value,None)
        if not issued:return 2
        when,shown,items=issued
        elapsed=self.now()-when
        if not 0<=elapsed<(20 if op in 'src' else 7):return 2
        if op!='o' and slot:return 1
        if op=='c':
            if self.pending=='-':return 2
            self.cancel()
            return 0
        if self.pending!='-':return 2
        if op in ('s','r'):
            self.challenges.clear()
            self.pending=op
            self.deadline=self.now()+30
            self.note='Запущен таймер с часов.'
            return 0
        if op=='o':
            if not self.access()&APPS or not self.launcher:return 3
            if page!=shown or slot>=len(items) or items!=self.visible_programs()[page*3:page*3+3]:return 2
            if self.now()-self.last_run<1.5:return 5
            self.last_run=self.now()
            self.challenges.clear()
            item=items[slot]
            try:
                if self.approved is None:self.launcher(item)
                else:self.launcher(item,approved=self.approved)
            except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as err:
                from programs import launch_error
                self.app_failed=True
                self.app_message=self.last_action=item.name+' · '+launch_error(err)
                return 4
            self.app_failed=False
            self.app_message=self.last_action='Запуск · '+item.name
            return 0
        flag=permission(op)
        if not flag:return 1
        if not self.access()&flag or not self.executor:return 3
        self.challenges.clear()
        try:self.executor(op)
        except (OSError,ValueError):
            self.last_action='Windows отклонила команду'
            return 4
        self.last_action=NAMES[op]
        if op=='z':self.reset_controls()
        return 0

    def request(self,method,auth,body):
        with self.lock:
            if self.closed:return 503,b''
            if not hmac.compare_digest(auth.encode('utf8'),self.header.encode()):return 401,b''
            if not self.channel_key:return 428,b''
            if method=='GET' and not body:return 200,self.hello()
            if method!='POST' or len(body)!=56 or body[:1]!=b'W':return 400,b''
            nonce=body[:24]
            sid=nonce[1:16]
            seq=int.from_bytes(nonce[16:],'big')
            try:plain=decrypt(body[24:],REQUEST,nonce,self.channel_key)
            except CryptoError:return 403,b''
            if sid not in self.sessions or seq<=self.sessions[sid]:return 409,b''
            self.sessions[sid]=seq
            if plain[1]>=8 or plain[3]:return 400,b''
            self.last_seen=self.now()
            result=self.apply_command(chr(plain[0]),plain[1],plain[2],plain[4:])
            return 200,self.reply(nonce,plain[1],result)

