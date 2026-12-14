#!/usr/bin/env bash
# cspell:ignore CodeQL qlpacks sarif zstd
# Analyze the Actions language with the same immutable bundle as the hosted owner.
set -euo pipefail
umask 077
tooling_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
root=$(git rev-parse --show-toplevel)
repo_id=${NATIVE_CODEQL_REPO:-31}
[[ "$repo_id" == 31 || "$repo_id" == 27 ]]
[[ "$repo_id" != 27 || "${1:-}" == actions ]]
source_commit=$(git rev-parse HEAD)
[[ -z "${CI_COMMIT_SHA:-}" || "$source_commit" == "$CI_COMMIT_SHA" ]]
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
language=${1:?Specify actions, javascript or python}
case "$language" in
 actions) digest=3cbe676d1ed731d0befbdc9fb6637c8957e8e3ac389adbc3d75a6cb9f2cc20cc ;;
 javascript) digest=872a02eaa11b6ed6dac33796d1b964827d12ab93582db5479de579ea8f6a3539 ;;
 python) digest=1e7d6480d37634a2d3e205c59ae3ecf665e849ac1234f100f42376bc91b17d36 ;;
 *) exit 2 ;;
esac
output="$root/tests/test-artifacts/native-codeql-$language"
mkdir -p "$output"
ref="refs/heads/${CI_COMMIT_BRANCH:-main}"
if [[ "${CI_PIPELINE_EVENT:-manual}" == pull_request ]]; then
    # Use the forge merge ref, and reject a different PR head racing this job.
    pull=${CI_COMMIT_REF#refs/pull/}
    pull=${pull%/head}
    [[ "$pull" =~ ^[1-9][0-9]*$ ]]
    ref="refs/pull/$pull/merge"
    git -c credential.helper= fetch --no-tags origin "$ref"
    merge=$(git rev-parse FETCH_HEAD)
    test "$(git rev-parse "$merge^2")" = "$source_commit"
    git checkout --quiet --detach "$merge"
fi
analyzed_commit=$(git rev-parse HEAD)
category=$language
[[ "$language" != javascript ]] || category=javascript-typescript
archive="$work/codeql.tar.zst"
curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
    --connect-timeout 30 --max-time 600 --max-filesize 160000000 --output "$archive" \
    https://github.com/github/codeql-action/releases/download/codeql-bundle-v2.27.6/codeql-bundle-${language}-linux64.tar.zst
printf '%s  %s\n' "$digest" "$archive" | sha256sum --check --strict
mkdir "$work/bundle"
tar --zstd -xf "$archive" -C "$work/bundle"
codeql="$work/bundle/codeql/codeql"
python3 "$tooling_root/scripts/ci/run-native-command.py" --name version --timeout 60 --logs "$output" -- "$codeql" version --format=json
cp "$output/version.log" "$output/version.json"
mapfile -t suites < <(find "$work/bundle/codeql" -type f -path "*/$language-queries/*/codeql-suites/$language-code-scanning.qls")
test "${#suites[@]}" = 1
status=0
python3 "$tooling_root/scripts/ci/run-native-command.py" --name create --timeout 600 --logs "$output" -- \
    "$codeql" database create "$work/database" --language="$language" --build-mode=none --source-root="$root" || status=$?
if [[ "$status" == 0 ]]; then
    python3 "$tooling_root/scripts/ci/run-native-command.py" --name analyze --timeout 1200 --logs "$output" -- \
        "$codeql" database analyze "$work/database" "${suites[0]}" --threads=2 --ram=2048 \
        --format=sarif-latest --sarif-category="/language:$category" --output="$output/codeql.sarif" || status=$?
fi
python3 - "$output/analysis.json" "$source_commit" "$analyzed_commit" "$ref" "$root" "$status" "$language" <<'PY'
import json,sys
from pathlib import Path
file,source,analyzed,ref,root,status,language=sys.argv[1:]
Path(file).write_text(json.dumps({'version':1,'toolVersion':'2.27.6','language':language,'querySuite':'default','sourceCommit':source,
    'analyzedCommit':analyzed,'ref':ref,'sourceRoot':Path(root).as_uri()+'/',
    'exitCode':int(status)},indent=2)+'\n')
PY
mkdir -p "$output/packet"
python3 "$tooling_root/scripts/ci/archive-reports.py" --root "$output" --output "$output/packet/deliverables.zip" \
    analysis.json version.json codeql.sarif create.log analyze.log
cp "$output/analysis.json" "$output/packet/analysis.json"
if [[ "${CODEQL_NATIVE_LOCAL:-0}" != 1 ]]; then
    python3 "$tooling_root/scripts/native-reports.py" pack "$output/packet" --repo "$repo_id" --pipeline "$CI_PIPELINE_NUMBER" --revision "$source_commit" --label "codeql-$language"
fi
exit "$status"
