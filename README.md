# lean-buildtools

Axiom policy and declaration profiles for **Lean 4.35.0**, run through standard
Lake. Requires Python 3.11+; profiling also needs a C compiler. There are no
Python dependencies or installation step.

Add a pinned Lake Git dependency (a local Git remote is fine internally):

```lean
require «lean-buildtools» from git "/path/to/lean-buildtools" @ "<exact commit>"
```

Commit `lean-toolchain`, `lakefile.lean` and `lake-manifest.json`. Resolve normal
imports with Lake `require`s; obtain Mathlib with `lake exe cache get`.
Never construct `LEAN_PATH` overlays or copy compiled artifacts.

## Gate

Create `gate.json`, naming the root package and every active source root. A root
can be a `.lean` file or a directory; directory roots expand recursively. Set
`src_dir` when the library uses a non-root source directory.

```json
{"package":"MyProject", "source_roots":["MyProject.lean", "MyProject"]}
```

```sh
lake run lean-buildtools/source-scan
lake run lean-buildtools/gate
```

The full gate scans own sources, cleans **only the root package**, builds its
ordinary default target with Lake downloads disabled, then reads every active
module and its full transitive imports, including private declaration bodies.
It recomputes axiom reachability for every own theorem/definition/opaque/axiom.
Cached axiom summaries are not used for acceptance. Missing declarations,
ambiguous bodies, incomplete extraction and unsafe dependencies beneath theorems
fail closed. Equation-lemma replicas require exact statement/universe/`all`
identity; every replica's proof dependencies are checked. This includes Lean's
reserved numeric, `eq_def` and `eq_unfold` equation names; arbitrary names do not
receive this treatment.

Only `propext`, `Classical.choice`, `Quot.sound` are allowed. `AXIOMS.md` may
record exact, maintainer-approved exceptions with date, reason and removal plan.
Native-evaluation and sorry axioms cannot be excepted. See the policy parser
and source-scan JSON for implementation-boundary reviews.

`archive/`, `.lake/` and `.git/` are excluded from the own-source scan. Lake
upstream dependencies are checked through imported bodies. Keep maintained
vendored source outside `.lake/`, where it is scanned. Archived code must never
be imported. Default targets and `source_roots` must describe the full active
closure. Fresh default-build products must exactly match the source inventory;
omitted independent libraries and unbuilt listed modules are gate failures.

Reports go to a new `.lake/diagnostics/gate-*` directory. `--output DIR` selects
another new directory. `--incremental` is diagnostic and explicitly reports
that no fresh build was performed. Sources, policy and artifact hashes are
checked for changes during collection. With explicit separate timing opt-in, the fresh default build and all checks have a hard 600-second deadline. Configuration preflight, source scanning and raw-body collection/checking share a separate 300-second deadline; compilation is timed separately. Without opt-in, build and checks retain the legacy combined 300-second deadline. Timeout fails the receipt and stops only the
gate's owned subprocess groups.

Lake executable roots come from native Lake metadata. Each executable is checked against its actual compiler import closure, so independent executable `main` declarations remain separate. Every executable declaration is still checked; library namespace conflicts and library imports of executable contexts fail.

Only the standard budgets above are accepted; any other `budget_s` value in `gate.json` is rejected.

For a short package-local command, define a `script gate` that spawns
`lake run lean-buildtools/gate`.
Gate execution is an always-run script, never a cached build receipt.

## Profiler

```sh
lake run lean-buildtools/profile MyProject/Heavy.lean
lake run lean-buildtools/report .lake/diagnostics/profile-123 --sort peak_rss_bytes
```

The profiler builds its monitor as an ordinary Lake native module, uses Lake's
resolved imports, and elaborates one source without replacing its build output.
It emits command wall time, raw heartbeats and boundary RSS in `profile.json`
and `profile.tsv`. One `maxHeartbeats` unit is 1,000 raw heartbeats. RSS deltas
measure retained process memory, not allocations; command-boundary RSS may miss
short peaks. Profiling synchronizes elaboration for attribution and therefore
is not a measure of a normal parallel build. Whole-build peak memory should be measured
externally, e.g. with a cgroup.

## Scope and development

The active package contains only gate policy/collection and profiling. Custom
remote jobs, leases, RSS killing/projection, DAG/resume, split/trim, seeds,
cohorts, refresh/recheck and snapshots are retired; see [archive](archive/README.md).
Use standard Lake dependencies/build/cache.

```sh
lake build
python3 -m unittest discover -s tests -v
```

This rework is local and unpublished. Apache-2.0 licensed.

Projects opt in to separate timing with `"timing_model": "separate_build_gate_v1"` in gate.json. Until switch-over, the absent field retains the legacy combined300-second gate behavior. Freshness, source, artifact and axiom checks are unchanged.
