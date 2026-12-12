"""Exercise exact, sharing-independent equation type identities in real Lean."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.environ.get('RUN_LEAN_REGRESSION') == '1', 'Lean integration opt-in')
class ExpressionIdentity(unittest.TestCase):
    def test_shared_dag_stays_compact_and_all_structural_differences_fail(self):
        template = (Path(__file__).parents[1]/'lean_buildtools/lean/AxiomGraph.lean').read_text()
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'Identity.lean'
            source.write_text(template+r'''
private def tree : Nat → Bool → Expr
  | 0, _ => mkConst `Nat
  | n+1, shared =>
    let left := tree n shared
    let right := if shared then left else tree n false
    mkApp2 (mkConst `pair) left right

run_cmd do
  liftIO do
    let identify := BuildTools.AxiomGraph.expressionIdentity
    let large ← identify (tree 35 true)
    unless large.length < 30000 do
      throw <| IO.userError "shared expression DAG was expanded"
    unless (← identify (tree 8 true)) == (← identify (tree 8 false)) do
      throw <| IO.userError "identity depends on incidental pointer sharing"
    let n := mkConst `Nat
    let pairs : Array (Expr × Expr) := #[
      (.bvar 0, .bvar 1),
      (n, mkConst `Int),
      (.const `C [.param `u], .const `C [.param `v]),
      (.sort .zero, .sort (.succ .zero)),
      (.lam `x n (.bvar 0) .default, .lam `x n (.bvar 0) .implicit),
      (.lam `x n (.bvar 0) .default, .lam `y n (.bvar 0) .default),
      (.forallE `x n (.bvar 0) .default, .forallE `x n (.bvar 1) .default),
      (.letE `x n (mkNatLit 0) (.bvar 0) true,
        .letE `x n (mkNatLit 0) (.bvar 0) false),
      (mkNatLit 1, mkNatLit 2),
      (.proj `S 0 n, .proj `S 1 n),
      (.proj `S 0 n, .proj `T 0 n),
      (.mdata {} n, n)]
    for (left,right) in pairs do
      if (← identify left) == (← identify right) then
        throw <| IO.userError "different type structure received the same identity"
''')
            result=subprocess.run(['lean','-M2048',str(source)],cwd=tmp,text=True,
                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=60)
            self.assertEqual(result.returncode,0,result.stdout)
