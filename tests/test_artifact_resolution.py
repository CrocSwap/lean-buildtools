"""Run the real Lean artifact resolver without reading fabricated module data."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.environ.get('RUN_LEAN_REGRESSION') == '1', 'Lean integration opt-in')
class ArtifactResolution(unittest.TestCase):
    def test_shared_prefix_exact_paths_ambiguity_and_canonical_duplicates(self):
        template = (Path(__file__).parents[1] / 'lean_buildtools/lean/AxiomGraph.lean').read_text()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ['first', 'second', 'alias']:
                (root / name / 'Spec').mkdir(parents=True)
            (root / 'first/Spec/Other.olean').touch()
            target = root / 'second/Spec/Child.olean'; target.touch()
            (root / 'alias/Spec/Child.olean').symlink_to(target)
            for suffix in ['server', 'private']:
                part = root / ('second/Spec/Child.olean.' + suffix); part.touch()
                (root / ('alias/Spec/Child.olean.' + suffix)).symlink_to(part)
            source = root / 'Resolution.lean'
            source.write_text(template + r'''
run_cmd do
  liftIO do
    let root ← IO.currentDir
    let first := root / "first"
    let second := root / "second"
    let alias := root / "alias"
    searchPathRef.set [first, second]
    let expected ← realPathNormalized (second / "Spec/Child.olean")
    unless (← BuildTools.AxiomGraph.resolveOLean `Spec.Child) == expected do
      throw <| IO.userError "shared prefix selected a missing module"
    searchPathRef.set [first, second, alias, second]
    unless (← BuildTools.AxiomGraph.resolveOLean `Spec.Child) == expected do
      throw <| IO.userError "canonical duplicate handling changed the artifact"
    let missing ← try
      let _ ← BuildTools.AxiomGraph.resolveOLean `Spec.Missing
      pure false
    catch error => pure ((error.toString.splitOn "no existing compiled artifact").length > 1)
    unless missing do throw <| IO.userError "missing artifact was not rejected"
    IO.FS.removeFile (alias / "Spec/Child.olean.private")
    IO.FS.writeFile (alias / "Spec/Child.olean.private") "different private body"
    let privateAmbiguous ← try
      let _ ← BuildTools.AxiomGraph.resolveOLean `Spec.Child
      pure false
    catch error => pure ((error.toString.splitOn "ambiguous compiled artifacts").length > 1)
    unless privateAmbiguous do throw <| IO.userError "conflicting private artifact was not rejected"
    IO.FS.writeFile (first / "Spec/Child.olean") "different file"
    let ambiguous ← try
      let _ ← BuildTools.AxiomGraph.resolveOLean `Spec.Child
      pure false
    catch error => pure ((error.toString.splitOn "ambiguous compiled artifacts").length > 1)
    unless ambiguous do throw <| IO.userError "distinct artifacts were not rejected"
''')
            result = subprocess.run(['lean', '-M2048', str(source)], cwd=root,
                                    text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout)
