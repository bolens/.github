# Native CI report retention

The [collector](../.github/workflows/native-reports.yml) runs from protected
`bolens/.github` main every 30 minutes and on manual dispatch. Portable tests run
in Woodpecker; GitHub provides only artifact storage and trusted collection.

Only public PS Profile (native repository 39, GitHub forge 2) and Asking NG's
Gitea application (41, forge 1) are accepted. Ordinary logs are ignored. Producers
emit bounded `NATIVE_REPORT_V1` lines using an immutable, checksum-verified copy
of `scripts/native-reports.py pack`. The workflow name must match `--label` and
source IDs must come from the native job. Owners update helper pins through PRs.

Packets contain opaque XML, JSON, text, logs, PNG, HTML, Markdown or ZIP.
Nested trace archives are never extracted. Packets are capped at 32 MiB compressed
and 96 MiB decoded manifests; each API response is capped at 64 MiB, with a
256 MiB invocation transfer budget. No XML/HTML is parsed,
rendered or executed. Reports remain untrusted downloaded files. A server-bound
index preserves the actual pipeline status and file hashes; `complete` means a
packet was present for every workflow, not that tests passed. Legacy/canceled
runs without packets have explicit incomplete indexes.

Completed pipelines settle for two minutes before collection. State records
individual pipeline/commit pairs so out-of-order completion cannot skip a run.
Only successful report uploads commit new state. Each run collects up to ten
pipelines per source; a backlog drains in later scheduled runs. API calls, pages,
time, bytes, decompression and output size are bounded. A persisted page cursor
cycles through history; reaching a budget checkpoints completed records and
retries the current page later. Invalid or truncated packets produce incomplete
quarantine indexes without blocking other pipelines. Failed API authentication
or source identity checks stop collection. Reports expire after 14 days; collection state expires after 90.
Run-wide output is limited to 128 MiB and 4096 files. Individually oversized
pipelines, unsupported artifact paths and empty workflow inventories remain
explicitly incomplete; ordinary batch limits checkpoint and drain on later runs.
No native job receives the collector's read-only GitHub token.

Inspect **Native report retention** in this repository's Actions tab; download
`native-reports-<run-id>` and compare the index hashes to the files. Retry a failed
collector after repairing its cause; do not manually advance state. A failed
collector retains the prior successful state. Do not retire an old report owner
until both passing and deliberately failed native test results have been emitted,
uploaded and downloaded with matching source identities and SHA-256 values.

## Durable monthly history

The separate trusted history job publishes selected successful main cron/manual
reports to the data-only `native-history/asking-css` branch in this repository.
The current policy selects Asking's monthly CSS history and Markdown report.
It verifies hashes from the server-bound index and atomically appends every
generation under `snapshots/<pipeline>-<revision>/`, preserving the prior tree.
Late older reports are retained; existing generation contents cannot change. PRs, failures and incomplete
collections cannot update this branch. Payloads remain opaque and never execute.
The source catalog records each native pipeline, revision and file hash. It
fails closed at 500 generations or 1 MiB rather than silently dropping reports.

Native consumers resolve the public history branch to a commit and restore files
from that immutable commit, merging periods from all retained generations and
the checked-in baseline before computing the next month. This preserves the
rolling history beyond 14-day artifact expiry without giving source jobs a write
credential. History publication uses a separate default-branch-only job; the main
collector retains its read-only permissions. The history branch contains data only,
so it does not trigger application checks or change protected main. Repair a failed
publisher and rerun the workflow; failed runs do not become successful state owners.

## Scoped consumers

`collect --label WORKFLOW` downloads only the selected existing workflows. Its
index includes `selected_labels`; `complete` then means every selected workflow
present in that pipeline emitted a valid packet. An absent selection remains
explicitly incomplete. The index retains overall pipeline status and each
emitting workflow's server status separately. Packet validity never implies
successful execution. Checkpoints bind the exact selection and cannot be reused
by another selection or the default unfiltered collector.

The 90-day metrics artifact also retains authoritative report indexes, preserving
source identity, execution outcomes and file hashes after the ordinary 14-day
artifact expires. Other pipeline indexes may be retained alongside these metrics;
no report payload is executed or semantically parsed.
