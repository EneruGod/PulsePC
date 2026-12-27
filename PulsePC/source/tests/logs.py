from pathlib import Path
import tempfile, os, sys, unittest, time, threading
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'agent'))
from sensor_log import read_local,save_folder,load_folder,NONE
from windows import poll
from core import State
HEADER=('\ufeff,/intelcpu/0/temperature/0,/gpu-nvidia/0/temperature/1,'
        '/nvme/0/temperature/0,/intelcpu/0/load/0\r\n'
        'Time,"CPU Package","GPU Core","Temperature, Drive","CPU Total"\r\n')
SAMPLE='12/27/2026 21:00:04,54.1,62.9,37,97\r\n'
class Logs(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.folder=Path(td.name)
        self.log=self.folder/'LibreHardwareMonitorLog-2026-12-27-1.csv'
        self.log.write_bytes((HEADER+SAMPLE).encode())
    def test_partial(self):
        with self.log.open('ab') as f:f.write(b'12/27/2026 21:00:09,100,100,')
        self.assertEqual(read_local(self.folder)[0],(54,63,37))
    def test_rotation(self):
        p=self.folder/'LibreHardwareMonitorLog-2026-12-28.csv'
        p.write_bytes((HEADER+SAMPLE.replace('54.1','65').replace('62.9','')).encode())
        now=time.time()
        os.utime(self.log,(now-5,now-5))
        self.assertEqual(read_local(self.folder,now)[0],(65,None,37))
        self.assertEqual(read_local(self.folder,now+20)[0],NONE)
    def test_long_log(self):
        self.log.write_bytes((HEADER+SAMPLE*10000+SAMPLE.replace('54.1','72')).encode())
        self.assertEqual(read_local(self.folder)[0],(72,63,37))
    def test_header_only(self):
        self.log.write_bytes(HEADER.encode())
        self.assertEqual(read_local(self.folder)[0],NONE)
    def test_save(self):
        with patch.dict(os.environ,{'LOCALAPPDATA':str(self.folder)}):
            save_folder(self.folder)
            self.assertEqual(load_folder(),self.folder)
    def test_no_web(self):
        state=State(b'k'*32,'test')
        state.folder=self.folder
        stop=threading.Event()
        with patch('windows.legacy') as legacy,patch.object(stop,'wait',side_effect=lambda n:stop.set()):
            poll(state,stop)
            legacy.assert_not_called()
        self.assertEqual(state.readings(),(54,63,37))
        self.assertIn('CSV',state.sensor_msg)
if __name__=='__main__':unittest.main(verbosity=2)

