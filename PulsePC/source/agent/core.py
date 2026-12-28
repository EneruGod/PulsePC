"""Pulse PC. Local protocol, WP2A personalisation and operation state."""
import base64, hashlib, hmac, math, re, secrets, struct, threading, time, zlib
from pathlib import Path
from controls import permission,NAMES,MEDIA,DESKTOP

PORT=17452
SITE_PORT=8443
MARK=b'PULSEPC_CFG_001\0'
TTL=20
DELAY=30
def origin(name):
    name=name.lower().rstrip('.')
    if not re.fullmatch(r'(?:[a-z0-9][a-z0-9-]{0,62}\.){2,}ts\.net',name):
        raise ValueError('Нужно DNS-имя Tailscale вида pc.tail123.ts.net')
    url=f'https://{name}:{SITE_PORT}'
    if len(url)+2>118:raise ValueError('Слишком длинное имя компьютера в Tailscale')
    return url

def personalize(site,key):
    url=(site+'/v').encode('ascii')
    if len(url)>118 or len(key)!=32 or not any(key):raise ValueError('Неверные параметры')
    data=bytearray(Path(__file__).with_name('watch.tpl').read_bytes())
    size,count,crc,hcrc=struct.unpack_from('<I4xIII',data,36)
    if (data[:8]!=b'WP2A\x01\0\0\x01' or len(data)!=64+size+4*count or
        zlib.crc32(data[64:])!=crc or zlib.crc32(data[:52])!=hcrc or data.count(MARK)!=1):
        raise ValueError('Повреждён шаблон часов')
    offset=data.index(MARK)+len(MARK)
    if offset+152>size+64 or any(data[offset:offset+152]):raise ValueError('Ошибка шаблона')
    data[offset:offset+152]=key+url.ljust(120,b'\0')
    struct.pack_into('<I',data,48,zlib.crc32(data[64:]))
    struct.pack_into('<I',data,52,zlib.crc32(data[:52]))
    return bytes(data)

def keys(folder):
    import win32crypt
    folder.mkdir(exist_ok=True,parents=True)
    file=folder/'keys.dpapi'
    if file.exists():
        secret=win32crypt.CryptUnprotectData(file.read_bytes(),None,None,None,1)[1]
    else:
        secret=secrets.token_bytes(48)
        blob=win32crypt.CryptProtectData(secret,'Pulse PC',None,None,None,1)
        with file.open('xb') as f:f.write(blob)
    if len(secret)!=48:raise ValueError('Ключ повреждён')
    return secret[:32],base64.b32encode(secret[32:]).rstrip(b'=').decode()

def token(key,data):
    return hmac.digest(key,data,'sha256')[:16].hex().encode()

def select_sensors(root):
    # Prefer CPU package / AMD control reading and the discrete GPU core.
    # Multiple equivalent sensors and multiple drives: report the hottest.
    pick=[(-1,None) for _ in range(3)]
    def walk(node):
        if not isinstance(node,dict):return
        for child in node.get('Children') or []:walk(child)
        if str(node.get('Type','')).lower()!='temperature':return
        uid=str(node.get('SensorId','')).lower()
        kind=uid.strip('/').split('/')[0]
        label=str(node.get('Text','')).lower()
        raw=str(node.get('Value') or node.get('RawValue') or '')
        match=re.fullmatch(r'\s*([+-]?\d+(?:[.,]\d+)?)\s*°?\s*([cCfF]?)\s*',raw)
        if not match:return
        x=float(match[1].replace(',','.'))
        if match[2].lower()=='f':x=(x-32)*5/9
        if not math.isfinite(x) or not 0<=x<=125:return
        x=round(x)
        if 'cpu' in kind:
            if any(s in label for s in ('distance','tjmax','offset','graphics','igpu')):return
            index=0
            rank=5 if any(s in label for s in ('package','tctl','tdie','core max','пакет')) else 1
        elif 'gpu' in kind:
            if any(s in label for s in ('memory','vram','liquid','vrm','памят')):return
            index=1
            rank=(0 if 'intel' in kind else 4)+(1 if 'hot' in label or 'junction' in label else 2)
        elif any(s in kind for s in ('ssd','hdd','nvme','storage','disk','ata')):
            index=2;rank=1
        else:return
        if (rank,x)>pick[index]:pick[index]=(rank,x)
    walk(root)
    return tuple(x for rank,x in pick)

class State:
    def __init__(self,key,header,now=time.monotonic):
        self.key=key
        self.header=header
        self.now=now
        self.lock=threading.RLock()
        self.temps=(None,None,None)
        self.sample_time=-1e9
        self.last_seen=-1e9
        self.pair_until=0
        self.pair_path=None
        self.site=None
        self.funnel_site=None
        self.package=None
        self.live=False
        self.pending='-'
        self.deadline=0
        self.challenges={}
        self.motion_nonce=None
        self.motion_seq=0
        self.permissions=0
        self.executor=None
        self.last_action=''
        self.performance=(None,)*7
        self.perf_time=-1e9
        self.fps_path=None
        self.frames=None
        self.fps_note=''
        self.note='Проверочный режим. Команды не выключат ПК.'
        self.closed=False
    def enable(self,which,on):
        with self.lock:
            if which not in (MEDIA,DESKTOP):raise ValueError('Неизвестный режим')
            if on and not self.closed:self.permissions|=which
            else:self.permissions&=~which
            # During a countdown the only accepted command is cancel.
            if self.pending=='-':self.challenges.clear()
    def reset_controls(self):
        with self.lock:
            self.permissions=0
            if self.pending=='-':self.challenges.clear()
            self.last_action=''
    def access(self):
        return 0 if self.closed else self.permissions
    def metrics(self):
        return self.performance if 0<=self.now()-self.perf_time<=8 else (None,)*7
    def switch(self,public_site):
        with self.lock:
            if public_site and public_site!=self.site:
                raise ValueError('Сначала проверьте адрес ПК в частном режиме.')
            if self.pending!='-':raise ValueError('Сначала отмените таймер.')
            self.pair_path=None
            self.last_seen=-1e9
            self.set_live(False)
            self.reset_controls()
            self.funnel_site=public_site
    def configure(self,name):
        with self.lock:
            if self.closed:raise ValueError('Окно уже закрыто.')
            site=origin(name)
            if self.funnel_site and self.funnel_site!=site:
                raise ValueError('Адрес изменился. Отключите Funnel и повторите привязку.')
            package=personalize(site,self.key)
            if self.site and self.site!=site:
                self.set_live(False)
                self.reset_controls()
                self.last_seen=-1e9
            self.site=site
            self.package=package
            self.pair_path=None
    def pairing(self):
        with self.lock:
            if self.funnel_site:raise ValueError('Ссылка на привязку доступна только в частном режиме.')
            if not self.site:raise ValueError('Сначала подключите Tailscale')
            self.pair_path='/setup/'+secrets.token_urlsafe(24)
            self.pair_until=self.now()+300
            return self.site+self.pair_path
    def sample(self,temps):
        with self.lock:self.temps=temps;self.sample_time=self.now()
    def readings(self):
        return self.temps if 0<=self.now()-self.sample_time<=12 else (None,None,None)
    def cancel(self):
        with self.lock:
            self.pending='-'
            self.challenges.clear()
            self.note='Таймер отменён.'
    def close(self):
        with self.lock:
            self.cancel()
            self.reset_controls()
            self.closed=True
            self.pair_path=None
    def set_live(self,live):
        with self.lock:
            self.cancel()
            self.live=bool(live)
            self.note='Разрешены реальные команды питания.' if live else 'Проверочный режим. Компьютер останется включён.'
    def tick(self,execute):
        """Called only by the UI. Never run a delayed command after suspend/UI stall."""
        with self.lock:
            if self.pending=='-' or self.closed or self.now()<self.deadline:return
            op=self.pending
            self.cancel()
            if self.now()-self.deadline>2:
                self.note='Задержка таймера. Команда отменена.'
            elif not self.live:
                self.note='Тест пройден. ПК остался включён.'
            else:
                self.live=False
                try:
                    execute(op)
                    self.note='Команда передана Windows.'
                except Exception:
                    self.note='Windows не приняла команду. Проверьте права.'
    def remaining(self):
        return max(0,min(DELAY,math.ceil(self.deadline-self.now()))) if self.pending!='-' else 0
    def status(self,v2=False):
        now=self.now()
        self.challenges={k:v for k,v in self.challenges.items() if 0<=now-v[0]<TTL}
        if len(self.challenges)>=16:del self.challenges[next(iter(self.challenges))]
        nonce=secrets.token_hex(12).encode()
        self.challenges[nonce]=(now,v2)
        t=''.join('---' if n is None else f'{n:03d}' for n in self.readings())
        data=f"P1{t}{'L' if self.live else 'T'}{self.pending}{self.remaining():02d}".encode()+nonce
        if v2:
            self.motion_nonce=nonce
            self.motion_seq=0
            # 55 authenticated bytes, followed by a 32-byte ASCII tag.
            *loads,fps=self.metrics()
            pack=''.join('ff' if v is None else f'{min(254,max(0,int(v))):02x}' for v in loads)
            pack+=('fff' if fps is None else f'{min(4094,max(0,int(fps))):03x}')+f'{self.access():x}'
            data=b'P2'+data[2:]+pack.encode('ascii')
        return data+token(self.key,data)
    def _motion(self,body):
        # Under state.lock and only after checking the phone credential.
        if body[0:1] not in (b'M',b'P',b'T'):return 400,b''
        if not hmac.compare_digest(hmac.digest(self.key,body[:19],'sha256')[:16],body[19:]):return 403,b''
        raw,seq,x,y=struct.unpack('>12sHhh',body[1:19])
        nonce=raw.hex().encode()
        issued=self.challenges.get(nonce)
        if (nonce!=self.motion_nonce or not issued or not issued[1] or
                not 0<=self.now()-issued[0]<7 or seq<=self.motion_seq or self.pending!='-'):
            return 409,b''
        # A diagnostic measures the same compact round trip without requesting input.
        if body[:1]==b'T':
            if x or y:return 400,b''
            self.motion_seq=seq
            self.last_seen=self.now()
            return 204,b''
        op='q' if body[:1]==b'P' else 'm'
        if permission(op,x,y)!=DESKTOP:return 400,b''
        if not self.access()&DESKTOP or not self.executor:return 423,b''
        self.motion_seq=seq
        try:self.executor(op,x,y)
        except (OSError,ValueError):
            self.last_action='Windows отклонила движение'
            return 422,b''
        self.last_seen=self.now()
        self.last_action=NAMES[op]
        return 204,b''

    def request(self,method,auth,body,v2=False):
        with self.lock:
            if self.closed:return 503,b''
            if not hmac.compare_digest(auth.encode('utf8'),self.header.encode()):return 401,b''
            if method=='GET' and not body:
                self.last_seen=self.now()
                return 200,self.status(v2)
            if v2 and method=='POST' and len(body)==35:return self._motion(body)
            fmt=rb'[a-z+\-][0-9a-f]{64}' if v2 else rb'[src][0-9a-f]{56}'
            if method!='POST' or not re.fullmatch(fmt,body):return 400,b''
            if not hmac.compare_digest(token(self.key,body[:-32]),body[-32:]):return 403,b''
            issued=self.challenges.pop(body[1:25],None)
            if issued is None or issued[1]!=v2 or not 0<=self.now()-issued[0]<TTL:return 409,b''
            op=chr(body[0])
            self.last_seen=self.now()
            if v2:
                x,y=struct.unpack('>hh',bytes.fromhex(body[25:33].decode('ascii')))
                if op in 'src':
                    if x or y:return 400,b''
                else:
                    if op=='q':return 400,b''
                    flag=permission(op,x,y)
                    if not flag:return 400,b''
                    if self.pending!='-' or self.now()-issued[0]>=7:return 409,b''
                    if not self.access()&flag or not self.executor:return 423,b''
                    self.challenges.clear()
                    try:self.executor(op,x,y)
                    except (OSError,ValueError):
                        self.last_action='Windows отклонила команду'
                        return 422,b''
                    self.last_action=NAMES[op]
                    if op=='z':self.reset_controls()
                    return 200,self.status(True)
            if op=='c':
                if self.pending=='-':return 409,b''
                self.cancel()
            elif self.pending!='-':return 409,b''
            else:
                self.challenges.clear()
                self.pending=op
                self.deadline=self.now()+DELAY
                self.note='Запущен таймер с часов.'
            return 200,self.status(v2)

