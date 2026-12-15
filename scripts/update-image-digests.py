#!/usr/bin/env python3
"""Refresh pinned container image digests in Woodpecker pipeline files.

Dependabot does not read .woodpecker/*.yml, so pins there go stale. This finds
every `registry/name:tag@sha256:digest` reference and re-resolves it:

* a release tag (`2.12.1`, `2.36`) moves to the newest tag with the same major
  version and the same number of components, then pins that tag's digest;
* any other tag (`latest`, `26-trixie`) keeps its tag and pins its current digest;
* a reference without a tag (`name@sha256:...`) is deliberately frozen and is
  never changed: use it for images that need manual qualification.

Anonymous registry access only; nothing is written unless --write is given.
"""

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REFERENCE = re.compile(
    r"(?P<name>(?:[a-z0-9][a-z0-9.-]*(?::[0-9]+)?/)?[a-z0-9]+(?:[._/-][a-z0-9]+)*)"
    r":(?P<tag>[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})"
    r"@sha256:(?P<digest>[0-9a-f]{64})"
)
RELEASE = re.compile(r"[0-9]+(?:\.[0-9]+){1,2}")
MANIFESTS = ", ".join(
    (
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    )
)
TIMEOUT = 30


def split(name):
    """Return (registry host, repository path) for an image name."""
    first, _, rest = name.partition("/")
    if rest and ("." in first or ":" in first or first == "localhost"):
        registry, repository = first, rest
    else:
        registry, repository = "docker.io", name
    if registry == "docker.io":
        registry = "registry-1.docker.io"
        if "/" not in repository:
            repository = "library/" + repository
    return registry, repository


class Registry:
    """Minimal anonymous OCI distribution client."""

    def __init__(self, opener=None):
        self.open = opener or (lambda request: urllib.request.urlopen(request, timeout=TIMEOUT))
        self.tokens = {}

    def _token(self, challenge):
        fields = dict(re.findall(r'(\w+)="([^"]*)"', challenge))
        realm = fields.pop("realm", None)
        if not challenge.lower().startswith("bearer ") or not realm:
            raise ValueError("registry requires unsupported authentication")
        if urllib.parse.urlparse(realm).scheme != "https":
            raise ValueError("registry token realm is not https")
        url = realm + "?" + urllib.parse.urlencode(fields)
        with self.open(urllib.request.Request(url)) as response:
            body = json.load(response)
        return body.get("token") or body.get("access_token")

    def request(self, registry, repository, path, method="GET", accept=None):
        url = f"https://{registry}/v2/{repository}/{path}"
        for _attempt in range(2):
            headers = {"Accept": accept} if accept else {}
            token = self.tokens.get((registry, repository))
            if token:
                headers["Authorization"] = "Bearer " + token
            try:
                return self.open(urllib.request.Request(url, headers=headers, method=method))
            except urllib.error.HTTPError as error:
                if error.code != 401 or token:
                    raise
                self.tokens[(registry, repository)] = self._token(
                    error.headers.get("WWW-Authenticate", "")
                )
        raise ValueError(f"registry refused {url}")

    def digest(self, name, tag):
        registry, repository = split(name)
        with self.request(registry, repository, f"manifests/{tag}", "HEAD", MANIFESTS) as response:
            digest = response.headers.get("Docker-Content-Digest", "")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise ValueError(f"{name}:{tag} has no sha256 digest")
        return digest.removeprefix("sha256:")

    def tags(self, name):
        registry, repository = split(name)
        found, path = [], "tags/list?n=1000"
        while path:
            with self.request(registry, repository, path) as response:
                found += json.load(response).get("tags") or []
                link = response.headers.get("Link", "")
            match = re.search(r"<([^>]+)>", link)
            path = None
            if match:
                target = urllib.parse.urlparse(match.group(1))
                path = target.path.split(f"/v2/{repository}/", 1)[-1] + (
                    "?" + target.query if target.query else ""
                )
        return found


def newest_release(tag, tags):
    """Newest tag with the same major version and component count as tag."""
    parts = tag.split(".")
    candidates = [
        candidate
        for candidate in tags
        if RELEASE.fullmatch(candidate)
        and len(candidate.split(".")) == len(parts)
        and candidate.split(".")[0] == parts[0]
    ]
    return max(candidates + [tag], key=lambda value: tuple(map(int, value.split("."))))


def plan(text, registry):
    """Return {old reference: new reference} for every stale reference in text."""
    changes = {}
    for match in REFERENCE.finditer(text):
        name, tag, digest = match.group("name", "tag", "digest")
        old = match.group(0)
        if old in changes:
            continue
        target = newest_release(tag, registry.tags(name)) if RELEASE.fullmatch(tag) else tag
        new = f"{name}:{target}@sha256:{registry.digest(name, target)}"
        if new != old:
            changes[old] = new
    return changes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--write", action="store_true", help="rewrite stale references")
    parser.add_argument("--summary", type=Path, help="write a Markdown change list here")
    args = parser.parse_args(argv)
    registry = Registry()
    lines = []
    try:
        for path in args.files:
            text = path.read_text(encoding="utf-8")
            changes = plan(text, registry)
            for old, new in changes.items():
                text = text.replace(old, new)
                old_name, _, old_pin = old.partition(":")
                lines.append(f"- `{path}`: `{old_name}` `{old_pin[:30]}…` → `{new.partition(':')[2][:30]}…`")
            if changes and args.write:
                path.write_text(text, encoding="utf-8")
    except (OSError, ValueError, urllib.error.URLError) as error:
        print(f"update-image-digests: {error}", file=sys.stderr)
        return 1
    print("\n".join(lines) if lines else "All tagged image digests are current.")
    if args.summary:
        args.summary.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
