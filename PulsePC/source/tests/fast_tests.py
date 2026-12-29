"""PulseFrames and synthetic PresentMon data. No actual input."""
import sys,os,time,hmac,struct,unittest,tempfile
from pathlib import Path
from unittest.mock import patch,MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'agent'))
import capture
from performance import FrameReader
class Frames(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.log=Path(t.name)/'test.csv'
        self.reader=FrameReader()

    def test_growing_with_frozen_timestamp(self):
        p=self.log
        p.write_text('Application,ProcessID,MsBetweenPresents\napp,4,8\n')
        os.utime(p,(1,1))
        self.assertIsNone(self.reader.read(p,wall=80,clock=0)[0])
        with p.open('a') as f:f.write('app,4,8\napp,4,8\n')
        os.utime(p,(1,1))
        self.assertEqual(self.reader.read(p,wall=90,clock=10)[0],125)
        self.assertIsNone(self.reader.read(p,wall=96,clock=16)[0])

    def test_v2_frame_time_and_swapchains(self):
        self.log.write_text('Application,ProcessID,SwapChainAddress,CPUFrameTime\n'+
            'game,2,A,6.25\ngame,2,B,42\n'*2+'game,2,A,6.25\npartial')
        self.assertEqual(self.reader.read(self.log)[0],160)

    def test_localized_csv(self):
        self.log.write_text('sep=;\nProcessID;Frame Time [ms]\n'+'8;12,5\n'*4,encoding='utf-8-sig')
        self.assertEqual(self.reader.read(self.log)[0],80)
    def test_direct_fps_column(self):
        self.log.write_text('ProcessID\tFPS\n'+'7\t144\n'*5)
        self.assertEqual(self.reader.read(self.log)[0],144)
    def test_errors_are_actionable(self):
        self.assertIn('жду CSV',self.reader.read(self.log)[1])
        self.log.write_text('Time,CPU\n1,44\n')
        self.assertIn('нет интервалов',self.reader.read(self.log)[1])
    def test_counter_executable(self):
        capture.self_test()
    def test_no_launch_without_matching_helper(self):
        with patch.object(capture,'verified',return_value=False),patch.object(capture.shell,'ShellExecuteEx') as exe:
            with self.assertRaises(ValueError):capture.Capture(('example',9,0),True)
            exe.assert_not_called()
    def test_only_selected_process_default_unprivileged(self):
        import psutil
        p=psutil.Process()
        fake=MagicMock()
        with patch.object(capture.shell,'ShellExecuteEx',return_value={'hProcess':fake}) as exe:
            job=capture.Capture(('example',p.pid,p.create_time()))
            self.assertEqual(exe.call_args.kwargs['lpVerb'],'open')
            self.assertEqual(exe.call_args.kwargs['lpParameters'].split()[0],str(p.pid))
            struct.pack_into('<iii',job.mem,4,125,1,1)
            self.assertEqual(job.sample()[0],125)
            job.close()
            self.assertTrue(job.mem.closed)
if __name__=='__main__':unittest.main(verbosity=2)
