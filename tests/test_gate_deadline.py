"""Gate deadline covers preflight, collection and only owned subprocess groups."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from lean_buildtools import gate


class GateDeadline(unittest.TestCase):
    def test_only_standard_budget_is_accepted(self):
        self.assertEqual(gate.configured_budget({}), 300)
        self.assertEqual(gate.configured_budget(dict(budget_s=300)), 300)
        for config in [dict(package='example', budget_s=600, budget_exception='X1'),
                       dict(package='example', budget_s=600),
                       dict(package='example', budget_s=True)]:
            with self.assertRaises(ValueError):
                gate.configured_budget(config)

    def test_timing_model_requires_opt_in_and_keeps_legacy_default(self):
        self.assertEqual(gate.configured_total_budget({}), 300)
        self.assertEqual(gate.configured_total_budget({'timing_model':'separate_build_gate_v1'}), 600)
        self.assertEqual(gate.configured_total_budget({'timing_model':'separate_build_gate_v1'}, fresh=False), 300)
        with self.assertRaises(ValueError):
            gate.configured_total_budget({'timing_model':'unknown'})

    def test_separate_timing_rejects_legacy_exception_cross_product(self):
        config=dict(package='example',budget_s=600,budget_exception='X1',timing_model='separate_build_gate_v1')
        with self.assertRaises(ValueError):gate.configured_budget(config)
        with self.assertRaises(ValueError):gate.configured_total_budget(config)

    def test_public_preflight_time_is_passed_to_inner_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            original=gate.configured_total_budget
            def preflight(*a,**kw):
                time.sleep(.05)
                return original(*a,**kw)
            def inner(*a,**kw):
                self.assertGreaterEqual(time.monotonic()-kw['started_at'],.05)
                return 0
            with patch.object(gate,'configured_total_budget',side_effect=preflight),patch.object(gate,'_gate',side_effect=inner):
                self.assertEqual(gate.gate(root,root/'receipt'),0)

    def test_preflight_and_source_scan_share_raw_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'gate.json').write_text('{"package":"test","timing_model":"separate_build_gate_v1"}');(root/'lake-manifest.json').write_text('{"name":"test"}')
            original=gate.configured_total_budget
            def preflight(*a,**kw):
                time.sleep(.07)
                return original(*a,**kw)
            def scan(*a):
                time.sleep(.07)
                return {'error_count':0}
            with patch.object(gate,'GATE_BUDGET_SECONDS',.1),patch.object(gate,'configured_total_budget',side_effect=preflight),patch.object(gate,'inventory',return_value={'Test':'Test.lean'}),patch.object(gate,'source_report',side_effect=scan),patch.object(gate,'run') as run:
                self.assertEqual(gate.gate(root,root/'receipt'),1)
                run.assert_not_called()
            receipt=json.loads((root/'receipt/gate.json').read_text())
            self.assertIn('preflight',receipt['error'])
            self.assertGreaterEqual(receipt['elapsed_s'],.1)

    def test_changed_config_after_preflight_cannot_change_timing_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);cfg=root/'gate.json';cfg.write_text('{"package":"test","timing_model":"separate_build_gate_v1"}')
            original=gate.configured_total_budget
            def preflight(*a,**kw):
                result=original(*a,**kw);cfg.write_text('{"package":"test"}');return result
            with patch.object(gate,'configured_total_budget',side_effect=preflight):
                self.assertEqual(gate.gate(root,root/'receipt'),1)
            receipt=json.loads((root/'receipt/gate.json').read_text())
            self.assertIn('changed after timing preflight',receipt['error'])

    def test_timeout_cleans_owned_descendants_and_preserves_unrelated_process(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pidfile = root / 'child.pid'
            child = 'import time; time.sleep(30)'
            parent = ('import subprocess,sys,pathlib,time; '
                      'p=subprocess.Popen([sys.executable,"-c",' + repr(child) + ']); '
                      'pathlib.Path(' + repr(str(pidfile)) + ').write_text(str(p.pid)); '
                      'time.sleep(30)')
            unrelated = subprocess.Popen([sys.executable, '-c', child])
            try:
                with self.assertRaises(gate.GateTimeout):
                    with gate.deadline(0.3):
                        gate.run([sys.executable, '-c', parent], root)
                self.assertIsNone(unrelated.poll())
                self.assertTrue(pidfile.exists())
                pid = int(pidfile.read_text())
                # A killed orphan may briefly remain as a zombie before init
                # reaps it; it must never remain a running compiler.
                state = subprocess.run(['ps', '-o', 'stat=', '-p', str(pid)],
                                       text=True, capture_output=True).stdout.strip()
                self.assertTrue(not state or state.startswith('Z'), state)
            finally:
                unrelated.terminate()
                unrelated.wait()

    def test_normal_exit_and_command_failure_are_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            gate.run([sys.executable, '-c', 'pass'], Path(temp))
            with self.assertRaises(subprocess.CalledProcessError) as failure:
                gate.run([sys.executable, '-c', 'raise SystemExit(7)'], Path(temp))
            self.assertEqual(failure.exception.returncode, 7)

    def test_preflight_timeout_emits_failure_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(gate, 'GATE_BUDGET_SECONDS', 0.05), \
                    patch.object(gate, 'FRESH_JOB_BUDGET_SECONDS', 0.05), \
                    patch.object(gate, '_gate', side_effect=lambda *a, **k: time.sleep(1)):
                self.assertEqual(gate.gate(root, root / 'receipt'), 1)
            result = json.loads((root / 'receipt/gate.json').read_text())
            self.assertEqual(result['status'], 'fail')
            self.assertFalse(result['fresh_own_build'])
            self.assertFalse(result['within_five_minutes'])
            self.assertLess(result['elapsed_s'], 0.5)

    def test_raw_collection_timeout_cannot_return_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'gate.json').write_text('{"package":"test"}')
            (root / 'lake-manifest.json').write_text('{"name":"test"}')
            with patch.object(gate, 'GATE_BUDGET_SECONDS', 0.05), \
                    patch.object(gate, 'inventory', return_value={'Test': 'Test.lean'}), \
                    patch.object(gate, 'source_report', return_value={'error_count': 0}), \
                    patch.object(gate, 'run'), \
                    patch.object(gate, 'check_built_inventory'), \
                    patch.object(gate, 'extract', side_effect=lambda *a: time.sleep(1)):
                self.assertEqual(gate.gate(root, root / 'receipt'), 1)
            result = json.loads((root / 'receipt/gate.json').read_text())
            self.assertEqual(result['status'], 'fail')
            self.assertFalse(result['within_five_minutes'])
            self.assertNotIn('axioms', result)
            self.assertLess(result['elapsed_s'], 0.5)


if __name__ == '__main__':
    unittest.main()
