import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from .web_catalog import Store
from .web_jobs import run_worker,validate_dispatch


class AgentMethodTests(unittest.TestCase):
    def test_new_jobs_route_each_agent_with_frozen_version_and_legacy_jobs_stay_v1(self):
        for engine,requested,legacy in (('claude','balanced',False),('codex','balanced',False),('codex','current',False),('claude','current',True)):
            with self.subTest(engine=engine,method=requested,legacy=legacy),tempfile.TemporaryDirectory() as temp:
                root=Path(temp);library=root/'media';library.mkdir();source=library/'S96_1_2D_2K.mov';source.write_bytes(b'fixture')
                store=Store(root/'data');key=store.add_project('Test',str(library),1)['id']
                options={} if requested=='balanced' else dict(recovery_method=requested)
                job=store.enqueue(key,'96_1',source,engine,1,**options)
                if legacy:store.query('UPDATE jobs SET details=? WHERE id=?',('{}',job['id']))
                else:self.assertEqual(job['details']['recovery_method'],requested)
                store.claim();agent=Mock(return_value='checked');drt=root/'timeline.drt';drt.write_bytes(b'fixture')
                report=dict(status='complete',project_id='owned-qa',project='QA',timeline_drt=str(drt),clips=[])
                with patch('resolve_cut_tool.__main__.resolve_connection') as connect,patch('resolve_cut_tool.workflow.generate_drt',return_value=(root,report)) as grade:
                    self.assertEqual(run_worker(job['id'],store.directory,agent=agent),0)
                self.assertEqual(agent.call_args.args[0],engine)
                self.assertEqual(agent.call_args.kwargs['recovery_method'],requested)
                self.assertEqual(grade.call_args.kwargs['recovery_method'],requested)

    def test_cli_default_v2_and_explicit_v1_are_both_forwarded(self):
        from .__main__ import main
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'S1_2D_2K.mov';source.touch()
            for command in ('run','apply'):
                for options,expected in (([],'balanced'),(['--recovery-method','current'],'current')):
                    with self.subTest(command=command,expected=expected),patch('sys.argv',['resolve-cut',command,str(source),*options]),patch('resolve_cut_tool.__main__.resolve_connection'),patch('resolve_cut_tool.__main__.generate_drt') as run,patch('resolve_cut_tool.__main__.apply') as apply,patch('resolve_cut_tool.__main__.session.remember_source'):
                        self.assertEqual(main(),0)
                    self.assertEqual((run if command=='run' else apply).call_args.kwargs['recovery_method'],expected)

    def test_provider_command_and_reply_are_bound_to_selected_method(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'S83a_2D_2K.mp4';source.touch()
            for engine in ('claude','codex'):
                for reply_method in ('balanced','current',None):
                    def run(args,**kwargs):
                        self.assertEqual(args[0],engine+'.exe')
                        record=json.loads(kwargs['input'].split('\n',1)[1]);self.assertEqual(record['recovery_method'],'balanced')
                        data=dict(ready=True,source=str(source),level=1,note='checked')
                        if reply_method is not None:data['recovery_method']=reply_method
                        if engine=='codex':Path(args[args.index('-o')+1]).write_text(json.dumps(data))
                        return subprocess.CompletedProcess(args,0,json.dumps(dict(structured_output=data)),'')
                    with patch('resolve_cut_tool.web_jobs.provider_command',side_effect=lambda value:[value+'.exe']),patch('resolve_cut_tool.web_jobs.subprocess.run',side_effect=run):
                        if reply_method=='balanced':self.assertEqual(validate_dispatch(engine,source,1,root),'checked')
                        else:
                            with self.assertRaisesRegex(RuntimeError,'계산방식'):validate_dispatch(engine,source,1,root)
