"""Exercise the actual ARM image and both servers without sending Windows input."""
from pathlib import Path
import tempfile,unittest,sys,struct,os,time,ctypes
from unittest.mock import patch,MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'agent'))
import arm
import controls
from controls import MEDIA,DESKTOP
from core import State,token
from performance import gpu,fps
from funnel_tests import via_api

def command(state,op,nonce,x=0,y=0):
    data=op.encode()+nonce+struct.pack('>hh',x,y).hex().encode()
    return data+token(state.key,data)

class Remote(unittest.TestCase):
    def setUp(self):
        self.log=[]
    def watch(self,minor=3,flags=3,public=False):
        w=arm.Watch(minor=minor)
        s=w.state
        if public:s.switch(s.site)
        s.executor=lambda *args:self.log.append(args)
        for flag in (MEDIA,DESKTOP):
            if flags&flag:s.enable(flag,True)
        s.performance=(35,72,48,62,81,44,132);s.perf_time=s.now()+5
        w.run(5150)
        w.tap(233,394)
        self.assertIn('ТАЧПАД',w.labels)
        return w

    def test_screens(self):
        w=self.watch()
        w.snap('menu')
        for x,y,name,title in [(144,157,'perf','НАГРУЗКА'),(322,157,'pad','ТАЧПАД'),(144,280,'media','МЕДИА'),(322,280,'windows','WINDOWS')]:
            w.tap(x,y)
            w.run(5)
            self.assertIn(title,w.labels)
            if name=='perf':
                self.assertIn('132',w.labels)
                self.assertIn('72%',w.labels)
            w.snap(name)
            w.tap(233,394)
        self.assertFalse(self.log)
    def test_motion_clicks_and_wheel(self):
        w=self.watch()
        self.assertTrue(w.owns_back)
        w.tap(322,157)
        self.assertTrue(w.moves)
        w.run(10,(1,150,180));w.run(110,(12,191,167));w.run(62,(2,223,174))
        self.assertEqual(self.log,[('m',82,-26),('m',64,14)])
        w.tap(140,167)
        w.run(30,(1,184,179));w.run(651,(2,184,179))
        w.tap(225,326)
        w.run(40,(3,0,0,-1))
        self.assertEqual(self.log[-4:],[('l',0,0),('j',0,0),('b',0,0),('w',0,-1)])
        w.run(30,(1,150,180));w.run(521,(12,174,175));w.run(240,(2,208,190))
        self.assertEqual(self.log[-1],('g',116,20))
        w.run(20,(4,0,0));self.assertFalse(w.moves)
        self.assertIn('НАГРУЗКА',w.labels)
    def test_old_loader(self):
        w=self.watch(minor=1);w.tap(322,157)
        self.assertFalse(w.moves)
        w.run(10,(1,170,200));w.run(230,(2,143,147))
        self.assertEqual(self.log,[('m',-54,-106)])
        w.run(20,(4,0,0));self.assertTrue(w.exited)
    def test_media(self):
        w=self.watch();w.tap(144,280)
        for x in (93,233,365):w.tap(x,242)
        for x in (93,233,365):w.tap(x,320)
        for spin in (-1,1):w.run(50,(3,0,0,spin))
        self.assertEqual(''.join(i[0] for i in self.log),'ptn-u+-+')
    def test_windows_lock(self):
        w=self.watch();w.tap(322,280)
        for y in (144,240,311):
            for x in (120,330):w.tap(x,y)
        self.assertEqual(''.join(i[0] for i in self.log),'adhkf')
        w.run(10,(1,320,312));w.run(1600,(2,320,312))
        self.assertEqual(self.log[-1][0],'z')
        self.assertFalse(w.state.access())
        w.tap(120,144)
        self.assertEqual(len(self.log),6)
    def test_no_permission(self):
        w=self.watch(flags=0);w.tap(322,157)
        w.tap(160,167);w.tap(225,326);w.run(60,(3,0,0,1))
        self.assertFalse(self.log)
        self.assertIn('Включите на ПК',w.labels)
    def test_funnel(self):
        w=arm.Watch(minor=3);s=w.state;s.switch(s.site)
        s.executor=lambda *args:self.log.append(args)
        s.enable(MEDIA,True)
        with patch.object(arm,'http',via_api):
            w.run(5130);w.tap(233,394);w.tap(144,280);w.tap(233,240)
        self.assertEqual(self.log,[('t',0,0)])
    def test_nonce_and_expiry(self):
        w=self.watch();s=w.state
        def post(b):return arm.http(s,'/v','POST',s.header,b)[0]
        def make(op,x=0,y=0):
            return command(s,op,arm.http(s,'/v','GET',s.header)[1][15:39],x,y)
        self.assertEqual(post(make('m',1100,2)),400)
        self.assertEqual(post(make('x')),400)
        self.assertEqual(post(make('s',0,1)),400)
        msg=make('l')
        self.assertEqual(post(msg),200)
        self.assertEqual(post(msg),409)
        msg=make('b')
        w.now+=7100;self.assertEqual(post(msg),409)
        s.enable(DESKTOP,False)
        self.assertEqual(post(make('g',5,0)),423)
        self.assertEqual(post(make('t')),200)
        w.now+=3600000
        self.assertEqual(post(make('t')),200)
        s.enable(MEDIA,False)
        self.assertEqual(post(make('t')),423)
        self.assertEqual([x[0] for x in self.log],['l','t','t'])
    def test_release_on_switch_close(self):
        w=self.watch();s=w.state;s.switch(s.site)
        self.assertFalse(s.access())
        s.enable(MEDIA,True);s.close()
        self.assertFalse(s.access())
    def test_cancel_after_input_revocation(self):
        s=self.watch().state
        nonce=s.status(True)[15:39]
        code,data=s.request('POST',s.header,command(s,'s',nonce),True)
        self.assertEqual((code,s.pending),(200,'s'))
        self.assertEqual(s.request('POST',s.header,command(s,'l',s.status(True)[15:39]),True)[0],409)
        s.enable(DESKTOP,False)
        s.reset_controls()
        self.assertEqual(s.request('POST',s.header,command(s,'c',data[15:39]),True)[0],200)
        self.assertEqual(s.pending,'-')
        self.assertFalse(self.log)
    def test_interactive_desktop_and_partial_input(self):
        fake=MagicMock()
        with patch.object(controls.ct,'windll',fake),patch.object(controls,'interactive',return_value=False) as available:
            user=fake.user32
            with self.assertRaises(PermissionError):controls.execute('l',0,0)
            available.return_value=True
            user.GetAsyncKeyState.return_value=0x8000
            with self.assertRaises(PermissionError):controls.execute('t',0,0)
            user.SendInput.assert_not_called()
            user.GetAsyncKeyState.return_value=0
            user.SendInput.return_value=1
            with self.assertRaises(OSError):controls.execute('l',0,0)
            self.assertEqual(user.SendInput.call_count,2)
            self.assertEqual(user.SendInput.call_args.args[1][0].data.mouse.flags,4)
            user.LockWorkStation.return_value=False
            with self.assertRaises(OSError):controls.execute('z',0,0)
            user.LockWorkStation.assert_called_once()
    def test_shortcuts_release_keys_in_reverse_order(self):
        for op,chord in list(controls.SHORTCUTS.items())+[(op,(v,)) for op,v in controls.MEDIA_KEYS.items()]:
            items=controls.events(op,0,0)
            self.assertEqual(tuple(i.data.key.vk for i in items),chord+chord[::-1])
            self.assertEqual([bool(i.data.key.flags&2) for i in items],[False]*len(chord)+[True]*len(chord))
    def test_pause_no_replay(self):
        w=self.watch();w.tap(322,157)
        w.run(10,(1,120,190));w.run(30,(5,0,0));w.run(30,(6,0,0));w.run(150,(2,120,190))
        self.assertEqual(self.log,[])
        w.reply=False;w.tap(233,326);w.run(8600);w.reply=True;w.run(4200)
        self.assertFalse(self.log)
    def test_mouse_records(self):
        self.assertEqual(ctypes.sizeof(controls.Input),40 if ctypes.sizeof(ctypes.c_void_p)==8 else 28)
        a=controls.events('g',151,-62)
        self.assertEqual((a[0].data.mouse.flags,a[-1].data.mouse.flags),(2,4))
        self.assertEqual(sum(m.data.mouse.dx for m in a),151)
        self.assertEqual(sum(m.data.mouse.dy for m in a),-62)
        b=controls.events('f',0,0)
        self.assertEqual([v.data.key.vk for v in b],[91,44,44,91])
        for op in ('x','cmd','shell','s','r','1'):
            with self.assertRaises(ValueError):controls.events(op,0,0)
    def test_v1_v2_independent(self):
        s=self.watch().state
        private=arm.http(s,'/p','GET',s.header)[1]
        self.assertTrue(private.startswith(b'P1'))
        v2=command(s,'l',private[15:39])
        self.assertEqual(arm.http(s,'/v','POST',s.header,v2)[0],409)
        self.assertFalse(self.log)
    def test_metrics_and_stale(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);p=d/'LibreHardwareMonitorLog-2026.csv'
            p.write_text(',/gpu-intel-integrated/a/load/5,/gpu-nvidia/0/load/0,/gpu-nvidia/0/load/5\nTime,D3D 3D,GPU Core,GPU Memory\nx,90,54.2,38\n')
            self.assertEqual(gpu(d),(54,38))
            f=d/'fps.csv'
            f.write_text('Application,ProcessID,MsBetweenPresents\napp,7,10\napp,7,10\napp,7,10\n')
            self.assertEqual(fps(f),100)
            self.assertIsNone(fps(f,time.time()+10))
            os.utime(p,(1,1))
            self.assertEqual(gpu(d),(None,None))

if __name__=='__main__':unittest.main(verbosity=2)

