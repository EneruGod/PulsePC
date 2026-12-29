"""Local-only launch policy. The Windows desktop modes and app process calls are simulated."""
import ctypes,sys,tempfile,tkinter as tk,unittest,winreg
from pathlib import Path
from unittest.mock import patch,MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'agent'))
import programs as p
from main import App
from controls import APPS
from arm import Watch

class LaunchTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.items=[]
        for i in range(6):
            exe=Path(temp.name)/f'Demo {i}.exe'
            exe.write_bytes(b'MZ'+bytes([i]))
            self.items.append(p.inspect_program(exe,f'Game{i}'))
        self.items=tuple(self.items)
        self.w=Watch()
        self.s=self.w.state
        self.s.set_programs(self.items)
        self.s.launcher=p.start
        self.runapp=self.mock('programs.subprocess.Popen')
        self.openapp=self.mock('programs.os.startfile')
        self.unlocked=self.mock('programs.interactive',return_value=True)
    def mock(self,name,**kw):
        m=patch(name,**kw)
        self.addCleanup(m.stop)
        return m.start()
    def ui(self):
        root=tk.Tk()
        root.withdraw()
        with patch('main.load_folder',return_value=None):
            app=App(root,self.s)
        self.addCleanup(app.close)
        app.network_ready(self.s.site)
        app.page('Программы')
        root.after_cancel(app.tick_id);app.refresh()
        return app
    def test_windows_desktop_policies(self):
        token=MagicMock()
        key=MagicMock()
        with patch('programs.ctypes.windll.shell32.IsUserAnAdmin',return_value=True) as admin, \
             patch('programs.win32security.OpenProcessToken',return_value=token), \
             patch('programs.win32security.GetTokenInformation',return_value=1) as level, \
             patch('programs.winreg.OpenKey',return_value=key), \
             patch('programs.winreg.QueryValueEx',return_value=(0,winreg.REG_DWORD)) as policy:
            self.assertEqual(p.desktop_mode(),p.FULL_DESKTOP)
            level.return_value=2
            self.assertEqual(p.desktop_mode(),p.ELEVATED)
            level.return_value=1;policy.return_value=(1,winreg.REG_DWORD)
            self.assertEqual(p.desktop_mode(),p.ELEVATED)
            policy.side_effect=OSError()
            self.assertEqual(p.desktop_mode(),p.ELEVATED)
            admin.return_value=False
            self.assertEqual(p.desktop_mode(),p.STANDARD)
    def test_full_desktop_requires_exact_local_selection(self):
        self.mock('programs.desktop_mode',return_value=p.FULL_DESKTOP)
        a,b=self.items[:2]
        with self.assertRaises(PermissionError):p.start(a)
        with self.assertRaises(PermissionError):p.start(a,approved=(b,))
        self.runapp.assert_not_called()
        p.start(a,approved=(a,))
        self.runapp.assert_called_once_with([a.path],executable=a.path,shell=False,cwd=str(Path(a.path).parent),close_fds=True)
        Path(a.path).write_bytes(b'MZ modified')
        with self.assertRaises(PermissionError):p.start(a,approved=(a,))
        self.assertEqual(self.runapp.call_count,1)
    def test_explicit_elevation_is_still_denied(self):
        self.mock('programs.desktop_mode',return_value=p.ELEVATED)
        with self.assertRaises(PermissionError):p.start(self.items[0],approved=self.items)
        with self.assertRaises(PermissionError):p.open_here(self.items[0])
        self.runapp.assert_not_called()
        self.openapp.assert_not_called()
    def test_encrypted_watch_subset_page_and_launch(self):
        self.mock('programs.desktop_mode',return_value=p.FULL_DESKTOP)
        self.s.approve_session(self.items[1:5])
        w=self.w
        w.tap(233,310);w.tap(322,150)
        self.assertIn('Game1',w.labels)
        self.assertNotIn('Game0',w.labels)
        w.tap(330,330)
        self.assertIn('Game4',w.labels)
        self.assertNotIn('Game5',w.labels)
        w.tap(190,134);w.run(350);w.tap(233,270)
        self.assertEqual(self.runapp.call_args.args[0],[self.items[4].path])
        self.assertEqual(self.runapp.call_count,1)
    def test_revoke_on_edit_lock_or_disconnect(self):
        for op in (lambda:self.s.set_programs(self.items[::-1]),self.s.reset_controls,
                   lambda:self.s.enable(APPS,False),lambda:self.s.switch(self.s.site)):
            self.s.approve_session(self.items[:2])
            op()
            self.assertFalse(self.s.access()&APPS)
            self.assertIsNone(self.s.approved)
            self.assertFalse(self.s.visible_programs())
        self.runapp.assert_not_called()
    def test_consent_change_invalidates_pending_tap(self):
        self.mock('programs.desktop_mode',return_value=p.FULL_DESKTOP)
        self.s.approve_session(self.items[:3])
        w=self.w
        w.tap(233,310);w.tap(322,150);w.tap(190,134);w.run(350)
        self.s.approve_session(self.items[3:])
        w.tap(233,270)
        self.runapp.assert_not_called()
    def test_locked_session_blocks_even_locally_approved(self):
        self.mock('programs.desktop_mode',return_value=p.FULL_DESKTOP)
        self.unlocked.side_effect=[True,False]
        with self.assertRaises(PermissionError):p.start(self.items[0],approved=self.items)
        self.runapp.assert_not_called()
    def test_watch_cannot_request_uac(self):
        self.mock('programs.desktop_mode',return_value=p.STANDARD)
        self.runapp.side_effect=ctypes.WinError(740)
        self.s.enable(APPS,True)
        w=self.w
        w.tap(233,310);w.tap(322,150);w.tap(190,134);w.run(350);w.tap(233,270)
        self.openapp.assert_not_called()
        self.assertIn('740',self.s.app_message)
        self.assertIn('Game0',self.s.app_message)
        self.assertTrue(self.s.app_failed)
        app=self.ui()
        with patch('main.messagebox.askyesno',return_value=False):app.open_selected()
        self.openapp.assert_not_called()
        with patch('main.messagebox.askyesno',return_value=True):app.open_selected()
        self.openapp.assert_called_once_with(self.items[0].path,'open',cwd=str(Path(self.items[0].path).parent))
    def test_no_retry_for_access_denied(self):
        self.mock('programs.desktop_mode',return_value=p.STANDARD)
        self.runapp.side_effect=ctypes.WinError(5)
        with self.assertRaises(OSError):p.open_here(self.items[0])
        self.openapp.assert_not_called()
    def test_cancel_and_confirm_selection(self):
        self.mock('programs.desktop_mode',return_value=p.FULL_DESKTOP)
        app=self.ui()
        box,var=app.toggles[APPS]
        with patch.object(app,'choose_session_apps',return_value=()):box.invoke()
        self.assertFalse(var.get() or self.s.access())
        with patch.object(app,'choose_session_apps',return_value=self.items[2:4]):box.invoke()
        self.assertTrue(var.get())
        self.assertEqual(self.s.visible_programs(),self.items[2:4])
        box.invoke()
        self.assertFalse(self.s.visible_programs())
        self.runapp.assert_not_called()
    def test_dll_search_restored_on_error(self):
        self.mock('programs.desktop_mode',return_value=p.STANDARD)
        self.runapp.side_effect=ctypes.WinError(5)
        def dll_path():
            buf=ctypes.create_unicode_buffer(32768)
            ctypes.windll.kernel32.GetDllDirectoryW(len(buf),buf)
            return buf.value
        old=dll_path()
        with patch.object(sys,'frozen',True,create=True):
            with self.assertRaises(OSError):p.start(self.items[0])
        self.assertEqual(dll_path(),old)

if __name__=='__main__':unittest.main(verbosity=2)

