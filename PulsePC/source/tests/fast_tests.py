"""Delayed FMC responses, a simulated PC and synthetic PresentMon data. No actual input."""
import sys,os,time,hmac,struct,unittest,tempfile
from pathlib import Path
from unittest.mock import patch,MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'agent'))
import arm,capture
from controls import DESKTOP
from performance import FrameReader
from funnel_tests import via_api

class Fast(unittest.TestCase):
    def pad(self,long=False):
        w=arm.Watch(minor=3,long=long)
        s=w.state
        self.actions=[]
        s.enable(DESKTOP,True)
        s.executor=lambda *args:self.actions.append(args)
        w.run(5150);w.tap(233,394);w.tap(322,157)
        self.assertIn('ТАЧПАД',w.labels)
        return w

    def slow(self,w):
        transport=w.service
        replies=[]
        def delayed(packet):
            self.packets.append(packet)
            transport(packet)
            if w.inbox:
                replies.append(w.inbox)
                w.inbox=[]
        self.packets=[]
        w.service=delayed
        def ack(ms):
            w.inbox+=replies.pop(0)
            w.run(ms)
        return replies,ack

    def test_pipeline_and_bounded_queue(self):
        w=self.pad()
        replies,ack=self.slow(w)
        w.run(5,(1,100,170))
        w.run(12,(12,111,170))
        self.assertEqual(len(replies),1)
        self.assertEqual(len(replies[0]),1)
        self.assertEqual(len(self.packets),1)
        self.assertEqual(len(w.posts[0]),35)
        self.assertEqual(self.actions,[('m',22,0)])
        w.run(38,(12,127,170))
        self.assertEqual(len(replies),2)
        for x in range(132,303,5):w.run(5,(12,x,170))
        w.run(9,(2,304,170))
        self.assertEqual(len(w.posts),2)
        ack(30)
        self.assertEqual(len(w.posts),3)
        ack(50);ack(200)
        self.assertEqual(sum(a[1] for a in self.actions),408)
        self.assertTrue(any('RTT' in s for s in w.labels))
        self.assertFalse(replies)

    def test_no_delayed_click_after_timeout(self):
        w=self.pad()
        replies,ack=self.slow(w)
        w.run(10,(1,100,185));w.run(20,(2,155,185));w.tap(115,327)
        self.assertEqual(len(w.posts),1)
        w.run(2800);ack(10)
        self.assertEqual(self.actions,[('m',110,0)])
        self.assertEqual(len(w.posts),1)

    def test_slow_phone_coalesces_to_one_outstanding(self):
        w=self.pad()
        replies,ack=self.slow(w)
        w.run(5,(1,100,170));w.run(20,(2,111,170));ack(420)
        self.assertTrue(any('420 ms' in s for s in w.labels))
        w.snap('rtt')
        w.run(10,(1,150,180));w.run(15,(12,165,180))
        w.run(60,(12,187,180));w.run(40,(2,200,180))
        self.assertEqual(len(replies),1)
        ack(310);ack(420)
        self.assertEqual(self.actions,[('m',22,0),('m',30,0),('m',70,0)])

    def test_queued_click_after_motion(self):
        w=self.pad()
        replies,ack=self.slow(w)
        w.run(10,(1,100,185));w.run(20,(2,155,185));w.tap(115,327)
        self.assertEqual(len(w.posts),1)
        ack(80);ack(80)
        self.assertEqual([x[0] for x in self.actions],['m','l'])
        self.assertEqual([len(x) for x in w.posts],[35,65])

    def test_no_old_deltas_after_long_lag(self):
        w=self.pad()
        replies,ack=self.slow(w)
        w.run(10,(1,100,180))
        for x in (123,144,157):w.run(40,(12,x,180))
        w.run(10,(2,160,180));ack(580);ack(50)
        self.assertEqual(len(w.posts),2)
        self.assertEqual(sum(a[1] for a in self.actions),88)

    def test_compact_legacy_server_fallback(self):
        w=self.pad()
        real=arm.http
        def old(s,path,method,auth,body):
            if len(body)==35:return 400,b''
            return real(s,path,method,auth,body)
        with patch.object(arm,'http',old):
            w.run(10,(1,100,185));w.run(20,(2,155,185))
            w.run(5000)
            w.run(10,(1,100,185));w.run(20,(2,165,185))
        self.assertEqual(self.actions,[('m',130,0)])
        self.assertEqual([len(x) for x in w.posts],[35,65])

    def test_long_host_and_authenticated_funnel(self):
        w=self.pad(True)
        s=w.state
        s.switch(s.site);s.enable(DESKTOP,True)
        with patch.object(arm,'http',via_api):
            w.run(4100)
            w.run(10,(1,150,182));w.run(57,(2,111,198))
        self.assertEqual(self.actions,[('m',-78,32)])
        self.assertEqual(via_api(s,'/v','POST',s.header,w.posts[0])[0],409)
        self.assertEqual(via_api(s,'/v','POST','bad',w.posts[0])[0],401)
        self.assertEqual(via_api(s,'/p','POST',s.header,w.posts[0])[0],400)

    def test_motion_validation(self):
        w=self.pad();s=w.state
        nonce=bytes.fromhex(s.status(True)[15:39].decode())
        def send(serial,x=7,y=10,sign=True):
            data=b'M'+nonce+struct.pack('>Hhh',serial,x,y)
            tag=hmac.digest(s.key,data,'sha256')[:16] if sign else b'0'*16
            return arm.http(s,'/v','POST',s.header,data+tag)[0]
        self.assertEqual(send(1,sign=False),403)
        self.assertEqual(send(1,x=1050),400)
        self.assertEqual(send(2),204)
        self.assertEqual(send(1),409)
        self.assertEqual(send(2),409)
        w.now+=7100
        self.assertEqual(send(3),409)
        nonce=bytes.fromhex(s.status(True)[15:39].decode())
        s.reset_controls()
        self.assertEqual(send(1),409)
        nonce=bytes.fromhex(s.status(True)[15:39].decode())
        self.assertEqual(send(1),423)
        self.assertEqual(len(self.actions),1)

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
