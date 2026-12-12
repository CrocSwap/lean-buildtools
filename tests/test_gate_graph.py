"""All-declaration coverage and inherited body/cache failures, without Lean fixtures."""
import json
from pathlib import Path
import tempfile
import unittest

from lean_buildtools.axiom_policy import parse_policy
from lean_buildtools.gate_graph import check_graph
from lean_buildtools.proof_graph import ProofGraph


def decl(name, module, deps=(), kind='definition', cached=(), **extra):
    return dict(event='declaration', name=name, module=module, dependencies=list(deps),
                kind=kind, cached_axioms=list(cached), unsafe=False, partial=False, **extra)


class GateGraphs(unittest.TestCase):
    def check(self, records, collected=None, owned=('Own',), imports=None, **kwargs):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp); modules = {r['module'] for r in records}
            rows = [dict(event='module', module=m, imports=(imports or {}).get(m, []),
                         declaration_count=sum(r['module']==m for r in records)) for m in modules]
            rows += records + [dict(event='complete', modules=len(modules))]
            source = p/'graph.jsonl'; source.write_text(''.join(json.dumps(r)+'\n' for r in rows))
            g = ProofGraph(p/'graph.sqlite')
            try:
                g.load(source)
                if collected is None:
                    collected = {(r['module'],r['name']):dict(axioms=r['cached_axioms'])
                                 for r in records if r['module'] in owned and r['kind'] in ('definition','theorem','opaque','axiom')}
                return check_graph(g, owned, **kwargs)
            finally: g.close()

    def test_private_definition_and_theorem_both_checked(self):
        r = self.check([decl('visible','Own',['private.cell'],kind='theorem'), decl('private.cell','Own')])
        self.assertEqual(r['error_count'],0); self.assertEqual(r['owned_declarations'],2)

    def test_cached_empty_cannot_hide_imported_native_axiom(self):
        r = self.check([decl('root','Own',['hidden'],kind='theorem'), decl('hidden','Provider',['_native.bv_decide.ax_1']),
                        decl('_native.bv_decide.ax_1','Provider',kind='axiom')], owners={'Provider':'upstream-owner'})
        self.assertGreater(r['error_count'],0)
        self.assertEqual(r['axiom_origins'][0]['owners'],['upstream-owner'])
        witness=r['unexpected_axiom_witnesses'][0]
        self.assertEqual(witness['body_next']['root'],'hidden')
        self.assertEqual(witness['body_next']['hidden'],'_native.bv_decide.ax_1')

    def test_cached_native_debt_does_not_override_fresh_bodies(self):
        r = self.check([decl('root','Own',cached=['_native.bv_decide.ax_old'])])
        self.assertEqual(r['error_count'],0)

    def test_equation_replicas_require_exact_identity_and_check_every_proof(self):
        for suffix in ('eq_1', 'eq_def', 'eq_unfold'):
            with self.subTest(suffix=suffix):
                equation = 'f.'+suffix
                replicas=[decl(equation,'A',['left'],kind='theorem',equation_identity='exact type/universes/all'),
                          decl(equation,'B',['right'],kind='theorem',equation_identity='exact type/universes/all')]
                records=[decl('root','Own',[equation],kind='theorem'),*replicas,decl('left','A'),decl('right','B')]
                self.assertEqual(self.check(records)['error_count'],0)
                # Matching statements never authorize ignoring a dirtier proof variant.
                records[-1]['kind']='axiom'
                self.assertTrue(any(v['kind']=='unexpected_axioms' for v in self.check(records)['violations']))
                records[-1]['kind']='definition'
                replicas[1]['equation_identity']='different statement'
                self.assertTrue(any(e['kind']=='ambiguous_declaration' for e in self.check(records)['errors']))
                replicas[1]['dependencies']=['left']
                self.assertTrue(any(e['kind']=='ambiguous_declaration' for e in self.check(records)['errors']))

    def test_equation_lookalike_does_not_authorize_alternate_proofs(self):
        records=[decl('root','Own',['f.eq_arbitrary'],kind='theorem'),
            decl('f.eq_arbitrary','A',['left'],kind='theorem',equation_identity='same'),
            decl('f.eq_arbitrary','B',['right'],kind='theorem',equation_identity='same'),
            decl('left','A'),decl('right','B')]
        self.assertTrue(any(e['kind']=='ambiguous_declaration' for e in self.check(records)['errors']))

    def test_runtime_recursion_root_is_only_allowed_outside_proof_reachability(self):
        runtime=decl('f._unsafe_rec','Own');runtime['unsafe']=True
        self.assertEqual(self.check([runtime])['error_count'],0)
        result=self.check([runtime,decl('proof','Own',['f._unsafe_rec'],kind='theorem')])
        self.assertTrue(any(v['kind']=='proof_implementation_dependencies' for v in result['violations']))

    def test_cycle_and_missing_dependencies_fail_closed(self):
        r = self.check([decl('a','Own',['b']),decl('b','Own',['a','bad']),decl('bad','Provider',kind='axiom')])
        self.assertTrue(all(d['axioms']==[0] for d in r['declarations']))
        r = self.check([decl('root','Own',['missing'])])
        self.assertEqual(r['errors'][0]['kind'],'missing_declaration')

    def test_actual_transitive_tool_import_fails_even_without_axiom_use(self):
        r = self.check([decl('root','Own'),decl('bridge','Bridge'),decl('tool','Tool')],
            imports={'Own':['Bridge'],'Bridge':['Tool']},tool_modules=['Tool'])
        self.assertTrue(any(v['kind']=='proof_module_imports_tool' for v in r['violations']))

    def test_tool_axiom_exception_can_be_restricted_to_exact_using_declarations(self):
        policy=parse_policy('```json\n'+json.dumps(dict(exceptions=[dict(name='lcProof',scope='tool',
            location='tools/Own.lean',approved_by='maintainer (test fixture)',date='2026-11-02',reason='Test-only policy record',removal_plan='Replace',
            declarations=['reader'])]))+'\n```')
        records=[decl('reader','Own',['lcProof']),decl('other','Own',['lcProof']),decl('lcProof','SDK',kind='axiom')]
        r=self.check(records,policy=policy,tool_modules=['Own'])
        extras=[v['name'] for v in r['violations'] if v['kind']=='unexpected_axioms']
        self.assertEqual(extras,['other'])

    def test_unapproved_implementation_under_theorem_has_shared_witness(self):
        boundary=dict(declaration='run',severity='review',path='Own.lean',owner='repo')
        r=self.check([decl('proof','Own',['run'],kind='theorem'),decl('run','Own')],boundaries=[boundary])
        v=next(v for v in r['violations'] if v['kind']=='proof_implementation_dependencies')
        self.assertEqual(v['witness_next']['proof'],'run')


if __name__=='__main__':unittest.main()
