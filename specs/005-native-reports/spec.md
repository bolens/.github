# Native report retention

## Requirement

Preserve public Woodpecker test evidence for 14 days when portable CI compute
moves away from GitHub Actions. The shared repository owns a thin trusted
collector; source repositories own tests and emit bounded opaque report packets.
This is a new opt-in interface and changes no existing reusable workflow caller.

## Acceptance

- Bind packets to the allowlisted forge, repository, pipeline, commit and workflow.
- Preserve failed test reports without declaring a failed pipeline successful.
- Treat report content as opaque bytes. Execute no source-controlled report code.
- Reject traversal, links, case collisions, corrupt packets and oversized inputs.
- Expose no GitHub or publication credential to native source jobs or PR code.
- Collect only public APIs from the fixed native server, without redirects.
- Serialize default-branch collection, retain reports for 14 days and advance state
  only after upload succeeds. Handle reruns and out-of-order completion.
- Preserve missing legacy/canceled reports as explicit incomplete metadata.
- Prove actual native emission, trusted upload and downloaded byte identity for
  a passing run and a deliberately failed test fixture before retiring old owners.
- Preserve selected monthly history beyond artifact expiry as a data-only branch.
  Accept only complete successful main cron/manual reports, verify file digests,
  append every verified generation in one atomic Git tree, retain prior commits
  and never force or replace an existing generation. Preserve late older reports.
- Keep publication credentials in a separate trusted default-branch job. Neither
  report content nor consumer scripts execute there. Policy paths come from the
  reviewed workflow; consumers restore public immutable snapshots without credentials.
