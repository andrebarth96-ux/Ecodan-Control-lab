"""Offline simulation tests for independent analysis/storage logic."""
import importlib.util
import pathlib
import tempfile
import unittest
import sqlite3
spec=importlib.util.spec_from_file_location('engine', pathlib.Path(__file__).parent/'custom_components/ecodan_control_lab/engine.py')
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
BASE=1_800_000_000

def sample(t,hz=24,mode='Heating',quality='recording',stale=(),defrost='Off',dhw=0,flow=32,target=30,fault='Normal'):
    return {'t':BASE+t,'online':quality!='offline','valid':quality=='recording','quality':quality,'v':dict(hz=hz,mode=mode,defrost=defrost,dhw=dhw,flow=flow,ret=28,target=target,buffer=30,rate=11,outside=1,power=500,fault=fault,error='Normal',refr_fault='Normal'),'stale':list(stale),'age_s':{},'units':{}}
class TestEngine(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=self.tmp.name+'/test.sqlite3';self.e=m.Engine(self.path)
    def tearDown(self): self.tmp.cleanup()
    def heat(self):
        self.e.process(sample(0,0,'Standby'))
        for t in range(5,335,5): self.e.process(sample(t,flow=30+t/100))
    def stop(self,variant=None):
        self.e.process(sample(335,0,'Standby'))
        for t in range(340,460,5): self.e.process(variant(t) if variant else sample(t,0,'Standby'))
        return self.e.summary(BASE+455)
    def test_candidate(self):
        self.heat();r=self.stop();self.assertEqual(r['candidates_24h'],1);self.assertEqual(r['excluded_24h'],0);e=r['events'][0];self.assertEqual(e['hz'],24);self.assertGreater(e['rise'],2);self.assertEqual(e['run_s'],330)
        d=self.e.export(BASE+455,1);self.assertEqual(len(d['events']),1);self.assertGreaterEqual(len(d['events'][0]['pre']),58);self.assertGreaterEqual(len(d['events'][0]['post']),24)
    def test_defrost(self):
        self.heat();r=self.stop(lambda t:sample(t,60,'Defrosting',defrost='Defrosting'));self.assertEqual(r['candidates_24h'],0);self.assertEqual(r['excluded_24h'],1);self.assertEqual(r['events'][0]['reason'],'defrost_dhw_or_other_mode')
    def test_dhw(self):
        self.heat();r=self.stop(lambda t:sample(t,45,'DHW',dhw=1));self.assertEqual(r['candidates_24h'],0);self.assertEqual(r['excluded_24h'],1)
    def test_offline(self):
        self.heat();r=self.stop(lambda t:sample(t,0,'Standby',quality='offline'));self.assertEqual(r['candidates_24h'],0);self.assertEqual(r['events'][0]['reason'],'data_gap')
    def test_fault(self):
        self.heat();r=self.stop(lambda t:sample(t,0,'Standby',fault='E6'));self.assertEqual(r['events'][0]['reason'],'fault')
    def test_short_history(self):
        for t in range(300,335,5):self.e.process(sample(t))
        r=self.stop();self.assertEqual(r['candidates_24h'],0);self.assertEqual(r['events'][0]['reason'],'insufficient_pre_history')
    def test_no_false_stop_on_gap(self):
        self.heat();self.e.process(sample(335,0,'Standby',quality='offline',stale=('hz',)));self.e.process(sample(400,0,'Standby'));self.assertFalse(self.e.pending);self.assertEqual(self.e.summary(BASE+400)['candidates_24h'],0)
    def test_offline_throttle(self):
        for t in range(0,125,5): self.e.process(sample(t,quality='offline'))
        r=self.e.summary(BASE+125);self.assertEqual(r['samples_24h'],3);self.assertEqual(r['valid_24h'],0)
    def test_stable_and_trend(self):
        self.heat();r=self.e.process(sample(335,flow=34));self.assertEqual(r['stable_hz'],24);self.assertGreater(r['rise_k_min'],0.1);self.assertIn('Hypothese',r['shadow'])
    def test_learn_and_restart(self):
        for t in range(0,2400,5):self.e.process(sample(t))
        r=self.e.summary(BASE+2400);self.assertGreaterEqual(r['stable_points_7d'],30);self.assertEqual(r['observed_low_hz'],24)
        e=m.Engine(self.path);self.assertEqual(e.summary(BASE+2400)['observed_low_hz'],24);self.assertGreater(e.summary(BASE+2400)['samples_24h'],400)
    def test_retention(self):
        self.e.process(sample(0));self.e.process(sample(8*86400));
        with sqlite3.connect(self.path) as db:self.assertEqual(db.execute('SELECT count(*) FROM samples').fetchone()[0],1)
    def test_stale(self):
        s=sample(0,quality='waiting_fresh_data',stale=('hz','flow'));self.assertEqual(m.phase(s),'gap');self.assertIsNone(m.val(s,'hz'))
if __name__=='__main__':unittest.main(verbosity=2)
