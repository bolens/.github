# Omarchy plugin CI

[Documentation](README.md)

The Omarchy plugin repositories (app drawer, multi-monitor workspaces, P2P
services, privacy devices) validate in Woodpecker and share their CI and
test-infrastructure files from [`omarchy-plugin/`](../omarchy-plugin/README.md).

## Shared files

`omarchy-plugin/` is the only place to edit these files. Each plugin
repository vendors byte-identical copies at the same paths, so `npm test` and
the pipelines work offline and from the repository's own commit. The plugin's
native `repository` pipeline checks out this repository at its pinned commit
and runs:

```bash
python3 scripts/sync-omarchy-plugin-ci.py check /path/to/plugin
```

That fails on any missing, edited, or mode-changed copy. To roll out a change:
merge it here, then in each plugin repository move the tooling pin in
`scripts/woodpecker-repository.sh` to the new commit and run
`sync-omarchy-plugin-ci.py apply` from that commit. Repository-specific
behavior belongs in the plugin's `.woodpecker/*.yml` (for example
`DEVENV_INPUTS` or `COMPATIBILITY_EXTRA`), never in an edited copy.

## Local pipelines

`scripts/test-headless` runs a plugin's Woodpecker pipelines in their pinned
containers. `scripts/woodpecker-steps.py` reads each step's image, commands,
environment, user, network, and failure policy from `.woodpecker/<name>.yml`,
so the local run cannot drift from CI. The reader accepts only the YAML and
step fields it can reproduce and refuses the rest. No host display, audio,
D-Bus, runtime directory, device, or container socket is shared.

## Compatibility canary

The weekly `compatibility` pipeline tests the supported Omarchy release with
the reviewed, hash-pinned import preparation. The `quattro` step is a canary:
`scripts/woodpecker-compatibility.sh` sets `OMARCHY_IMPORTS_CANARY=1` for any
revision other than the supported one, and `prepare-qml-imports.py --canary`
prepares that shell without the reviewed pins or palette backport, only naming
style token groups for qmllint. Its receipt records `"reviewed": false`. A
canary failure is upstream drift to plan for; the step is `failure: ignore`.

## Changelog page

Each plugin commits `docs/changelog/index.html`, rendered from `CHANGELOG.md`
by the shared `scripts/render-changelog.py`. The plugin's own
`scripts/build-site.sh` holds its site name, URL and accent.
`scripts/check-changelog-page.sh` runs that build in a throwaway copy of the
tracked files and fails when the committed page differs, so the `repository`
pipeline catches a changelog edit committed without its page. To fix it, run
`scripts/build-site.sh` and commit the regenerated page.

## Image digests

Dependabot updates Dockerfiles and actions but not `.woodpecker/*.yml`.
[`reusable-woodpecker-images.yml`](../.github/workflows/reusable-woodpecker-images.yml)
runs `scripts/update-image-digests.py` and opens one pull request that the
caller's Woodpecker pipelines gate. Pins written as `name:tag@sha256:...` are
refreshed: release tags move to the newest tag with the same major version and
shape, other tags keep their name. Digest-only pins (`name@sha256:...`), such
as the qualified `omarchy-plugin-ci` toolchain image, are frozen.
