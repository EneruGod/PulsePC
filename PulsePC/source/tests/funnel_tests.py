"""All endpoints are simulated or on loopback, with disposable keys. No real CLI or power commands."""
import sys,threading,unittest,tempfile,tkinter as tk,subprocess,http.client
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'agent'))
from core import State
from desktop import KEY,packet,read
from startup import Startup
from main import App
from windows import Tunnel
from funnel import API,APIHandler,lifetime_job
import arm

class Stream:
    def __init__(self,body):
        self.body=body
        self.response=b''
    def recv(self,n):
        b,self.body=self.body[:n],self.body[n:]
        return b
    def sendall(self,b):self.response+=b
    def settimeout(self,t):pass

def via_api(state,path='/e',method='GET',auth='',body=b'',extra=b'',armed=True):
    request=f'{method} {path} HTTP/1.1\r\nHost: test.host\r\nX-Pulse-Key: {auth}\r\nContent-Length: {len(body)}\r\n'.encode()+extra+b'\r\n'+body
    sock=Stream(request)
    server=SimpleNamespace(state=state,site=state.funnel_site,armed=threading.Event())
    if armed:server.armed.set()
    APIHandler(sock,('127.0.0.1',8888),server)
    headers,data=sock.response.split(b'\r\n\r\n',1)
    return int(headers.split()[1]),data

def example():
    s=State(b'w'*32,'phone-key')
    s.configure('pc.private.ts.net')
    s.change_key(KEY)
    return s

class FunnelTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        self.exe=base/'PulsePC.exe'
        self.exe.write_bytes(b'MZ-test-only')
        self.reg=Startup(base/'home',base/'links')
        self.s=example()
        self.path=self.s.pairing().removeprefix(self.s.site)
        self.reg.set_funnel(self.s,True)
    def test_no_pairing(self):
        self.assertIsNone(self.s.pair_path)
        with self.assertRaises(ValueError):self.s.pairing()
        for path in ('/','/setup',self.path,self.path+'/app','/p','/v','/e/other','/e?foo=1'):
            self.assertEqual(via_api(self.s,path,auth=self.s.header),(404,b''))
            self.assertEqual(arm.http(self.s,path,auth=self.s.header),(404,b''))
        self.assertEqual(arm.http(self.s,auth=self.s.header),(404,b''))
    def test_auth(self):
        self.assertEqual(via_api(self.s,auth=''),(401,b''))
        self.assertEqual(via_api(self.s,auth='bad'),(401,b''))
        self.assertEqual(via_api(self.s,auth=self.s.header,extra=b'X-Pulse-Key: duplicate\r\n'),(401,b''))
        self.assertEqual(via_api(self.s,auth=self.s.header,armed=False),(404,b''))
        self.assertEqual(via_api(self.s,auth=self.s.header,method='PUT'),(404,b''))
        self.assertEqual(via_api(self.s,auth=self.s.header,method='POST',body=b'r'+b'0'*56),(400,b''))
        self.assertEqual(self.s.pending,'-')
    def test_valid_status_and_cancel(self):
        s=self.s
        s.sample((47,63,45))
        def transport(**kw):return via_api(s,**kw)
        def cmd(op,status=bytes(28)):
            query=packet(s,op,challenge=status[16:28],transport=transport)
            code,result=transport(method='POST',auth=s.header,body=query)
            self.assertEqual(code,200)
            self.assertEqual(transport(method='POST',auth=s.header,body=query)[0],409)
            return read(query,result)
        status=cmd(b'v')
        self.assertEqual(status[5:8],bytes([47,63,45]))
        pending=cmd(b'r',status)
        self.assertEqual(s.pending,'r')
        cmd(b'c',pending)
        self.assertEqual(s.pending,'-')
    def test_actual_watch_binary(self):
        w=arm.Watch()
        old=w.state.package
        w.state.switch(w.state.site)
        w.state.configure('pc.tail123.ts.net')
        self.assertEqual(w.state.package,old)
        with patch.object(arm,'http',via_api):
            w.run(5200);w.run(4600)
            self.assertIn('ТЕСТ  /  E2E',w.labels)
            w.tap(314,375);w.confirm()
            self.assertEqual(w.state.pending,'r')
            w.run(2010);w.tap(230,340)
            self.assertEqual(w.state.pending,'-')
    def test_mode_scope(self):
        self.reg.install(self.exe)
        s=self.s
        self.reg.remember(s)
        restored=example()
        self.assertFalse(self.reg.allowed(restored))
        restored.funnel_site=self.reg.funnel_site(restored)
        self.assertEqual(restored.funnel_site,s.site)
        self.assertTrue(self.reg.allowed(restored))
        with self.assertRaises(ValueError):restored.configure('different.private.ts.net')
        self.assertIsNone(self.reg.funnel_site(State(b'k'*32,s.header)))
        self.reg.mode.write_bytes(b'changed')
        self.assertIsNone(self.reg.funnel_site(s))
        self.reg.set_funnel(s,False)
        self.assertFalse(self.reg.grant.exists())
        self.assertIsNone(s.funnel_site)
        self.assertFalse(s.live)
        self.assertEqual(via_api(s,auth=s.header)[0],404)
        self.assertEqual(arm.http(s,auth=s.header)[0],200)
    def test_legacy_migration(self):
        old=Startup(self.reg.home,self.reg.folder)
        old.target=old.previous
        old.install(self.exe)
        self.assertFalse(self.reg.enabled())
        self.assertTrue(self.reg.registered(self.reg.previous))
        self.reg.install(self.exe)
        self.assertTrue(self.reg.enabled())
        self.assertFalse(old.enabled())
        self.assertEqual(self.reg.funnel_site(self.s),self.s.site)
    def test_ui_consent_and_revocation(self):
        s=self.s
        self.reg.set_funnel(s,False)
        self.reg.install(self.exe)
        self.reg.remember(s)
        root=tk.Tk();root.withdraw()
        with patch('main.load_folder',return_value=None),patch('main.power',side_effect=self.fail):
            app=App(root,s,self.reg)
            try:
                app.network_ready(s.site)
                self.assertTrue(s.live)
                with patch('main.messagebox.askyesno',return_value=False):
                    app.public.set(True);app.change_mode()
                    self.assertFalse(app.public.get())
                    self.assertIsNone(s.funnel_site)
                    self.assertTrue(s.live)
                with patch('main.messagebox.askyesno',return_value=True):
                    app.public.set(True);app.change_mode()
                self.assertEqual(s.funnel_site,s.site)
                self.assertFalse(s.live)
                self.assertFalse(self.reg.grant.exists())
                app.network_ready(s.site)
                app.pair();app.popup.withdraw()
                self.assertIsNone(s.pair_path)
                app.public.set(False);app.change_mode()
                self.assertIsNone(s.funnel_site)
                self.assertFalse(self.reg.mode.exists())
            finally:app.close()
    def test_loopback_only(self):
        s=self.s
        with API(s) as api:
            self.assertEqual(api.server_address[0],'127.0.0.1')
            worker=threading.Thread(target=api.serve_forever,args=(.05,),daemon=True)
            worker.start()
            try:
                for armed,expected in [(False,404),(True,200),(False,404)]:
                    if armed:api.armed.set()
                    else:api.armed.clear()
                    c=http.client.HTTPConnection(*api.server_address,timeout=2)
                    try:c.request('GET','/e',headers={'X-Pulse-Key':s.header})
                    except PermissionError as exc:
                        if getattr(exc,'winerror',0)==10013:self.skipTest('Host policy blocks even loopback client connections')
                        raise
                    response=c.getresponse()
                    self.assertEqual(response.status,expected)
                    self.assertEqual(len(response.read()),120 if armed else 0)
                    c.close()
            finally:api.shutdown();worker.join(2)
    def test_funnel_process_lifetime(self):
        child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(10)'],creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            job=lifetime_job(child)
            job.Close()
            child.wait(timeout=3)
            self.assertIsNotNone(child.returncode)
        finally:
            if child.poll() is None:child.terminate();child.wait()
    def test_cli_target(self):
        s=self.s
        t=Tunnel(s)
        with patch('windows.TAILSCALE') as exe,patch('windows.cli') as cli,patch('windows.subprocess.Popen') as popen,patch('windows.lifetime_job') as life:
            exe.is_file.return_value=True
            cli.side_effect=[{'BackendState':'Running','Self':{'DNSName':'pc.private.ts.net.'}},{}]
            proc=popen.return_value
            proc.stdout=['https://login.tailscale.com/f/funnel?node=TEST\n','Available on the internet:\n',s.site+'/\n']
            t.start()
            command=popen.call_args.args[0]
            self.assertEqual(command[1:3],['funnel','--https=8443'])
            self.assertNotIn('--bg',command)
            self.assertEqual(command[-1],f'http://127.0.0.1:{t.api.server_address[1]}')
            self.assertNotEqual(t.api.server_address[1],17452)
            self.assertEqual(t.logs.get_nowait()[0],'starting')
            self.assertEqual(t.logs.get_nowait()[0],'url')
            self.assertEqual(t.logs.get_nowait(),('ready',s.site))
            self.assertFalse(t.api.armed.is_set())
            life.return_value.Close.assert_called_once()
    def test_no_overwrite(self):
        t=Tunnel(self.s)
        with patch('windows.TAILSCALE') as exe,patch('windows.cli') as cli,patch('windows.subprocess.Popen') as popen:
            exe.is_file.return_value=True
            cli.side_effect=[{'BackendState':'Running','Self':{'DNSName':'pc.private.ts.net.'}},{'TCP':{'8443':{}}}]
            t.start()
            self.assertEqual(t.logs.get_nowait()[0],'failed')
            popen.assert_not_called()
if __name__=='__main__':unittest.main(verbosity=2)

