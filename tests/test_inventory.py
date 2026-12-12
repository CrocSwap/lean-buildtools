import json
from pathlib import Path
import tempfile
import unittest
from lean_buildtools.gate import inventory, check_built_inventory
from lean_buildtools.proof_graph import ProofGraph

class CoverageTests(unittest.TestCase):
    def test_source_roots_expand_recursively_but_archive_is_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'Lib').mkdir();(root/'Lib/archive').mkdir()
            (root/'Lib.lean').write_text('import Lib.Part')
            (root/'Lib/Part.lean').write_text('def value := 1')
            (root/'Lib/archive/Old.lean').write_text('old')
            self.assertEqual(set(inventory(root,dict(source_roots=['Lib.lean','Lib']))),{'Lib','Lib.Part'})
            with self.assertRaises(ValueError):inventory(root,dict(source_roots=['../outside']))

    def test_independent_default_module_cannot_escape_the_gate_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            project=Path(tmp);build=project/'.lake/build/lib/lean';build.mkdir(parents=True)
            (build/'A.olean').touch();(build/'B.olean').touch()
            with self.assertRaisesRegex(ValueError,'unlisted'):
                check_built_inventory(project,{'A':'A.lean'})
            check_built_inventory(project,{'A':'A.lean','B':'B.lean'})

    def test_incomplete_graph_cannot_be_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);source=p/'raw.jsonl'
            source.write_text(json.dumps(dict(event='module',module='Lib',imports=[],declaration_count=1))+'\n'+json.dumps(dict(event='complete',modules=1))+'\n')
            graph=ProofGraph(p/'graph.db')
            try:
                with self.assertRaisesRegex(ValueError,'incomplete declarations'):graph.load(source)
            finally:graph.close()

if __name__=='__main__':unittest.main()
