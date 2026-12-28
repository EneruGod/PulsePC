"""Congested FMC link and direct frame reader. No live input, privileges or game required."""
import sys,unittest,struct,hmac
from pathlib import Path
from unittest.mock import patch,MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'agent'))
import arm,capture,controls
from controls import DESKTOP,MEDIA
from fast_tests import Fast as _Fast
from funnel_tests import via_api
from remote_tests import command

class Beta3(unittest.TestCase):
    pad=_Fast.pad
    slow=_Fast.slow
    def test_one_point_after_drag(self):
        w=self.pad()
        w.tap(287,57)
        w.run(5,(1,99,150))
        for x in range(100,300,10):w.run(60,(12,x,206))
        self.assertFalse(w.posts)
        w.run(25,(2,299,226))
        self.assertEqual(self.actions,[('q',7000,6944)])
        self.assertEqual(len(w.posts),1)
        w.snap('point')
        w.tap(98,320)
        self.assertEqual(self.actions[-1],('l',0,0))
        w.tap(146,56);w.run(10,(1,111,190));w.run(50,(2,123,190))
        self.assertEqual(self.actions[-1],('m',24,0))
    def test_point_corners_and_no_implicit_click(self):
        w=self.pad();w.tap(295,62)
        w.tap(68,126);w.tap(398,270)
        self.assertEqual(self.actions,[('q',0,0),('q',10000,10000)])
        a=controls.events('q',10000,5000)
        self.assertEqual(len(a),1)
        self.assertEqual((a[0].data.mouse.flags,a[0].data.mouse.dx,a[0].data.mouse.dy),(0x8001,65535,32768))
        for x in (-1,10001):
            with self.assertRaises(ValueError):controls.events('q',x,50)
    def test_funnel_1200ms_only_newest_point(self):
        w=self.pad();w.tap(289,56)
        replies,ack=self.slow(w)
        w.tap(140,167)
        w.tap(180,172);w.tap(260,188);w.tap(398,270)
        self.assertEqual(len(replies),1)
        ack(990);ack(1200)
        self.assertEqual(len(self.actions),2)
        self.assertEqual(self.actions[-1],('q',10000,10000))
        self.assertTrue(any('1200 ms' in l for l in w.labels))
        self.assertFalse(replies)
    def test_point_authentication_and_revocation(self):
        w=self.pad();s=w.state;s.switch(s.site);s.enable(DESKTOP,True)
        with patch.object(arm,'http',via_api):
            w.run(4050);w.tap(302,59);w.tap(233,198)
        self.assertEqual(self.actions,[('q',5000,5000)])
        def send(pkt):return via_api(s,'/v','POST',s.header,pkt)[0]
        self.assertEqual(send(w.posts[-1]),409)
        self.assertEqual(send(b'M'+w.posts[-1][1:]),403)
        nonce=s.status(True)[15:39]
        self.assertEqual(send(command(s,'q',nonce,5000,5000)),400)
        raw=b'P'+bytes.fromhex(s.status(True)[15:39].decode())+struct.pack('>Hhh',1,12,10000)
        s.enable(DESKTOP,False)
        self.assertEqual(send(raw+hmac.digest(s.key,raw,'sha256')[:16]),409)
        self.assertEqual(len(self.actions),1)
    def test_caps_and_pc_medians(self):
        w=self.pad();w.tap(233,394)
        replies,ack=self.slow(w)
        w.tap(280,70)
        for i,(phone,full) in enumerate(((95,1180),(78,1200),(102,1290))):
            if i:w.run(120)
            self.assertEqual(self.packets[-1][4],1)
            ack(phone)
            self.assertEqual(self.packets[-1][4],0x40)
            ack(full)
            w.run(120)
            self.assertEqual(self.packets[-1][4],0x41)
            ack((542,690,410)[i])
        self.assertTrue(any('95 ms' in l for l in w.labels))
        self.assertTrue(any('1200 ms' in l for l in w.labels))
        self.assertTrue(any('542 ms' in l for l in w.labels))
        self.assertEqual([p[:1] for p in w.posts],[b'T']*3)
        self.assertFalse(self.actions)
        w.snap('link')
        w.tap(233,394)
        self.assertIn('ТАЧПАД',w.labels)
    def test_no_timeout_for_controls(self):
        w=self.pad();s=w.state
        s.enable(MEDIA,True)
        w.now+=86400000
        self.assertEqual(s.access(),MEDIA|DESKTOP)
        s.enable(MEDIA,False)
        self.assertEqual(s.access(),DESKTOP)
        s.reset_controls()
        self.assertFalse(s.access())
    def test_mapping_stale_and_stop(self):
        import psutil
        p=psutil.Process()
        fake=MagicMock()
        with patch.object(capture.shell,'ShellExecuteEx',return_value={'hProcess':fake}):
            job=capture.Capture(('StarRail.exe',p.pid,p.create_time()))
            self.assertIsNone(job.sample()[0])
            struct.pack_into('<iii',job.mem,4,60,1,job.beat)
            self.assertEqual(job.sample()[0],60)
            for _ in range(6):job.sample()
            self.assertIsNone(job.sample()[0])
            job.close()
            self.assertTrue(job.mem.closed)
    def test_hoyoplay_not_the_game(self):
        with patch.object(capture.shell,'ShellExecuteEx') as launch:
            with self.assertRaises(ValueError):capture.Capture(('HYP.exe',21,100),True)
            launch.assert_not_called()
        self.assertIn('starrail.exe',capture.HONKAI)
        self.assertIn('bh3.exe',capture.HONKAI)
        self.assertIn('ETW',capture.explanation(5))

del _Fast
if __name__=='__main__':unittest.main(verbosity=2)

