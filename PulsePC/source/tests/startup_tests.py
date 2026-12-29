"""Windows tests using private, temporary paths. No system Startup, Tailscale or power actions."""
from pathlib import Path
import tempfile,sys,unittest,tkinter as tk
from unittest.mock import patch,MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'agent'))
from startup import Startup,Reconnect
from core import State
from desktop import KEY,packet,read
from main import App
from windows import Tunnel

def example(key=b'k'*32,header='header',name='pc.private.ts.net'):
    state=State(key,header)
    state.configure(name)
    state.change_key(KEY)
    return state

class LoginTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        self.exe=base/'Сборка 1.2'/'PulsePC.exe'
        self.exe.parent.mkdir()
        self.exe.write_bytes(b'MZ-test-only')
        (self.exe.parent/'START.html').write_bytes(b'test')
        self.reg=Startup(base/'Local',base/'Shortcuts')
        self.reg.install(self.exe)
        self.state=example()

    def test_isolated_shortcut(self):
        self.assertTrue(self.reg.enabled())
        self.assertEqual(self.reg.target.read_bytes(),self.exe.read_bytes())
        self.assertEqual((self.reg.target.parent/'START.html').read_bytes(),b'test')
        self.exe.unlink()
        self.assertTrue(self.reg.enabled())
        self.assertFalse(self.reg.allowed(self.state))
        self.reg.remember(self.state)
        self.reg.disable()
        self.assertFalse(self.reg.link.exists())
        self.assertFalse(self.reg.grant.exists())
        self.assertFalse(self.reg.allowed(self.state))

    def test_unrelated_shortcut(self):
        other=Startup(self.reg.home.parent/'Different',self.reg.folder)
        original=self.reg.link.read_bytes()
        with self.assertRaises(FileExistsError):other.install(self.exe)
        with self.assertRaises(ValueError):other.disable()
        self.assertEqual(original,self.reg.link.read_bytes())

    def test_permission_requires_same_identity(self):
        self.reg.remember(self.state)
        self.assertTrue(self.reg.allowed(example()))
        for s in [example(header='other'),example(key=b'x'*32),example(name='new.private.ts.net')]:
            self.assertFalse(self.reg.allowed(s))
        self.state.change_key(b'k'*32)
        self.assertFalse(self.reg.allowed(self.state))
        self.reg.grant.write_bytes(b'x'*64)
        self.assertFalse(self.reg.allowed(example()))
        self.reg.grant.write_bytes(b'')
        self.assertFalse(self.reg.allowed(example()))

    def test_new_login_does_not_replay_command(self):
        s=self.state
        self.reg.remember(s)
        s.set_live(True)
        query=packet(s)
        body=read(query,s.request('POST',s.header,query)[1])
        command=packet(s,b'r',challenge=body[16:28])
        self.assertEqual(s.request('POST',s.header,command)[0],200)
        self.assertEqual(s.pending,'r')
        s.close()
        fresh=example()
        self.assertTrue(self.reg.allowed(fresh))
        self.assertFalse(fresh.live)
        fresh.set_live(True)
        self.assertEqual(fresh.request('POST',fresh.header,command)[0],409)
        self.assertEqual(fresh.pending,'-')
        fresh.tick(self.fail)

    def test_delayed_network_and_revoke(self):
        self.reg.remember(self.state)
        root=tk.Tk()
        root.withdraw()
        with patch('main.load_folder',return_value=None),patch('main.power',side_effect=self.fail):
            app=App(root,self.state,self.reg)
            try:
                self.assertTrue(app.autostart.get())
                self.assertFalse(self.state.live)
                app.network_error('Waiting for network')
                self.assertIsNotNone(app.retry.due)
                self.assertFalse(self.state.live)
                app.network_ready(self.state.site)
                self.assertTrue(self.state.live and app.keep.get())
                self.assertIsNone(app.retry.due)
                app.live.set(False)
                app.change()
                self.assertFalse(self.reg.grant.exists())
                app.network_ready(self.state.site)
                self.assertFalse(self.state.live)
            finally:app.close()

    def test_offline_start(self):
        with patch('windows.TAILSCALE') as exe,patch('windows.cli') as cli,patch('windows.subprocess.Popen') as popen:
            exe.is_file.return_value=True
            cli.return_value={'BackendState':'Starting'}
            t=Tunnel(self.state)
            t.start()
            self.assertEqual(t.logs.get_nowait()[0],'failed')
            popen.assert_not_called()
            cli.side_effect=[{'BackendState':'Running','Self':{'DNSName':'pc.private.ts.net.'}},{}]
            fake=MagicMock()
            fake.stdout=['Available within your tailnet:',self.state.site]
            popen.return_value=fake
            new=Tunnel(self.state)
            new.start()
            self.assertEqual(new.logs.get_nowait()[0],'starting')
            self.assertEqual(new.logs.get_nowait(),('ready',self.state.site))
            self.assertEqual(popen.call_count,1)

    def test_backoff(self):
        r=Reconnect()
        for d in [3,6,12,24,48,60,60]:
            self.assertEqual(r.failed(0),d)
            self.assertFalse(r.take(d-.01))
            self.assertTrue(r.take(d))
            self.assertFalse(r.take(d+1))
        r.ready()
        self.assertEqual(r.failed(25),3)
        r.ready()
        self.assertFalse(r.take(300))

if __name__=='__main__':unittest.main()

