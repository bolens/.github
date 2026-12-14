# Implementation plan

Pin devenv/nixpkgs and supply Node 24, Python, Ruff, Bash, GNU utilities, jq,
ShellCheck, actionlint, and Zizmor. Install the existing source-lint npm lockfile and
wrap established commands; add engine argument regressions without changing the
shared lint or reusable workflow contracts. Validate native Linux and rootless
Podman, then native macOS and actual Docker in this repository's CI.

Use filtered triggers, read-only permissions, superseded-run cancellation, and an
always-reporting result. Follow protected PR delivery and verify main afterward.
This repository publishes no versioned release for development tooling.

Continue with repository-local native workflows. Keep the existing root native
configuration byte-identical to the folder development workflow while the server
uses automatic discovery. Reuse bounded process ownership and ZIP report contracts.
Bind the shared collector to public native repo 31 and forge 2; do not change the
existing PS Profile or Asking mappings or their immutable consumer pins. Keep
language publication checkpoints separate and reject cross-language state.
