import json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch,MagicMock
from lean_buildtools import gate
class SeparatePipeline(unittest.TestCase):
    def test_fresh_build_longer_than_gate_budget_still_runs_every_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'gate.json').write_text('{"package":"test","timing_model":"separate_build_gate_v1"}');(root/'lake-manifest.json').write_text('{"name":"test"}')
            artifact=root/'.lake/build/lib/lean/Test.olean';artifact.parent.mkdir(parents=True);artifact.write_bytes(b'fixture')
            scan=dict(error_count=0,source_digest='a',policy_digest='b',findings=[]);meta={'Test':dict(path=str(artifact),parts=[str(artifact)])};commands=[]
            def run(cmd,project,env=None):
                commands.append(cmd)
                if cmd==['lake','--no-cache','build']:
                    self.assertEqual(env['LAKE_ARTIFACT_CACHE'],'false');self.assertEqual(env['LAKE_RESTORE_ARTIFACTS'],'false');time.sleep(1.1)
                if cmd[:3]==['lake','run','lean-buildtools/gate-contexts']:Path(cmd[3]).write_text('[]')
            def extract(*args):time.sleep(.01);return meta
            graph=MagicMock()
            with patch.object(gate,'GATE_BUDGET_SECONDS',1),patch.object(gate,'FRESH_JOB_BUDGET_SECONDS',5),patch.object(gate,'inventory',return_value={'Test':'Test.lean'}),patch.object(gate,'source_report',return_value=scan),patch.object(gate,'run',side_effect=run),patch.object(gate,'extract',side_effect=extract) as ex,patch.object(gate,'ProofGraph',return_value=graph),patch.object(gate,'check_contexts',return_value={'error_count':0}) as check:
                self.assertEqual(gate.gate(root,root/'receipt'),0)
            r=json.loads((root/'receipt/gate.json').read_text());self.assertTrue(r['fresh_own_build']);self.assertGreater(r['build_elapsed_s'],1);self.assertLess(r['gate_elapsed_s'],1);self.assertEqual(ex.call_count,2);self.assertEqual(check.call_count,1);self.assertEqual(commands[0],['lake','clean','test']);self.assertEqual(commands[1],['lake','--no-cache','build'])
