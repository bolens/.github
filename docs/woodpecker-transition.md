# Woodpecker validation transition

The native pipeline runs the existing locked `devenv test` in a disposable
Linux container on the shared CI site. It does not apply configuration to a
workstation. The clone and runtime images are immutable; there are no host
mounts, Docker sockets, privileged containers, or publishing secrets.

## CI organization

Use lowercase purpose phases in each repository's existing CI guide:

| Phase | Purpose |
| --- | --- |
| `validate` | Source, metadata, generated-file, lint and security contracts |
| `test` | Behavior, compatibility, runtime and platform checks |
| `site` | Site builds, links, metadata and accessibility |
| `publish` | Authorized artifact, package or site publication |

List applicable phases with descriptive check groups, the existing canonical
local command, native workflow/step, retained hosted owner and event or trust
boundary. Keep composite commands as the source of truth; an index can describe
their groups without splitting execution or copying their implementation.
Record current workflow and required-status names. A naming change joins source,
project config paths, protected checks, dependency selectors and release consumers
through the normal reviewed migration.

### This repository

`devenv test` runs `scripts/check-development.sh`, including the existing hooks,
Spec Kit checks, source lint and language fixtures. Use it as the complete local
native gate; the focused commands below remain useful during development.

| Phase | Check group / local command | Native workflow / step | Retained hosted owner / boundary |
| --- | --- | --- | --- |
| `validate` | Fleet tooling: `devenv test` | `woodpecker` / `development-environment` | PR, main push and native manual validation; no publisher credentials |
| `test` | Tooling fixtures: `python3 -m unittest discover -s tests -v` | Included in the same development gate | Spec Kit caller and ARM macOS retain hosted checks; Linux image checks use native packaging |
| `validate` | Workflow syntax/security: `actionlint`; `zizmor --offline --min-severity medium --min-confidence medium .github` | Included in the same development gate | Manual hosted fallbacks remain available; native CodeQL publishes through the trusted main workflow |

Reviewed `main` delivers shared configuration. Reusable caller updates and local
installation remain separately scoped actions; this repository has no versioned
artifact or site publisher.

## Delivery

Require `ci/woodpecker/pr/woodpecker`, the three
`ci/woodpecker/pr/codeql-*` checks, `ci/woodpecker/push/packaging`, and the retained
hosted Development environment result before squash merging, then verify the
genuine merged-main pipeline. Woodpecker runs workflow syntax/security, fleet tooling tests, managed
Spec Kit validation, and all five source-lint language fixtures through the
existing development gate. The duplicate hosted Validate, zizmor, and Source
lint jobs remain manual fallbacks. The dedicated hosted Spec Kit caller workflow exercises the actual reusable
validator on every PR and main push. It has no manual maintenance trigger;
manual validation retains the separate immutable caller. Reusable workflow
interfaces remain unchanged.

The hosted development gate retains automatic ARM macOS native checks. Linux
Docker and editor-image acceptance run on the dedicated native packaging runner;
manual dispatch also retains both hosted Linux image checks as recovery fallbacks.
Administrative update automation retains its existing authority.

Local validation is evidence for the source; it does not establish native
runner success. Failure leaves existing GitHub validation available. Recover
through a corrective PR, without changing live workstation configuration.

Review image pins monthly and after security releases against the official
registries. Existing dependency automation does not discover these Woodpecker
YAML image references; updates require a reviewed PR and native execution.

The native packaging gate builds the actual devcontainer Dockerfile and executes
its post-create smoke as a non-root user with no network, capabilities, or writable
image filesystem. This is separate from the Nix-generated Docker development image.

Native metrics additionally retain their original 90-day artifact window. Scoped
consumers may use `native-reports.py collect --label WORKFLOW` to avoid downloading
unrelated logs. Use a separate checkpoint: its label selection is recorded and
cannot be reused by a different selection or the unfiltered collector. Filtering
changes no forge/repository binding, report integrity checks, or resource limits.
The collector never parses or executes SARIF, review diagnostics or ZIP payloads.

## Remaining native owners

The additional native workflows preserve the remaining image and CodeQL compute:

| Phase | Native workflow | Acceptance |
| --- | --- | --- |
| `test` | `packaging` | Exact reviewed immutable PR SHA or protected main; actual editor image and source-free Nix Docker image on the dedicated runner |
| `validate` | `codeql-actions` | Actions extraction and the existing default query suite |
| `validate` | `codeql-javascript` | JavaScript and TypeScript extraction, retaining the `javascript-typescript` SARIF category |
| `validate` | `codeql-python` | Python extraction and the existing default query suite |

`bash scripts/ci/check-packaging.sh editor` and its `nix` variant own the image
acceptance commands. Packaging has capacity one, runs without registry credentials,
and is serialized with the other Grove worker. PRs use SHA-named protected refs,
a private host review receipt, and fresh ruleset verification before admission.

CodeQL uses checksum-pinned language bundles, bounded processes and logs, and opaque
report packets. The trusted `main` publication workflow collects one language per
checkpoint, verifies current forge identities and SARIF categories, and waits for
successful GitHub processing before recording publication. It retains evidence
and checkpoints for 90 days. PR analysis resolves the exact
`refs/pull/<number>/merge` Git reference and verifies its head and base parents;
it does not depend on removed PR payload fields. Unknown merge identities fail
without advancing checkpoints, while confirmed source changes are superseded. The default query selection matches the existing
[CodeQL default suite](https://docs.github.com/en/code-security/tutorials/customize-code-scanning/customize-analysis).

Native image acceptance and all three CodeQL languages passed on merged main.
The trusted publisher uploaded each language successfully and GitHub finished
processing each report; the native weekly CodeQL schedule is enabled. GitHub
default CodeQL setup is disabled, and automatic Linux image compute is retired.
Keep the GitHub workflow-call compatibility test and trusted publication, update
and assignment controls. The hosted Mac runner is ARM; retain its automatic
coverage because the available native Mac is Intel.

The helper bundle is reusable by the separate GitHub Asking scaffold. Its caller
pins a shared commit and the SHA-256 of `scripts/native-codeql-tools.json`; that
manifest binds all five helper files. `NATIVE_CODEQL_REPO=27` permits Actions only,
while this repository's native ID 31 permits the three languages above. The
publisher derives its own approved destination from `GITHUB_REPOSITORY`, requires
`refs/heads/main`, and rejects repository or language checkpoint mismatches.
Run `python3 scripts/update-native-codeql-manifest.py` after helper changes; the
complete development gate checks that the manifest is current.

GitHub blocks external CodeQL SARIF while its default setup is enabled. For that
owner, first retain the current default configuration and successful hosted run,
qualify all native languages on merged main, then disable default setup and
immediately qualify trusted uploads. Restore the saved default setup if upload or
processing fails. No native job receives the credential used for that cutover.
