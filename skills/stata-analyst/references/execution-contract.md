# Execution contract

One approved plan may produce multiple immutable runs. Each run uses a descriptive name, UUIDv7 identity, project ID, actor, intent snapshot, timestamps, source hash, exact do-file, logs, status, and lineage.

Prepare before execute. Pass the exact approved plan `scope` returned by the server to `run_prepare`; the server rejects missing or changed material scope. Execute only server-generated paths. Terminal runs are immutable; corrections and reruns are children. Source datasets remain untouched.

Success requires concordant process status, Stata status, expected log, complete manifest, and required outputs. Report exact artifact links and the approved plan ID.
