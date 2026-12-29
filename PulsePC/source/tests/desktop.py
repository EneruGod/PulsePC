from pathlib import Path
import sys,unittest,os,json
from unittest.mock import patch
src=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(src/'agent'))
from core import State,select_sensors,origin
from windows import power,occupied
from main import qr_matrix
from channel import encrypt,decrypt,HELLO,REQUEST,derive
KEY=derive(bytes(range(16)))
def packet(s,op=b'v',page=0,slot=0,challenge=bytes(12),transport=None):
    if transport is None:transport=lambda **kw:s.request(kw.get('method','GET'),kw['auth'],kw.get('body',b''))
    status,greeting=transport(auth=s.header)
    assert status==200 and len(greeting)==120 and greeting[0:1]==b'H'
    assert decrypt(greeting[24:],HELLO,greeting[:24],KEY)==bytes(80)
    nonce=b'W'+greeting[1:16]+bytes(7)+b'1'
    return nonce+encrypt(op+bytes((page,slot,0))+challenge,REQUEST,nonce,KEY)
def read(b,reply):
    assert reply[:1]==b'S' and len(reply)==120
    return decrypt(reply[24:],b[:24],reply[:24],KEY)
class Desktop(unittest.TestCase):
    def setUp(self):
        self.t=15.0
        self.s=State(b'K'*32,'header',lambda:self.t)
        self.s.change_key(KEY)
    def get(self):
        b=packet(self.s)
        return read(b,self.s.request('POST','header',b)[1])
    def make(self,op=b's'):
        return packet(self.s,op,challenge=self.get()[16:28])
    def send(self,b):
        code,reply=self.s.request('POST','header',b)
        if code!=200:return code
        return {0:200,2:409}.get(read(b,reply)[78],400)
    def test_auth(self):
        b=self.make()
        self.assertEqual(self.s.request('GET','',b'')[0],401)
        self.assertEqual(self.s.request('POST','_',b)[0],401)
        self.assertEqual(self.send(b[:-1]+bytes([b[-1]^1])),403)
        self.assertEqual(self.send(b'x'+b[1:]),400)
        self.assertEqual(self.send(b+b'!'),400)
        self.assertEqual(self.s.pending,'-')
        self.assertEqual(self.send(b),200)
        self.assertEqual(self.send(b),409)
        self.assertEqual(self.send(self.make(b'r')),409)
    def test_ttl_and_mode(self):
        b=self.make();self.t+=21
        self.assertEqual(self.send(b),409)
        b=self.make();self.s.set_live(True)
        self.assertEqual(self.send(b),409)
    def test_timer(self):
        self.s.set_live(True)
        self.assertEqual(self.send(self.make(b's')),200)
        self.t+=29.9;actions=[];self.s.tick(actions.append)
        self.assertEqual(actions,[])
        self.t+=.1;self.s.tick(actions.append);self.s.tick(actions.append)
        self.assertEqual(actions,['s'])
        self.assertFalse(self.s.live)
    def test_dry(self):
        actions=[];self.send(self.make(b'r'));self.t+=30;self.s.tick(actions.append)
        self.assertEqual(actions,[])
        self.assertEqual(self.s.pending,'-')
    def test_abort(self):
        self.s.set_live(True)
        for act in (self.s.cancel,lambda:self.send(self.make(b'c')),self.s.close):
            self.assertEqual(self.send(self.make()),200)
            act();self.t+=30;self.s.tick(self.fail)
            self.assertEqual(self.s.pending,'-')
        self.assertEqual(self.s.request('GET','header',b'')[0],503)
    def test_delay(self):
        self.s.set_live(True);self.send(self.make());self.t+=60
        self.s.tick(self.fail);self.assertEqual(self.s.pending,'-')
    def test_sensor_selection(self):
        def item(id,name,t,kind='Temperature'):
            return dict(SensorId='/'+id+'/0/temperature/1',Text=name,Value=t,Type=kind)
        tree={'Children':[{'Children':[
            item('intelcpu','CPU Package','59,8 °C'),item('intelcpu','Distance to TjMax','90 °C'),
            item('intelcpu','CPU Core #1','61.0 °C'),item('gpu-intel','GPU Core','89 °C'),
            item('gpu-nvidia','GPU Core','149 °F'),item('gpu-nvidia','GPU Hot Spot','82 °C'),
            item('gpu-nvidia','GPU Memory','84 °C'),item('nvme','Temperature','41 °C'),
            item('hdd','Temperature','32 °C'),item('ssd','Temp','180 °C'),
            item('hdd','Fan','92','Control')]}]}
        self.assertEqual(select_sensors(tree),(60,65,41))
        self.assertEqual(select_sensors(item('amdcpu','Core (Tctl/Tdie)','45.2°C')),(45,None,None))
        self.assertEqual(select_sensors({}),(None,None,None))
        self.s.sample((102,0,None));self.assertEqual(self.get()[5:8],bytes((102,0,255)))
        self.t+=13;self.assertEqual(self.get()[5:8],bytes([255])*3)
    def test_url(self):
        self.assertEqual(origin('Lab.Pc.TS.NET.'),'https://lab.pc.ts.net:8443')
        for bad in ['https://my.pc.ts.net','pc.example.org','one two.pc.ts.net','user@pc.x.ts.net','pc.x.ts.net?x']:
            with self.assertRaises(ValueError):origin(bad)
        self.assertTrue(occupied({'Foreground':{'1':{'TCP':{'8443':{}}}}}))
        self.assertTrue(occupied({'Web':{'pc.test.ts.net:8443':{}}}))
        self.assertFalse(occupied({'TCP':{'443':{}}}))
    def test_qr(self):
        self.s.configure('pc.home.ts.net')
        link=self.s.pairing()
        modules=qr_matrix(link)
        self.assertTrue(21<=len(modules)<=177)
        self.assertEqual(len(modules),len(modules[0]))
    def test_windows_allowlist(self):
        with patch('windows.subprocess.run') as run:
            for op,flag in [('s','/s'),('r','/r')]:
                power(op)
                argv=run.call_args[0][0]
                self.assertEqual(argv[1:],[flag,'/t','0'])
                self.assertEqual(Path(argv[0]).name,'shutdown.exe')
            with self.assertRaises(KeyError):power('other')
            self.assertEqual(run.call_count,2)
if __name__=='__main__':unittest.main(verbosity=2)

