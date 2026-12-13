# Pinned container transport patch

`container-libs-21b053ac.patch` is the unmodified patch for upstream
[nlewo/container-libs commit 21b053ac](https://github.com/nlewo/container-libs/commit/21b053ac62f3137de42585611953e923577d0e10),
used by the locked nix2container Skopeo dependency. Its upstream image library
license is retained in [container-libs-LICENSE](container-libs-LICENSE).

The cache helper applies the existing fetchpatch normalization and verifies the
same fixed-output hash. Vendoring removes GitHub patch/API availability from
fresh image builds; it changes no patched code or Nix input revision. Remove this
copy when the lock no longer needs that upstream transport patch.

Patch context lines retain their required leading space before Go indentation;
the Git whitespace attribute exempts only that format-specific sequence.
