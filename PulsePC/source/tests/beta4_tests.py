"""Exercise the shipped ARM program and both HTTP handlers without Windows input."""
import hmac
import struct
import unittest
from unittest.mock import patch

import fast_tests
import arm
from controls import DESKTOP
from funnel_tests import via_api


class AdaptivePad(unittest.TestCase):
    pad=fast_tests.Fast.pad
    slow=fast_tests.Fast.slow

    def prime(self,ms):
        w=self.pad()
        replies,ack=self.slow(w)
        w.run(10,(1,100,170))
        w.run(20,(2,111,170))
        ack(ms)
        self.actions.clear()
        return w,replies,ack

    def diagnose(self,w,ack,delays):
        for i,delay in enumerate(delays):
            if i:w.run(120)
            self.assertEqual(self.packets[-1][4],1)
            ack(102)
            self.assertEqual(self.packets[-1][4],0x40)
            ack(542)
            w.run(120)
            self.assertEqual(self.packets[-1][4],0x41)
            ack(delay)
        self.assertIn('ПОВТОРИТЬ',w.labels)

    def test_whole_short_swipe_on_release(self):
        for ms in (480,542,1200):
            with self.subTest(ms=ms):
                w,q,ack=self.prime(ms)
                w.run(0,(1,100,180))
                for x in (110,130,160,185):
                    w.run(25,(12,x,180))
                    self.assertFalse(q)
                self.assertIn('СВАЙП',w.labels)
                if ms==542:w.snap('swipe')
                w.run(25,(2,200,180))
                self.assertEqual(self.actions,[('m',200,0)])
                ack(ms)
                self.assertFalse(q)
                self.assertEqual(len(self.actions),1)

    def test_auto_recovery_and_gesture_latching(self):
        w,q,ack=self.prime(542)
        w.run(1,(1,160,180));w.run(35,(2,130,185));ack(390)
        self.assertIn('СВАЙП',w.labels)
        w.run(1,(1,160,180));w.run(25,(2,130,185))
        w.run(10,(1,110,190));w.run(40,(12,150,185))
        ack(100) # The fast response arrives while the next finger is down.
        w.run(50,(12,168,190))
        self.assertFalse(q)
        w.run(10,(2,170,178));ack(200)
        self.assertEqual(self.actions[-1],('m',120,-24))
        self.assertIn('ТАЧПАД',w.labels)
        w.run(5,(1,170,150));w.run(25,(12,181,160))
        self.assertEqual(self.actions[-1],('m',22,20))

    def test_link_median_drives_first_gesture(self):
        w=self.pad();w.tap(233,394)
        q,ack=self.slow(w);w.tap(280,70)
        self.diagnose(w,ack,(610,520,87))
        self.assertTrue(any('520 ms' in l for l in w.labels))
        self.assertFalse(self.actions)
        w.tap(233,394);w.tap(322,157)
        self.assertIn('СВАЙП',w.labels)
        w.run(10,(1,230,200));w.run(40,(12,147,180))
        self.assertFalse(q)
        w.run(20,(2,137,174))
        self.assertEqual(self.actions,[('m',-186,-52)])

    def test_force_swipe_and_reset_after_retest(self):
        w=self.pad();w.tap(233,394)
        q,ack=self.slow(w);w.tap(280,70)
        self.diagnose(w,ack,(90,123,1100))
        w.tap(311,283);w.tap(233,394);w.tap(322,157)
        self.assertIn('СВАЙП',w.labels)
        w.run(10,(1,100,180));w.run(30,(12,140,170))
        self.assertFalse(q)
        w.run(10,(2,155,168));ack(110)
        self.assertIn('СВАЙП',w.labels)
        w.tap(233,394);w.tap(280,70)
        self.diagnose(w,ack,(140,130,540))
        w.tap(233,340);self.diagnose(w,ack,(200,210,220))
        w.tap(155,284);w.tap(233,394);w.tap(322,157)
        self.assertIn('ТАЧПАД',w.labels)
        self.assertEqual(self.actions,[('m',110,-24)])

    def test_pause_discards_swipe(self):
        w,q,ack=self.prime(1200)
        w.run(10,(1,110,180));w.run(40,(12,210,192))
        w.run(20,(5,0,0));w.run(20,(6,0,0))
        ack(100);w.run(100,(2,230,195));w.run(1250)
        self.assertFalse(self.actions)

    def test_click_drag_and_absolute_are_separate(self):
        w,q,ack=self.prime(542)
        w.tap(113,169);ack(530)
        w.run(10,(1,120,190));w.run(570,(2,120,190));ack(500)
        w.run(5,(1,125,155));w.run(660,(12,135,150));w.run(60,(2,140,170));ack(540)
        w.tap(285,55);w.tap(233,198);ack(520)
        self.assertEqual(self.actions,[('l',0,0),('j',0,0),('g',30,30),('q',5000,5000)])

    def test_diagnostic_without_input_permission(self):
        w=self.pad(True);s=w.state;s.switch(s.site)
        with patch.object(arm,'http',via_api):
            w.run(4300);w.tap(233,394)
            q,ack=self.slow(w);w.tap(280,70)
            self.diagnose(w,ack,(508,510,512))
            w.tap(233,394);w.tap(322,157);w.tap(122,195)
        self.assertEqual([p[:1] for p in w.posts],[b'T']*3)
        self.assertTrue(all(len(p)==35 and not any(p[15:19]) for p in w.posts))
        self.assertFalse(self.actions)
        self.assertFalse(s.access()&DESKTOP)

    def test_probe_validation_and_replay(self):
        for backend in (arm.http,via_api):
            w=self.pad();s=w.state
            if backend==via_api:s.switch(s.site)
            s.enable(DESKTOP,False)
            nonce=bytes.fromhex(s.status(True)[15:39].decode())
            def packet(seq,x=0):
                data=b'T'+nonce+struct.pack('>Hhh',seq,x,0)
                return data+hmac.digest(s.key,data,'sha256')[:16]
            def send(body,auth=s.header):
                return backend(s,'/v','POST',auth,body)[0]
            a=packet(1)
            self.assertEqual(send(a,'bad'),401)
            self.assertEqual(send(b'M'+a[1:]),403)
            self.assertEqual(send(packet(1,1)),400)
            self.assertEqual(send(a),204)
            self.assertEqual(send(a),409)
            w.now+=7100
            self.assertEqual(send(packet(2)),409)
            self.assertFalse(self.actions)
            self.assertFalse(s.access()&DESKTOP)

    def test_beta3_server_fails_without_faking_a_measurement(self):
        w=self.pad();real=arm.http
        def previous(s,path,method,auth,body):
            if body[:1]==b'T':return 400,b''
            return real(s,path,method,auth,body)
        with patch.object(arm,'http',previous):
            w.tap(233,394);w.tap(280,70);w.run(120)
            self.assertIn('Ошибка ответа',w.labels)
            w.run(4500);self.assertIn('СВЯЗЬ',w.labels)
            self.assertFalse(self.actions)

if __name__=='__main__':unittest.main(verbosity=2)

