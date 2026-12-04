#!/usr/bin/env python3
"""Update the url + sha256 entries of the Homebrew formula for a release tag.

Usage: update_tap_formula.py <formula.rb> <tag> <sha_dir>

<sha_dir> must contain kumo-<platform>.sha256 for every platform listed in
PLATFORMS (content: "<64 hex chars>  <file name>").

The formula is only written when every check passes; on any problem the script
exits non-zero and leaves the file untouched.
"""
import re
import sys
from pathlib import Path

TAG_RE = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
PLATFORMS = ("macos-aarch64", "macos-x86_64", "linux-aarch64", "linux-x86_64")

# url "https://github.com/<owner>/<repo>/releases/download/vX.Y.Z/kumo-<platform>.tar.gz"
# sha256 "<64 hex>"
ENTRY_RE = re.compile(
    r'(url "https://github\.com/[^/"]+/[^/"]+/releases/download/)v[0-9][0-9.]*'
    r'(/kumo-(?P<plat>[a-z0-9_-]+)\.tar\.gz"\n\s*sha256 ")[0-9a-f]{64}(")'
)


def fail(message: str) -> "NoReturn":
    print(f"error: {message}", file=sys.stderr)
    sys.exit(1)


def main(argv: list) -> int:
    if len(argv) != 4:
        fail(f"usage: {argv[0]} <formula.rb> <tag> <sha_dir>")

    formula, tag, sha_dir = Path(argv[1]), argv[2], Path(argv[3])

    if not TAG_RE.match(tag):
        fail(f"'{tag}' is not a release tag (expected vX.Y.Z)")
    if not formula.is_file():
        fail(f"formula not found: {formula}")

    hashes = {}
    for plat in PLATFORMS:
        sha_file = sha_dir / f"kumo-{plat}.sha256"
        if not sha_file.is_file():
            fail(f"missing checksum file: {sha_file}")
        words = sha_file.read_text().split()
        if not words or not SHA_RE.match(words[0]):
            fail(f"malformed checksum in {sha_file}")
        hashes[plat] = words[0]

    source = formula.read_text()
    replaced = []

    def rewrite(match: "re.Match") -> str:
        plat = match.group("plat")
        if plat not in hashes:
            fail(f"formula references unknown platform '{plat}'")
        replaced.append(plat)
        return f"{match.group(1)}{tag}{match.group(2)}{hashes[plat]}{match.group(4)}"

    updated = ENTRY_RE.sub(rewrite, source)

    if sorted(replaced) != sorted(PLATFORMS):
        fail(f"expected one entry per platform {list(PLATFORMS)}, rewrote {replaced}")

    if updated == source:
        print(f"formula already at {tag}; nothing to change")
        return 0

    formula.write_text(updated)
    print(f"updated {len(replaced)} entries to {tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
