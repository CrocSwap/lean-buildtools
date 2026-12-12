# Retired tooling

The 2026-11-03 build-system rework retains the source/axiom policy, raw-body
collector, equation-lemma handling and declaration profiler. `legacy/` preserves
v0.2.0 code, documentation, tests and native proof helpers for historical reference.
It is outside every Lake source root and is not installed or executable through
the active tools. Do not use its copied-artifact, remote, watchdog, split/trim,
refresh or snapshot workflows for new builds.

Seeds, cohorts, leases, DAG execution/resume, provenance binding, snapshots,
recheck and custom remote jobs are retired. They are not exposed by the new Lake scripts. No generated compiled artifacts
were moved into the new package.
