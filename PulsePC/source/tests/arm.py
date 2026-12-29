"""Run the actual relocated Thumb binary against the FMC API and the PC handler."""
from pathlib import Path
import os,sys,struct,re,io,unittest
from pathlib import Path
src=Path(__file__).resolve().parents[1]
sdk=Path(os.environ['WP2_SDK'])
sys.path[:0]=[str(src/'agent'),str(sdk/'src')]
from wp2apps import package
from core import State
from channel import derive
from controls import MEDIA,DESKTOP,APPS
from programs import Program
CODE=bytes(range(16))
KEY=derive(CODE)
STORED=struct.pack("<II",0x33505045,0)+KEY
from server import Handler
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_CODE
from unicorn.arm_const import *
from PIL import Image,ImageDraw

font=(sdk/'fw/wp2-core/src/font8x8.rs').read_text(encoding='utf8')
glyphs=[]
for row in font.splitlines():
    nums=re.findall(r'0x([a-fA-F0-9]{2})\b',row.split('//')[0])
    if len(nums)==8:glyphs.append([int(x,16) for x in nums])
assert len(glyphs)==161,len(glyphs)
BASE,API,TRAP,STACK=0x38101000,0x20000000,0x10000000,0x20100000
REGS=(UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)

class MemorySocket:
    def __init__(self,inp):
        self.input=io.BytesIO(inp)
        self.output=io.BytesIO()
    def settimeout(self,t):pass
    def sendall(self,b):self.output.write(b)
    def makefile(self,*a):return self.input

def http(state,path='/e',method='GET',auth='',body=b''):
    req=f'{method} {path} HTTP/1.1\r\nHost: test.host\r\nX-Pulse-Key: {auth}\r\nContent-Length: {len(body)}\r\n\r\n'.encode()+body
    sock=MemorySocket(req)
    Handler(sock,('127.0.0.1',8888),type('FakeServer',(),{'state':state}))
    headers,data=sock.output.getvalue().split(b'\r\n\r\n',1)
    return int(headers.split()[1]),data

class Watch:
    def __init__(self,long=False,minor=3,storage=STORED,save_error=False):
        self.storage=storage;self.save_error=save_error;self.saves=0
        self.now=200
        self.state=State(bytes(range(32)),'phone-key',lambda:self.now/1000)
        self.state.configure(('pc' if not long else 'longhostname'*4)+'.tail123.ts.net.')
        self.state.change_key(KEY)
        self.state.sample((52,68,39))
        pkg=package.parse(self.state.package)
        assert package.models(pkg.image)==['wp2']
        self.uc=u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
        image=bytearray(pkg.image)
        for offset in pkg.relocs:
            value=struct.unpack_from('<I',image,offset)[0]
            assert value<len(image)
            struct.pack_into('<I',image,offset,BASE+value)
        for addr,size in ((BASE,131072),(API,4096),(TRAP,4096),(STACK,8192)):u.mem_map(addr,size)
        u.mem_write(BASE,bytes(image));u.mem_write(STACK,b'\xA5'*8192)
        self.owns_back=False
        u.mem_write(API,struct.pack('<4H16I',1,minor,466,466,*(TRAP+1+i*4 for i in range(16))))
        u.mem_write(TRAP,b'\x70\x47\x00\xbf'*16)
        u.reg_write(UC_ARM_REG_SP,STACK+8192)
        u.reg_write(UC_ARM_REG_LR,TRAP+37)
        u.reg_write(UC_ARM_REG_R0,API)
        u.hook_add(UC_HOOK_CODE,self.trap,begin=TRAP,end=TRAP+64)
        self.pc=BASE+pkg.entry
        self.queue=[];self.inbox=[];self.posts=[];self.reply=True;self.auth='phone-key'
        self.frames=0;self.extra=b'';self.labels=[];self.used=0;self.stopped=False
        self.screen=Image.new("RGB",(466,466))
        self.draw=ImageDraw.Draw(self.screen)
        self.run()
    def service(self,b):
        assert b[:3]==b'R1Q' and len(b)<=128
        if not self.reply:return
        if b[4]==1:
            self.inbox.append(b'R1A'+b[3:4]+bytes((0,0,1,0x40,0x41)))
            return
        method='GET';body=b''
        if b[4]==0x40:url=b[5:]
        else:
            assert b[4]==0x41
            if b[5]==0:self.extra=b''
            self.extra+=b[7:]
            if b[5]+1<b[6]:return
            arg=self.extra
            assert arg[0]==1
            url=arg[2:2+arg[1]];body=arg[2+arg[1]:]
            method='POST';self.posts.append(body)
        assert url.decode()==self.state.site+'/e'
        code,response=http(self.state,'/e',method,self.auth,body)
        a=b'R1A'+b[3:4]+b'\0'
        count=1+int(bool(response))
        self.inbox.append(a+bytes([0,count])+struct.pack('<HH',code,len(response)))
        if response:self.inbox.append(a+bytes([1,count])+response)
    def trap(self,u,pc,size,user):
        op=(pc-TRAP)//4
        a,b,c,d=(u.reg_read(r) for r in REGS)
        sp=u.reg_read(UC_ARM_REG_SP)
        self.used=max(self.used,STACK+8192-sp)
        assert sp%8==0
        result=0
        if op in (0,1):
            color=struct.unpack('<I',u.mem_read(sp,4))[0]&65535
            rgb=(color>>11<<3,(color>>5&63)<<2,(color&31)<<3)
            if op==0:
                if c==466 and d==466:self.labels=[]
                assert a+c<=466 and b+d<=466
                self.draw.rectangle((a,b,a+c-1,b+d-1),fill=rgb)
            else:
                assert d<=64
                s=bytes(u.mem_read(c,d)).decode()
                self.labels.append(s)
                for pos,ch in enumerate(s):
                    i=ord(ch)-32 if ord(ch)<127 else ord(ch)-1040+95
                    for y,row in enumerate(glyphs[i]):
                        for x in range(8):
                            if row&(1<<x):
                                l=a+pos*16+x*2;t=b+2*y
                                self.draw.rectangle((l,t,l+1,t+1),fill=rgb)
        elif op==2:self.frames+=1
        elif op==3:
            if self.queue:
                k,x,y,*delta=self.queue.pop(0)
                u.mem_write(a,struct.pack('<Bxhhh',k,x,y,delta[0] if delta else 0));result=1
            elif not self.inbox:
                self.stopped=True
                u.emu_stop()
                return
        elif op==5:result=self.now & 0xffffffff
        elif op==7:self.service(bytes(u.mem_read(a,b)))
        elif op==8:
            if self.inbox:
                buf=self.inbox.pop(0)
                assert len(buf)<=b
                u.mem_write(a,buf);result=len(buf)
        elif op==9:
            if len(self.storage)>b:result=-1
            else:
                if self.storage:u.mem_write(a,self.storage)
                result=len(self.storage)
        elif op==10:
            if self.save_error:result=-5
            else:
                self.storage=bytes(u.mem_read(a,b));self.saves+=1
        elif op==14:
            msg=bytes(u.mem_read(a,b));assert msg[:-1]==bytes([32,1,0,0])
            raise AssertionError("Unexpected event subscription")
        elif op==15:self.owns_back=bool(a)
        elif op==6:
            self.stopped=True;self.exited=True;u.emu_stop();return
        else:raise AssertionError(op)
        u.reg_write(UC_ARM_REG_R0,result)
    def run(self,ms=0,event=None):
        self.now+=ms
        if event:self.queue.append(event)
        # Resume at next_event, complete its suspended return once before dispatch.
        elif self.stopped:
            self.uc.reg_write(UC_ARM_REG_R0,0)
            self.pc=self.uc.reg_read(UC_ARM_REG_LR)
        self.stopped=False
        self.uc.emu_start(self.pc|1,0,count=2000000)
        assert self.stopped,'watch busy loop'
        self.pc=self.uc.reg_read(UC_ARM_REG_PC)
        self.water=8192-next((i for i,x in enumerate(self.uc.mem_read(STACK,8192)) if x!=165),8192)
    def tap(self,x,y):
        self.run(20,(1,x,y));self.run(50,(2,x,y))
    def confirm(self,duration=1600):
        self.run(400,(1,230,260));self.run(duration);self.run(1,(2,230,260))
    def snap(self,name):
        if 'SHOTS' in os.environ:
            self.screen.save(Path(os.environ['SHOTS'])/(name+'.png'))



class Integration(unittest.TestCase):
    def enter(self,w,code=CODE):
        for c in code.hex():
            n=int(c,16)
            w.tap(115+n%4*77,147+n//4*55)
        w.tap(270,380)
    def watch(self,**kw):
        w=Watch(**kw);s=w.state
        s.performance=(35,67,48,62,90,54,60);s.perf_time=s.now()
        s.set_programs([Program(n,'demo'+str(i),'0'*64) for i,n in enumerate(
            ('Блокнот','Telegram','Музыка','VS Code','Firefox','Discord','Steam'))])
        for f in (MEDIA,DESKTOP,APPS):s.enable(f,True)
        self.calls=[]
        s.launcher=self.calls.append;s.executor=self.calls.append
        w.tap(233,310)
        return w
    def test_pair_and_reopen(self):
        w=Watch(storage=b'')
        self.assertIn('КОД С ПК',w.labels)
        w.snap('pair')
        self.enter(w)
        self.assertIn('ТЕСТ  /  E2E',w.labels)
        self.assertEqual(w.saves,1)
        self.assertEqual(w.storage[8:],KEY)
        for _ in range(3):w.run(5200)
        self.assertEqual(w.saves,1)
        w2=Watch(storage=w.storage)
        self.assertEqual(w2.storage[4:8],struct.pack('<I',2))
        self.assertLess(max(w.water,w2.water),4096)
        print('Stack high water',max(w.water,w2.water))
    def test_wrong_code_and_readonly(self):
        w=Watch(storage=b'')
        self.enter(w,bytes(16))
        self.assertFalse(w.posts or w.saves)
        w.tap(233,373);self.enter(w)
        self.assertEqual(w.saves,1)
        w=Watch(save_error=True)
        self.assertFalse(w.posts or w.saves)
    def test_main_and_power(self):
        w=Watch()
        w.snap('main')
        w.tap(150,376);w.snap('confirm')
        w.confirm(400)
        self.assertEqual(w.state.pending,'-')
        w.tap(150,376);w.confirm()
        self.assertEqual(w.state.pending,'s')
        w.snap('count')
        w.run(2010);w.tap(230,340)
        self.assertEqual(w.state.pending,'-')
    def test_unchanged_frame_updates_challenge(self):
        w=Watch()
        frames=w.frames
        w.run(5050)
        self.assertEqual(w.frames,frames)
        self.assertEqual(len(w.posts),2)
        w.state.sample((53,68,39))
        w.run(5050)
        self.assertGreater(w.frames,frames)
        w.state.set_live(True)
        w.run(5050)
        self.assertIn('ПИТАНИЕ  /  E2E',w.labels)
        w.state.set_live(False)
        w.run(5050)
        self.assertIn('ТЕСТ  /  E2E',w.labels)
        w.tap(233,310);w.tap(140,275)
        w.state.enable(MEDIA,True);log=[];w.state.executor=log.append
        w.run(1600)
        for _ in range(5):w.run(1600)
        w.tap(234,242)
        self.assertEqual(log,['t'])
    def test_screens(self):
        w=self.watch()
        w.snap('menu')
        for x,y,name in [(140,145,'perf'),(140,275,'media'),(322,270,'windows'),(322,150,'apps')]:
            w.tap(x,y);w.snap(name)
            if name=='apps':
                self.assertIn('Блокнот',w.labels)
                w.tap(190,134);w.snap('launch')
                w.run(350);w.tap(233,270)
            w.tap(233,393)
        self.assertEqual(self.calls,[w.state.programs[0]])
        self.assertLess(w.water,4096)
    def test_paged_launcher(self):
        w=self.watch(long=True)
        w.tap(322,150);w.tap(330,330)
        self.assertIn('2 / 3',w.labels)
        w.run(1,(3,0,0,1))
        self.assertIn('Steam',w.labels)
        w.tap(190,134);w.run(350);w.tap(233,270)
        self.assertEqual(self.calls,[w.state.programs[6]])
        self.assertEqual(http(w.state,'/e','POST',w.auth,w.posts[-1])[0],409)
        self.assertEqual(len(self.calls),1)
    def test_reorder_disable_expire_cancel(self):
        for op in ('reorder','disable','expire','cancel'):
            w=self.watch()
            w.tap(322,150);w.tap(190,134);w.run(350)
            if op=='reorder':w.state.set_programs(w.state.programs[::-1])
            if op=='disable':w.state.enable(APPS,False)
            if op=='expire':w.run(6500)
            if op=='cancel':w.tap(233,351)
            w.tap(233,270)
            self.assertFalse(self.calls,op)
    def test_media_windows(self):
        w=self.watch(minor=1)
        w.tap(140,275);w.tap(234,242);w.tap(365,320);w.run(1,(3,0,0,-1))
        w.tap(233,393);w.tap(322,270);w.tap(140,150);w.tap(310,305)
        self.assertEqual(self.calls,['t','+','-','a'])
        w.run(1,(1,310,305));w.run(1600,(2,310,305))
        self.assertEqual(self.calls[-1],'z')
        self.assertFalse(w.state.access())
    def test_pause_no_replay(self):
        w=self.watch();w.tap(140,275)
        w.run(10,(1,230,242));w.run(30,(5,0,0));w.run(30,(6,0,0));w.run(150,(2,230,242))
        self.assertFalse(self.calls)
        w.reply=False;w.tap(233,242);w.run(8600);w.reply=True;w.run(4600)
        self.assertFalse(self.calls)

if __name__=='__main__':unittest.main(verbosity=2)
