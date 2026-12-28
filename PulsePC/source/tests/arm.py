"""Run the actual relocated Thumb binary against the FMC API and the PC handler."""
import os,sys,struct,re,io,unittest
from pathlib import Path
src=Path(__file__).resolve().parents[1]
sdk=Path(os.environ['WP2_SDK'])
sys.path[:0]=[str(src/'agent'),str(sdk/'src')]
from wp2apps import package
from core import State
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

def http(state,path='/p',method='GET',auth='',body=b''):
    req=f'{method} {path} HTTP/1.1\r\nHost: test.host\r\nX-Pulse-Key: {auth}\r\nContent-Length: {len(body)}\r\n\r\n'.encode()+body
    sock=MemorySocket(req)
    Handler(sock,('127.0.0.1',8888),type('FakeServer',(),{'state':state}))
    headers,data=sock.output.getvalue().split(b'\r\n\r\n',1)
    return int(headers.split()[1]),data

class Watch:
    def __init__(self,long=False,minor=1):
        self.now=200
        self.state=State(bytes(range(32)),'phone-key',lambda:self.now/1000)
        self.state.configure(('pc' if not long else 'longhostname'*4)+'.tail123.ts.net.')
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
        u.mem_write(BASE,bytes(image))
        self.moves=False;self.owns_back=False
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
        assert url.decode()==self.state.site+'/v'
        code,response=http(self.state,'/v',method,self.auth,body)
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
        elif op==14:
            msg=bytes(u.mem_read(a,b));assert msg[:-1]==bytes([32,1,0,0])
            self.moves=bool(msg[-1])
        elif op==15:self.owns_back=bool(a)
        elif op==9:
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
    def tap(self,x,y):
        self.run(20,(1,x,y));self.run(50,(2,x,y))
    def confirm(self,duration=1600):
        self.run(400,(1,230,260));self.run(duration);self.run(1,(2,230,260))
    def snap(self,name):
        if 'SHOTS' in os.environ:
            self.screen.save(Path(os.environ['SHOTS'])/(name+'.png'))

class Integration(unittest.TestCase):
    def test_shutdown_cancel(self):
        w=Watch()
        self.assertIn('ТЕСТОВЫЙ РЕЖИМ',w.labels)
        w.snap('main')
        w.tap(130,320);w.snap('confirm')
        w.confirm(400);self.assertFalse(w.posts)
        w.tap(130,320);w.confirm()
        self.assertEqual(w.state.pending,'s');self.assertIn('ОТМЕНИТЬ',w.labels)
        w.snap('count')
        self.assertEqual(http(w.state,'/v','POST',w.auth,w.posts[0])[0],409)
        w.run(2010);w.tap(230,340)
        self.assertEqual(w.state.pending,'-')
        self.assertEqual(len(w.posts),2)
        w.run(1,(4,0,0));self.assertTrue(w.exited)
        print('Stack at API calls:',w.used,'bytes')
    def test_restart_long_url(self):
        w=Watch(True);w.state.set_live(True);w.run(5200)
        self.assertIn('ПК В СЕТИ',w.labels)
        w.tap(314,318);w.confirm()
        self.assertEqual(w.state.pending,'r')
        did=[];w.run(29990);w.state.tick(did.append)
        self.assertEqual(did,[])
        w.run(50);w.state.tick(did.append)
        self.assertEqual(did,['r'])
    def test_disconnect_and_pause(self):
        w=Watch();w.tap(125,315);w.run(500,(1,235,260));w.run(200,(5,0,0))
        w.run(1800,(6,0,0));w.run(20,(2,235,260))
        self.assertFalse(w.posts)
        w.reply=False;w.run(5100);w.run(8600)
        self.assertIn('Откройте FMC',w.labels);w.snap('offline')
        w.tap(120,320);self.assertFalse(w.posts)
        w.reply=True;w.auth='bad';w.run(4100)
        self.assertIn('Ключ в FMC',w.labels)
        w.auth='phone-key';w.run(4100)
        self.assertIn('ТЕСТОВЫЙ РЕЖИМ',w.labels)
    def test_incomplete_packets(self):
        w=Watch();w.reply=False;w.run(5100)
        w.inbox.extend([b'R1A',b'R1A'+bytes(124),b'?'])
        w.run(100);w.run(8500)
        self.assertFalse(w.posts)
    def test_qr_page(self):
        w=Watch();p=w.state.pairing().removeprefix(w.state.site)
        self.assertEqual(http(w.state,p+'/app')[1],w.state.package)
        self.assertIn(b'phone-key',http(w.state,p)[1])
        self.assertEqual(http(w.state,'/setup/not-a-request')[0],404)
        w.now+=310000
        self.assertEqual(http(w.state,p)[0],404)
if __name__=='__main__':unittest.main(verbosity=2)

