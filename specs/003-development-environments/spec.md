# Shared tooling development environment

Provide a locked devenv shell and source-free Docker, rootless Podman, and Apple
container adapters for developing this repository. Preserve all reusable workflow
inputs, outputs, permissions, immutable references, and existing caller behavior.
This new repository-local workflow requires no consumer pin migration.

Run the native Python, actionlint, Zizmor, Spec Kit and source-lint checks, including
real-tool fixtures that accept valid source and reject broken source. Use disposable
repositories for bootstrap tests. Images must exclude checkout content and secrets;
local runs preserve caller ownership and failures. Apple execution requires a
supported Mac and Linux Nix builder and remains unverified here.

Native CI continuation: preserve the actual Linux Docker and editor-image checks
on the dedicated capacity-one packaging VM. PR acceptance uses exact reviewed
immutable SHA refs protected against updates and deletion, with a host-owned
review receipt and live policy verification. Main runs use the genuine protected
main revision. Keep the existing hosted owners until current-head and main image
proof succeeds. No registry credentials are available to native packaging.

Move default CodeQL Actions, JavaScript/TypeScript and Python analysis into bounded
native jobs with pinned per-language bundles. Publish only verified current-main
or current-PR merge SARIF from a trusted main-only GitHub consumer. Preserve actual
GitHub workflow-call compatibility checks and trusted assignment/update/report
publication. Mac ARM coverage remains hosted until its architecture policy is
resolved; Intel native hardware does not silently replace ARM coverage.
