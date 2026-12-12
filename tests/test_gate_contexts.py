import json
from pathlib import Path
import tempfile
import unittest

from lean_buildtools.gate_contexts import check_contexts
from lean_buildtools.proof_graph import ProofGraph


def decl(name, module, dependencies=(), kind='definition'):
    return dict(event='declaration', name=name, module=module, dependencies=list(dependencies),
                kind=kind, unsafe=False, partial=False, cached_axioms=[])


class CompilerContexts(unittest.TestCase):
    def check(self, records, owned, executables, imports):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); modules={row['module'] for row in records}
            rows=[dict(event='module', module=module, imports=imports.get(module, []),
                       declaration_count=sum(row['module']==module for row in records)) for module in modules]
            rows+=records+[dict(event='complete', modules=len(modules))]
            source=p/'graph.jsonl';source.write_text(''.join(json.dumps(row)+'\n' for row in rows))
            graph=ProofGraph(p/'graph.sqlite')
            try:
                graph.load(source)
                return check_contexts(graph, owned, executables)
            finally:
                graph.close()

    def test_independent_main_bodies_are_all_checked(self):
        result=self.check([decl('safe','Lib'), decl('main','AppA',['safe']),
                           decl('main','AppB',['helper']), decl('helper','AppB')],
                          ['Lib','AppA','AppB'], ['AppA','AppB'], {'AppA':['Lib'],'AppB':['Lib']})
        self.assertEqual(result['error_count'],0)
        self.assertEqual(result['owned_declarations'],4)
        self.assertEqual({row['module'] for row in result['declarations']}, {'Lib','AppA','AppB'})
        self.assertEqual(len(result['compiler_contexts']),3)

    def test_bad_axiom_in_one_executable_is_never_skipped(self):
        result=self.check([decl('safe','Lib'),decl('main','AppA',['bad']),
                           decl('main','AppB',['safe']),decl('bad','Provider',kind='axiom')],
                          ['Lib','AppA','AppB'], ['AppA','AppB'],
                          {'AppA':['Lib','Provider'],'AppB':['Lib']})
        self.assertGreater(result['error_count'],0)
        self.assertTrue(any(row['context']=='AppA' for row in result['unexpected_axiom_witnesses']))

    def test_library_namespace_conflicts_still_fail_even_if_not_coimported(self):
        result=self.check([decl('same','LibA',['a']),decl('a','LibA'),
                           decl('same','LibB',['b']),decl('b','LibB'),decl('main','App')],
                          ['LibA','LibB','App'], ['App'], {})
        self.assertTrue(any(row['kind']=='ambiguous_declaration' and row['context']=='library'
                            for row in result['errors']))

    def test_library_cannot_hide_an_imported_executable(self):
        with self.assertRaisesRegex(ValueError,'library imports'):
            self.check([decl('root','Lib',['main'],kind='theorem'),decl('main','App')],
                       ['Lib','App'], ['App'], {'Lib':['App']})
