#!/usr/bin/env bash
set -euo pipefail
repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
python3 "$repo_root/scripts/render-changelog.py" --name "Example Plugin" --base-url https://bolens.github.io/example/ --source "$repo_root/CHANGELOG.md" --output "$repo_root/docs/changelog/index.html"
git -C "$repo_root" log -1 --format=%cs -- docs >/dev/null
rm -rf -- "$repo_root/_site"
cp -R -- "$repo_root/docs" "$repo_root/_site"
