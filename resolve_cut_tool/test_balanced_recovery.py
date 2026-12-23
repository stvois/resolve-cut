import ast
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from . import balanced_recovery as b,color_metrics as metrics,skin_tone as skin
from .web_catalog import Store
from .web_jobs import run_worker


class Clip:
    def __init__(self):self.values=b.cdl([[0.,0.]]*3);self.renders=[]
    def SetCDL(self,values):self.values=values.copy();return True
    def GetCDL(self,_):return self.values.copy()


class BalancedTests(unittest.TestCase):
    def test_version1_recovery_function_ast_is_unchanged(self):
        path=Path(__file__).with_name('native_grade.py')
        tree=ast.parse(path.read_text(encoding='utf-8'))
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='recover_tones')
        self.assertEqual(hashlib.sha256(ast.dump(node,include_attributes=False).encode()).hexdigest(),
                         '75010757a2fd3f0bf87efc3062b4a0701b8f0ec65abfd31ed3df6afbcdc1d195')

    def images(self,pixels):return [bytes(v for pixel in pixels for v in pixel)]*5
    def fit(self,source,floats,**kwargs):
        clip=Clip()
        def render():
            slope=list(map(float,clip.values['Slope'].split()));offset=list(map(float,clip.values['Offset'].split()))
            clip.renders.append((clip.values['Slope'],clip.values['Offset']))
            return self.images([tuple(max(0,min(255,round(v*slope[c]+255*offset[c]))) for c,v in enumerate(p)) for p in floats])
        auto=render();clip.renders.clear()
        result=b.recover(clip,1,self.images(source),auto,render,metrics,**kwargs)
        return result,clip

    def test_gray_steps_preserve_neutral_direction_and_bound_search(self):
        source=[(v,v,v) for v in range(20,240)]*3
        floats=[tuple(v*1.5-20 for v in p) for p in source]
        result,clip=self.fit(source,floats)
        self.assertEqual(len(set(result['slope'])),1);self.assertEqual(len(set(result['offset'])),1)
        self.assertFalse(result['color_balance']['failures'])
        self.assertLessEqual(len(clip.renders),24);self.assertEqual(len(clip.renders),len(set(clip.renders)))

    def test_neutral_colour_guard_rejects_cast_before_selection(self):
        images=self.images([(v,v,v) for v in range(20,240)]*3);ctx=b.context(images,images)
        shifted=self.images([(min(255,v+16),v,v) for v in range(20,240)]*3)
        measured=b.color_check(ctx,shifted,[[.06,0],[0,0],[0,0]])
        self.assertTrue(any(reason.startswith('neutral_') for reason in measured['failures']))

    def test_common_shadow_and_highlight_corrections_can_be_combined(self):
        source=[(40,40,40)]*120+[(200,200,200)]*120+[(100,100,100)]*120
        floats=[(-5,-5,-5)]*120+[(300,300,300)]*120+[(100,100,100)]*120
        result,_=self.fit(source,floats)
        self.assertEqual(sum(map(sum,result['after'])),0)
        self.assertTrue(all(lo>0 for lo in result['offset']))
        self.assertTrue(all(s+o<1 for s,o in zip(result['slope'],result['offset'])))

    def test_no_neutrals_is_unmeasured_and_uses_coefficient_spread_guard(self):
        images=self.images([(180,80,35)]*240);ctx=b.context(images,images)
        check=b.color_check(ctx,images,[[.08,0],[0,0],[0,0]])
        self.assertEqual(check['status'],'unmeasured_guarded');self.assertIn('unmeasured_offset_spread',check['failures'])
        result,_=self.fit([(180,80,35)]*240,[(280,80,35)]*240)
        self.assertIn('무채색 표본 부족',result['warning'])

    def test_shadow_guard_does_not_stop_highlight_search(self):
        source=[(0,0,0)]*80+[(100,100,100)]*80+[(40,40,40)]*80+[(20,20,20)]*80
        floats=[(0,0,0)]*80+[(350,350,350)]*80+[(40,40,40)]*80+[(-20,-20,-20)]*80
        result,_=self.fit(source,floats)
        stops=result['search_stops'];self.assertTrue(any(s['direction']['region']=='shadows' for s in stops))
        self.assertTrue(any(t['direction'] and t['direction']['region']=='highlights' for t in result['search_trials']))
        self.assertTrue(any(s<1 for s in result['slope']))

    def test_highlight_failure_does_not_cancel_shadow_direction(self):
        source=[(80,80,80)]*90+[(180,180,180)]*90+[(100,100,100)]*90
        floats=[(-20,-20,-20)]*90+[(300,300,300)]*90+[(100,100,100)]*90
        original=b.color_check
        def reject_highlights(ctx,images,values):
            result=original(ctx,images,values)
            if any(hi>0 for _,hi in values):result['failures'].append('test_highlight_guard')
            return result
        with patch.object(b,'color_check',side_effect=reject_highlights):result,_=self.fit(source,floats)
        self.assertTrue(any(s['direction']['region']=='highlights' for s in result['search_stops']))
        self.assertTrue(any(v>0 for v in result['offset']))

    def test_all_non_neutral_candidates_rejected_falls_back_to_neutral(self):
        original=b.color_check
        def reject(ctx,images,values):
            result=original(ctx,images,values)
            if any(v for row in values for v in row):result['failures'].append('forced_test_guard')
            return result
        with patch.object(b,'color_check',side_effect=reject):result,_=self.fit([(100,100,100)]*100,[(290,290,290)]*100)
        self.assertEqual(result['status'],'neutral');self.assertEqual(result['slope'],[1,1,1]);self.assertEqual(result['offset'],[0,0,0])
        self.assertIn('중립',result['warning'])

    def test_skin_patch_checks_hue_and_saturation_without_neutrals(self):
        images=self.images([(180,120,95)]*100);masks=[list(range(0,300,3))]*5
        ctx=b.context(images,images,skin,masks);self.assertIsNotNone(ctx['skin_before'])
        changed=self.images([(180,150,95)]*100)
        self.assertIn('skin_hue',b.color_check(ctx,changed,[[0,0]]*3)['failures'])

    def test_dark_and_rgb_gradient_scenes_return_finite_measurements(self):
        cases=[([(v,v,v) for v in range(1,20)]*20,[(v,v,v) for v in range(1,20)]*20),
               ([(v,100,80) for v in range(15,240)]*2,[(v*1.4,100,80) for v in range(15,240)]*2)]
        for source,rendered in cases:
            result,_=self.fit(source,rendered)
            self.assertTrue(all(0.44<=v<=1 for v in result['slope']))
            self.assertFalse(result['color_balance']['failures'])


class LocalWorkerTests(unittest.TestCase):
    def test_local_run_http_needs_no_provider_and_freezes_calculation_version(self):
        from .test_webapp import HttpTests
        fixture=HttpTests();fixture.setUp()
        try:
            library=fixture.root/'local';library.mkdir();(library/'S1_2D_2K.mov').write_bytes(b'fixture')
            key=fixture.app.store.add_project('Direct',str(library),1)['id']
            import json
            with patch('resolve_cut_tool.webapp.provider_command',side_effect=AssertionError('provider lookup')):
                status,body,_=fixture.request(f'/api/projects/{key}/scenes/1/run',dict(engine='local',level=1,recovery_method='balanced'))
            self.assertEqual(status,202);job=json.loads(body)
            self.assertEqual(job['engine'],'local');self.assertEqual(job['details']['recovery_method'],'balanced')
        finally:fixture.doCleanups()

    def test_direct_worker_never_calls_ai_and_keeps_queue_completion_checks(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);library=root/'media';library.mkdir();source=library/'S1_2D_2K.mov';source.write_bytes(b'fixture')
            store=Store(root/'data');key=store.add_project('Test',str(library),1)['id']
            job=store.enqueue(key,1,source,'local',1);store.claim();agent=Mock(side_effect=AssertionError('AI called'))
            def grade(source,level,created,log):
                project=Mock();project.GetUniqueId.return_value='owned';project.GetName.return_value='Test';created(project)
                drt=root/'test.drt';drt.write_bytes(b'fixture');return root,dict(status='complete',project_id='owned',project='Test',timeline_drt=str(drt))
            self.assertEqual(run_worker(job['id'],store.directory,agent=agent,grade=grade),0);agent.assert_not_called()
            self.assertEqual(store.job(job['id'])['details']['recovery_method'],'balanced')
            self.assertEqual(store.enqueue(key,1,source,'codex',1,recovery_method='balanced')['details']['recovery_method'],'balanced')
