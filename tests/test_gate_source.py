"""Source and index boundaries; forbidden fixtures are text, never compiled."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
import tracemalloc
import time
from unittest.mock import MagicMock, patch

from lean_buildtools.axiom_policy import parse_policy
from lean_buildtools.gate_source import Source, source_report, staged_sources
from lean_buildtools.lean_source import mask_noncode


def policy_block(entries, **other):
    return '```json\n' + json.dumps(dict(exceptions=entries, **other)) + '\n```\n'


def exception(name, **extra):
    return dict(name=name, date='2026-11-02', reason='Explicit test approval',
                removal_plan='Remove after replacing the fixture', **dict(dict(approved_by='maintainer (test fixture)'), **extra))


class LeanMask(unittest.TestCase):
    def test_nested_comments_raw_strings_and_positions(self):
        source = '/- sorry /- native_decide -/ admit -/\n-- bv_decide\n' + 'def s := r##"sorry \\" native_decide"##\n' + 'def t := "ofReduceBool \\" quoted"\n' + 'example : True := by\n  sorry\n'
        masked = mask_noncode(source)
        self.assertEqual(len(masked), len(source))
        self.assertEqual(masked.count('\n'), source.count('\n'))
        self.assertNotIn('native_decide', masked)
        self.assertEqual(masked.count('sorry'), 1)
        self.assertIn('example : True := by', masked)

    def test_interpolation_expressions_remain_code(self):
        source = 'def s := s!"literal native_decide {{text}} {(by sorry : True)}"'
        masked = mask_noncode(source)
        self.assertNotIn('native_decide', masked)
        self.assertIn('by sorry : True', masked)

    def test_identifiers_with_apostrophes_are_not_char_literals(self):
        source = "def state' := 'x'\nexample := state'\n"
        masked = mask_noncode(source)
        self.assertIn("state'", masked)
        self.assertNotIn("'x'", masked)


class GateSources(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()

    def tearDown(self):
        self.temp.cleanup()

    def write(self, name, text):
        p = self.root / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text)
        return p

    def test_hidden_ignored_vendors_are_scanned(self):
        self.write('.gitignore', 'vendor/\n.hidden/\n')
        self.write('Good.lean', '-- bv_decide\ndef text := "native_decide"\n')
        self.write('vendor/Bad.lean', 'example : True := by native_decide\n')
        self.write('.hidden/Bad.lean', 'example : True := by sorry\n')
        r = source_report(self.root)
        self.assertEqual(r['source_files'], 3)
        self.assertEqual(r['error_count'], 2)
        self.assertEqual({f['path'] for f in r['findings']}, {'vendor/Bad.lean', '.hidden/Bad.lean'})

    def test_qualified_primitives_axioms_and_options_fail(self):
        self.write('Bad.lean', 'namespace Model\naxiom assumed : True\nend Model\n' +
                   'example : True := Lean.ofReduceBool true rfl\nset_option debug.skipKernelTC true\n')
        r = source_report(self.root)
        self.assertEqual(r['error_count'], 3)
        self.assertEqual(r['findings'][0]['declaration'], 'Model.assumed')

    def test_implementation_boundaries_are_visible_not_a_closure_clear(self):
        self.write('Tool.lean', 'namespace Tool\n@[extern "external"] opaque read : IO Nat\nunsafe def decode : Nat := 0\nend Tool\n')
        r = source_report(self.root)
        self.assertEqual(r['error_count'], 0)
        self.assertEqual(r['review_count'], 2)
        self.assertIn('not an inherited-axiom', r['scope'])

    def test_aesop_unsafe_priority_is_not_a_declaration_modifier(self):
        self.write('Rules.lean','@[aesop unsafe 50% apply] theorem rule : True := True.intro\n'
                   'example : True := by aesop (add unsafe 50% (apply rule))\n'
                   '@[inline] unsafe def actual := 1\nunsafe partial def recurse := recurse\n')
        rows=source_report(self.root)['findings']
        self.assertEqual([r['declaration'] for r in rows],['actual','recurse'])

    def test_admit_names_projections_and_term_applications_remain_valid(self):
        self.write('Resources.lean','namespace Resources\ndef admit (x : Nat) := x\nend Resources\n'
                   'abbrev admit := @Resources.admit\n'
                   'example (entry : Nat) : Nat := by exact admit entry\n'
                   'example (entry : Nat) : Nat := by exact entry.admit\n'
                   'example (entry : Nat) : Nat := by\n  exact ⟨admit entry, entry⟩\n'
                   'def named :=\n  admit\n')
        self.assertEqual(source_report(self.root)['error_count'],0)

    def test_actual_admit_tactics_still_fail(self):
        self.write('Admissions.lean','example : True := by admit\n'
                   'example : True := by\n  admit\n'
                   'example : True := by first | admit\n'
                   'example : True := by all_goals admit\n'
                   'example : True := by skip <;> admit\n')
        self.assertEqual(source_report(self.root)['error_count'],5)

    def test_extern_constructors_are_data_and_only_attributes_are_boundaries(self):
        self.write('IR.lean','inductive Call where\n | extern : Call\n'
                   'def use := Call.extern\ndef inspect := fun x => match x with | .extern => 0\n'
                   '@[extern "foreign"] opaque actual : IO Nat\n')
        r=source_report(self.root)
        self.assertEqual(r['error_count'],0);self.assertEqual(r['review_count'],1)
        self.assertEqual(r['findings'][0]['declaration'],'actual')

    def test_unread_worktree_content_is_not_opened_and_never_passes(self):
        blocked=self.write('drafts/Secret.lean','uninspected test bytes')
        self.write('Good.lean','def good := 1\n')
        original=Path.read_bytes
        def guarded(path):
            if path==blocked:raise AssertionError('protected contents were opened')
            return original(path)
        config=dict(unread=[dict(path='drafts/Secret.lean',reason='Explicit user restriction')])
        with patch.object(Path,'read_bytes',guarded):r=source_report(self.root,config=config)
        self.assertEqual(r['status'],'source_incomplete');self.assertEqual(r['source_files'],1)
        self.assertEqual(r['source_error_count'],0);self.assertEqual(r['coverage_gap_count'],1)
        self.assertGreater(r['error_count'],0)

    def test_unread_index_blob_is_never_requested(self):
        good='a'*40;blocked='b'*40;body=b'def good := 1\n'
        rows=(f'100644 {good} 0\tGood.lean\0'+f'100644 {blocked} 0\tdrafts/Secret.lean\0').encode()
        process=MagicMock();process.returncode=0;process.poll.return_value=0
        process.stdout=io.BytesIO(f'{good} blob {len(body)}\n'.encode()+body+b'\n')
        process.stderr=io.BytesIO()
        with patch('lean_buildtools.gate_source._git',return_value=rows), \
             patch('lean_buildtools.gate_source.subprocess.Popen',return_value=process):
            sources,_=staged_sources(self.root,'test',unread=[dict(path='drafts',reason='User restriction')])
        process.stdin.write.assert_called_once_with((good+'\n').encode())
        self.assertEqual([s.path for s in sources],['Good.lean'])

    def test_pinned_upstream_cache_is_inventoried_without_reading_its_source(self):
        self.initialize();self.write('Good.lean','def value := 1\n')
        blocked=self.write('.lake/packages/upstream/Test.lean','example : True := by native_decide\n')
        self.git('add','.')
        cache=dict(path='.lake/packages/upstream',owner='upstream',pin='a'*40,upstream='https://example.invalid/upstream',
                   maintained=False,never_build_from_source=True)
        original=Path.read_bytes
        def guarded(path):
            if path==blocked:raise AssertionError('upstream cached source was read')
            return original(path)
        with patch.object(Path,'read_bytes',guarded):
            r=source_report(self.root,config=dict(upstream_caches=[cache]))
        self.assertEqual(r['status'],'source_pass');self.assertEqual(r['source_files'],1)
        self.assertEqual(r['upstream_caches'][0]['pin'],'a'*40)
        self.assertEqual(source_report(self.root,staged=True,config=dict(upstream_caches=[cache]))['status'],'source_pass')
        cache['maintained']=True
        with self.assertRaisesRegex(ValueError,'maintained=false'):
            source_report(self.root,config=dict(upstream_caches=[cache]))


    def test_exact_exception_and_namespace(self):
        self.write('AXIOMS.md', policy_block([exception('Model.assumed')]))
        self.write('Model.lean', 'namespace Model\naxiom assumed : True\naxiom other : True\nend Model\n')
        r = source_report(self.root)
        self.assertEqual(r['error_count'], 1)
        self.assertEqual([f['severity'] for f in r['findings']], ['approved', 'error'])

    def test_mutual_and_noncomputable_sections_preserve_outer_namespace(self):
        self.write('AXIOMS.md',policy_block([exception('Model.approved')]))
        self.write('Model.lean','namespace Model\nnoncomputable section\nmutual\n'
                   'def value := 1\nend\nend\naxiom approved : True\nend Model\n')
        self.assertEqual(source_report(self.root)['error_count'],0)

    def test_tool_exception_fails_on_transitive_proof_import(self):
        self.write('AXIOMS.md', policy_block([exception('Checker.assumed', scope='tool', location='tools/Checker.lean')], tool_roots=['tools']))
        self.write('tools/Checker.lean', 'namespace Checker\naxiom assumed : True\nend Checker\n')
        self.write('Bridge.lean', 'import Checker\n')
        self.write('Proof.lean', 'import Bridge\n')
        r = source_report(self.root)
        violations = [f for f in r['findings'] if f['rule'] == 'proof_imports_tool_boundary']
        self.assertEqual({v['path'] for v in violations}, {'Bridge.lean', 'Proof.lean'})
        path = next(v['dependency_path'] for v in violations if v['path'] == 'Proof.lean')
        self.assertEqual(path, ['Proof.lean', 'Bridge.lean', 'tools/Checker.lean'])

    def test_copied_history_imports_do_not_expand_into_a_quadratic_graph(self):
        policy=parse_policy(policy_block([exception('Checker.assumed',scope='tool',location='tools/Checker.lean')],tool_roots=['tools']))
        sources=[Source('tools/Checker.lean','repo','namespace Checker\naxiom assumed : True\nend Checker\n')]
        for index in range(500):
            sources += [Source(f'copies/{index}/Bridge.lean','repo','import Checker\n'),
                        Source(f'copies/{index}/Proof.lean','repo','import Bridge\n')]
        tracemalloc.start()
        try:
            r=source_report(self.root,policy=policy,sources=sources)
            _,peak=tracemalloc.get_traced_memory()
        finally:tracemalloc.stop()
        self.assertEqual(r['import_reference_count'],1000)
        self.assertEqual(len([f for f in r['findings'] if f['rule'] in ('proof_imports_tool_boundary','ambiguous_tool_import')]),1000)
        self.assertLess(peak,32*1024*1024)

    def test_unrelated_main_modules_are_ambiguous_not_a_proved_tool_import(self):
        self.write('AXIOMS.md',policy_block([exception('Checker.assumed',scope='tool',location='tools/Checker/Main.lean')],tool_roots=['tools']))
        self.write('tools/Checker/Main.lean','namespace Checker\naxiom assumed : True\nend Checker\n')
        self.write('app/Main.lean','def value := 1\n')
        self.write('Proof.lean','import Main\n')
        r=source_report(self.root)
        self.assertEqual(r['error_count'],0)
        self.assertTrue(any(f['rule']=='ambiguous_tool_import' for f in r['findings']))
        self.write('Proof.lean','import Checker.Main\n')
        self.assertGreater(source_report(self.root)['error_count'],0)

    def test_exact_history_inventory_does_not_resolve_each_file_for_each_entry(self):
        for index in range(100):self.write(f'Good{index}.lean','def value := 1\n')
        history=[dict(path=f'history/{index}/Old.lean',status='historical; contains native axioms; not trusted',
                      reason='Frozen inactive source',not_executable=True) for index in range(1000)]
        self.write('AXIOMS.md',policy_block([],historical=history))
        original=Path.resolve;calls=[]
        def counted(path,*args,**kwargs):calls.append(path);return original(path,*args,**kwargs)
        with patch.object(Path,'resolve',counted):result=source_report(self.root)
        self.assertEqual(result['status'],'source_pass')
        self.assertLess(len(calls),2500)

    def test_policy_cannot_whitelist_native_or_sorry_axioms(self):
        for name in ['_private.Foo._native.bv_decide.ax_1', 'Lean.ofReduceBool', 'sorryAx']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                parse_policy(policy_block([exception(name)]))

    def test_approval_metadata_is_required(self):
        e = exception('Model.assumed'); del e['removal_plan']
        with self.assertRaisesRegex(ValueError, 'removal_plan'):
            parse_policy(policy_block([e]))

    def test_exception_needs_approver(self):
        entry=exception('Model.assumed'); del entry['approved_by']
        with self.assertRaisesRegex(ValueError,'approved_by'):
            parse_policy(policy_block([entry]))

    def test_runtime_binding_approval_is_exact_path_name_and_token(self):
        e=exception('Runtime.run',approved_by='owner',location='Runtime.lean',tokens=['implemented_by'])
        self.write('AXIOMS.md',policy_block([],implementations=[e]))
        self.write('Runtime.lean','namespace Runtime\n@[implemented_by leaf] def run := 1\n@[extern "x"] opaque other : Nat\nend Runtime\n')
        rows=source_report(self.root)['findings']
        self.assertEqual([r['severity'] for r in rows],['approved','review'])
        self.write('Other.lean','namespace Runtime\n@[implemented_by leaf] def run := 1\nend Runtime\n')
        rows=source_report(self.root)['findings']
        self.assertEqual(next(r['severity'] for r in rows if r['path']=='Other.lean'),'review')

    def test_isolated_negative_control_cannot_be_imported_as_second_module(self):
        e=exception('ignored',approved_by='owner',location='tests/Negative.lean',token='debug.skipKernelTC',no_imports=True)
        self.write('AXIOMS.md',policy_block([],negative_controls=[e]))
        self.write('tests/Negative.lean','set_option debug.skipKernelTC true in\ntheorem invalid : False := True.intro\n')
        self.assertEqual(source_report(self.root)['error_count'],0)
        self.write('Bridge.lean','import Std Negative\n')
        self.write('Proof.lean','import Bridge\n')
        r=source_report(self.root)
        self.assertEqual({f['path'] for f in r['findings'] if f['rule']=='imports_negative_control'}, {'Bridge.lean','Proof.lean'})

    def git(self, *args, cwd=None):
        return subprocess.check_output(['git', '-C', str(cwd or self.root), *args], stderr=subprocess.STDOUT).decode()

    def initialize(self, root=None):
        self.git('init', '-q', cwd=root)

    def test_partial_staging_cannot_hide_bad_index_content(self):
        self.initialize(); self.write('Proof.lean', 'example : True := by native_decide\n'); self.git('add', '.')
        self.write('Proof.lean', 'example : True := by trivial\n')
        self.assertEqual(source_report(self.root)['error_count'], 0)
        self.assertEqual(source_report(self.root, staged=True)['error_count'], 1)

    def test_unstaged_exception_file_cannot_authorize_staged_axiom(self):
        self.initialize(); self.write('Proof.lean', 'namespace Model\naxiom assumed : True\nend Model\n'); self.git('add', '.')
        self.write('AXIOMS.md', policy_block([exception('Model.assumed')]))
        self.assertEqual(source_report(self.root, staged=True)['error_count'], 1)
        self.git('add', 'AXIOMS.md')
        self.assertEqual(source_report(self.root, staged=True)['error_count'], 0)

    def test_staged_scan_also_checks_declared_external_provider_sources(self):
        self.initialize();self.write('Proof.lean','example : True := by trivial\n');self.git('add','.')
        with tempfile.TemporaryDirectory() as other:
            provider=Path(other);(provider/'Leaf.lean').write_text('example : True := by native_decide\n')
            config=dict(source_providers=[dict(path=str(provider),owner='provider-owner')])
            r=source_report(self.root,staged=True,config=config)
            self.assertEqual(r['error_count'],1)
            self.assertEqual(r['findings'][0]['owner'],'provider-owner')

    def test_gitlink_uses_pinned_tree_not_clean_submodule_worktree(self):
        self.initialize(); child = self.root / 'vendor'; child.mkdir(); self.initialize(child)
        self.write('vendor/Bad.lean', 'example : True := by native_decide\n'); self.git('add', '.', cwd=child)
        self.git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'fixture', cwd=child)
        sha = self.git('rev-parse', 'HEAD', cwd=child).strip()
        self.git('update-index', '--add', '--cacheinfo', '160000,' + sha + ',vendor')
        self.write('vendor/Bad.lean', 'example : True := by trivial\n')
        r = source_report(self.root, staged=True)
        self.assertEqual(r['error_count'], 1)
        self.assertEqual(r['findings'][0]['path'], 'vendor/Bad.lean')


if __name__ == '__main__':
    unittest.main()
