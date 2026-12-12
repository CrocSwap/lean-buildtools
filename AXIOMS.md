# Axiom policy

The proof allowlist is `propext`, `Classical.choice`, `Quot.sound`.
No additional axiom exceptions are requested by this rework.

The raw artifact reader and resource profiler are executable metadata tools;
proof packages must never import their implementation modules. The reader runs
in a separate Lean process and reads full-private declaration bodies. It does
not prove theorems. Its unsafe region reads are tooling operations, not proof
premises. The old cached-summary `unsafeCast` has been removed.
