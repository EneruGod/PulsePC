"""Synthetic watch and disposable paths. Only the local canary launches a process."""
from pathlib import Path
import tempfile,unittest,sys,struct,os,time,ctypes,tkinter as tk
from unittest.mock import patch,MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'agent'))
import arm,controls,programs,channel
from controls import MEDIA,DESKTOP,APPS
from core import State
from performance import gpu,fps
from desktop import KEY,packet,read
from main import App

class Remote(unittest.TestCase):
    def setUp(self):
        self.now=100
        self.s=State(b'w'*32,'phone-key',lambda:self.now)
        self.s.configure('pc.private.ts.net');self.s.change_key(KEY)
        self.out=[];self.s.launcher=self.out.append;self.s.executor=self.out.append
        self.item=programs.Program('FireFox','C:/test/demo.exe','0'*64)
        self.s.set_programs([self.item])
    def exchange(self,op=b'v',proof=bytes(12),page=0,slot=0):
        s=self.s
        b=packet(s,op,page,slot,proof)
        code,reply=arm.http(s,'/e','POST',s.header,b)
        self.assertEqual(code,200)
        return read(b,reply)
    def test_require_setup(self):
        s=State(b'w'*32,'phone-key')
        self.assertEqual(s.request('GET',s.header,b'')[0],428)
        for path in ('/p','/v'):self.assertEqual(arm.http(self.s,path,auth=self.s.header)[0],404)
    def test_installer_and_bridge(self):
        s=self.s
        path=s.pairing().removeprefix(s.site)
        for part in ('','/app'):
            code,data=arm.http(s,path+part)
            self.assertEqual(code,200)
            for secret in (KEY,KEY.hex().encode(),arm.CODE.hex().encode(),s.key):
                self.assertNotIn(secret,data)
        self.assertNotIn(s.header.encode(),s.package)
        self.assertIn((s.site+'/e').encode(),s.package)
        s.enable(APPS,True)
        b=packet(s)
        _,result=s.request('POST',s.header,b)
        self.assertNotIn(b'FireFox',result)
        self.assertIn(b'FireFox',read(b,result))
        self.assertNotIn(b'demo.exe',read(b,result))
        with self.assertRaises(channel.CryptoError):read(packet(s),result)
        damaged=result[:-1]+bytes([result[-1]^1])
        with self.assertRaises(channel.CryptoError):read(b,damaged)
    def test_rotate(self):
        s=self.s
        s.enable(APPS,True);s.set_live(True)
        b=packet(s)
        s.change_key(b'x'*32)
        self.assertFalse(s.live or s.sessions or s.access())
        self.assertEqual(s.request('POST',s.header,b)[0],403)
    def test_disabled_stale_and_duplicate(self):
        s=self.s
        self.assertEqual(self.exchange()[28],0)
        self.assertEqual(self.exchange(b'o',self.exchange()[16:28])[78],3)
        s.enable(APPS,True)
        proof=self.exchange()[16:28]
        self.assertEqual(self.exchange(b'o',proof,slot=2)[78],2)
        proof=self.exchange()[16:28]
        self.now+=8
        self.assertEqual(self.exchange(b'o',proof)[78],2)
        proof=self.exchange()[16:28]
        self.assertEqual(self.exchange(b'o',proof)[78],0)
        self.assertEqual(self.exchange(b'o',proof)[78],2)
        self.assertEqual(self.exchange(b'o',self.exchange()[16:28])[78],5)
        self.assertEqual(self.out,[self.item])
    def test_permissions_are_independent(self):
        s=self.s;s.enable(MEDIA,True)
        for op,code in [(b'x',1),(b'a',3),(b'o',3),(b't',0)]:
            self.assertEqual(self.exchange(op,self.exchange()[16:28])[78],code)
        self.assertEqual(self.out,['t'])
        s.enable(APPS,True)
        s.launcher=MagicMock(side_effect=PermissionError())
        self.assertEqual(self.exchange(b'o',self.exchange()[16:28])[78],4)
        s.set_programs([])
        self.assertEqual(s.access(),MEDIA)
        s.switch(s.site)
        self.assertFalse(s.access())
    def test_cancel_after_input_revocation(self):
        s=self.s;s.enable(APPS,True)
        data=self.exchange(b's',self.exchange()[16:28])
        self.assertEqual(s.pending,'s')
        s.reset_controls()
        self.assertEqual(self.exchange(b'c',data[16:28])[78],0)
        self.assertEqual(s.pending,'-')
    def test_no_touch_on_corrupt_reply(self):
        real=arm.http
        def damaged(*a,**kw):
            code,reply=real(*a,**kw)
            return code,reply[:-1]+bytes([reply[-1]^1]) if reply.startswith(b'S') else reply
        with patch.object(arm,'http',damaged):
            w=arm.Watch()
            self.assertIn('Проверьте код',w.labels)
            self.assertNotIn('CPU',w.labels)
    def test_shortcuts_release_keys_in_reverse_order(self):
        self.assertEqual(ctypes.sizeof(controls.Input),40)
        for op,chord in list(controls.SHORTCUTS.items())+[(op,(v,)) for op,v in controls.MEDIA_KEYS.items()]:
            items=controls.events(op)
            self.assertEqual(tuple(i.data.key.vk for i in items),chord+chord[::-1])
            self.assertEqual([bool(i.data.key.flags&2) for i in items],[False]*len(chord)+[True]*len(chord))
        for op in ('x','cmd','shell','s','r','1'):
            with self.assertRaises(ValueError):controls.events(op)
    def test_interactive_desktop_and_partial_input(self):
        fake=MagicMock()
        with patch.object(controls.ct,'windll',fake),patch.object(controls,'interactive',return_value=False) as available:
            user=fake.user32
            with self.assertRaises(PermissionError):controls.execute('t')
            available.return_value=True
            user.GetAsyncKeyState.return_value=0x8000
            with self.assertRaises(PermissionError):controls.execute('t')
            user.SendInput.assert_not_called()
            user.GetAsyncKeyState.return_value=0;user.SendInput.return_value=1
            with self.assertRaises(OSError):controls.execute('t')
            self.assertEqual(user.SendInput.call_count,2)
            self.assertEqual(user.SendInput.call_args.args[1][0].data.key.flags&2,2)
            user.LockWorkStation.return_value=False
            with self.assertRaises(OSError):controls.execute('z')
            user.LockWorkStation.assert_called_once()
    def test_program_validation(self):
        for p in ('demo.exe','../app.exe','C:/folder/start.cmd',r'\\demo\test\run.exe','C:/file:other.exe'):
            with self.assertRaises(ValueError):programs.check_file(p)
        with self.assertRaises(ValueError):programs.validate([self.item,self.item])
        for name in ('','x'*17,'Hello\n','🐈','a/','  '):
            with self.assertRaises(ValueError):programs.validate([programs.Program(name,'demo','0'*64)])
        items=[programs.Program(str(i),str(i),'0'*64) for i in range(25)]
        programs.validate(items[:24])
        with self.assertRaises(ValueError):programs.validate(items)
    def test_program_integrity_and_desktop(self):
        with tempfile.TemporaryDirectory() as td,patch('programs.subprocess.Popen') as popen,patch('programs.interactive') as unlocked,patch('programs.ctypes.windll.shell32.IsUserAnAdmin') as elevated:
            file=Path(td)/'Приложение 1.exe'
            file.write_bytes(b'MZ demo')
            item=programs.inspect_program(str(file),'Блокнот')
            elevated.return_value=False;unlocked.return_value=False
            with self.assertRaises(PermissionError):programs.start(item)
            unlocked.return_value=True;elevated.return_value=True
            with self.assertRaises(PermissionError):programs.start(item)
            popen.assert_not_called()
            elevated.return_value=False
            programs.start(item)
            popen.assert_called_once_with([item.path],executable=item.path,shell=False,cwd=str(Path(item.path).parent),close_fds=True)
            file.write_bytes(b'MZ changed')
            with self.assertRaises(PermissionError):programs.start(item)
            self.assertEqual(popen.call_count,1)
    def test_watch_can_start_local_canary(self):
        """Only a windowless, temporary test program that writes one marker next to itself."""
        import subprocess
        if not programs.interactive() or ctypes.windll.shell32.IsUserAnAdmin():
            self.skipTest('Needs a non-elevated interactive Windows desktop')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            source=root/'Marker.cs'
            source.write_text('using System.IO; class Marker { static void Main() { File.WriteAllText("started.txt","ok"); } }')
            compiler=Path(os.environ['WINDIR'])/'Microsoft.NET'/'Framework64'/'v4.0.30319'/'csc.exe'
            binary=root/'Pulse Demo.exe'
            subprocess.run([str(compiler),'/nologo','/target:winexe','/out:'+str(binary),str(source)],
                check=True,timeout=12,cwd=root,creationflags=subprocess.CREATE_NO_WINDOW)
            w=arm.Watch()
            w.state.set_programs([programs.inspect_program(str(binary),'Тест')])
            w.state.approve_session(w.state.programs)
            w.state.launcher=programs.start
            w.tap(233,310);w.tap(322,150);w.tap(190,134);w.run(350)
            marker=root/'started.txt'
            self.assertFalse(marker.exists())
            children=[]
            create=subprocess.Popen
            def track(*args,**kwargs):
                children.append(create(*args,**kwargs))
                return children[-1]
            with patch.object(subprocess,'Popen',track),patch('programs.desktop_mode',return_value=programs.FULL_DESKTOP),patch.object(sys,'frozen',True,create=True):
                w.tap(233,270)
            self.assertEqual(len(children),1)
            self.assertEqual(children[0].wait(timeout=8),0)
            self.assertEqual(marker.read_bytes(),b'ok')
    def test_ui_local_list(self):
        root=tk.Tk();root.withdraw()
        with patch('main.load_folder',return_value=None),patch('main.power',side_effect=self.fail):
            ui=App(root,self.s)
            try:
                ui.page('Программы')
                ui.save_list([self.item,programs.Program('Блокнот','demo','1'*64)],1)
                ui.edit_program(-1)
                self.assertEqual(self.s.programs[0].name,'Блокнот')
                with patch.object(ui,'ask_name',return_value='Test'):ui.edit_program(0)
                self.assertEqual(self.s.programs[0].name,'Test')
                ui.edit_program(None)
                self.assertEqual(self.s.programs,(self.item,))
                ui.page('Связь')
                with patch('main.messagebox.askyesno',return_value=True):ui.new_code()
                ui.code_window.withdraw()
                self.assertNotEqual(KEY,self.s.channel_key)
            finally:ui.close()
    def test_serialization_roundtrip(self):
        # Fake wrapping exercises the file format even on test runners without a Windows user profile.
        with tempfile.TemporaryDirectory() as td,patch('win32crypt.CryptProtectData',side_effect=lambda b,*a:b[::-1]),patch('win32crypt.CryptUnprotectData',side_effect=lambda b,*a:(None,b[::-1])):
            f=Path(td)/'list';k=Path(td)/'key'
            programs.store(f,(self.item,))
            channel.save_key(k,KEY)
            self.assertEqual(programs.load(f),(self.item,))
            self.assertEqual(channel.load_key(k),KEY)
    def test_windows_profile(self):
        import pywintypes
        with tempfile.TemporaryDirectory() as td:
            f=Path(td)/'list';k=Path(td)/'key'
            try:channel.save_key(k,KEY)
            except pywintypes.error as e:
                if e.winerror in (2,1312):self.skipTest('No Windows DPAPI profile in this runner')
                raise
            programs.store(f,(self.item,))
            self.assertEqual(programs.load(f),(self.item,))
            self.assertEqual(channel.load_key(k),KEY)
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

