"""Cut a release: set the version, write the changelog, commit and tag.

    python tools/release.py                 preview the next version and its notes
    python tools/release.py next            release the next version
    python tools/release.py 0.5.0-beta      release this exact version (stage changes)
    python tools/release.py --summary       one line if there is something to release

The next version follows from the Conventional Commits since the last version
tag: a `feat` or a breaking change raises the minor number, anything else that
shows up in the changelog raises the patch number, and commits that don't show
up (docs, chore, style...) are no reason for a release.

A release sets `config/version` in project.godot, rebuilds CHANGELOG.md, commits
both files as `chore(release): v<version>` and tags that commit `v<version>`
with the notes as the tag message. Nothing is pushed. It then exports a build
of that version with tools/build.py, so every release stays playable.
"""

import datetime
import re
import subprocess
import sys
from pathlib import Path

import build

ROOT = Path(__file__).resolve().parent.parent
PROJECT = ROOT / "project.godot"
CHANGELOG = ROOT / "CHANGELOG.md"

FIRST_VERSION = "0.1.0-alpha"
VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-(alpha|beta|rc)(?:\.\d+)?)?$")
SUBJECT_RE = re.compile(r"^(\w+)(?:\(([^)]+)\))?(!)?: (.+)$")

# Commit type -> changelog section, in the order the sections are printed.
# Types not listed here (docs, chore, style, test, build, ci) are left out.
SECTIONS = {
    "feat": "Added",
    "fix": "Fixed",
    "perf": "Changed",
    "refactor": "Changed",
    "revert": "Reverted",
}


def git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, encoding="utf-8"
    )
    if result.returncode != 0:
        sys.exit(f"git {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result.stdout.strip()


def version_tags() -> list[str]:
    """Version tags, oldest first."""
    tags = git("tag", "--list", "v*", "--sort=creatordate").splitlines()
    return [tag for tag in tags if VERSION_RE.match(tag[1:])]


class Changes:
    """The commits of a range that belong in the changelog."""

    def __init__(self, commit_range: str) -> None:
        self.groups: dict[str, list[str]] = {}
        self.count = 0
        self.has_feature = False
        self.is_breaking = False

        log = git("log", "--reverse", "--format=%h%x1f%s%x1f%b%x1e", commit_range)
        for record in log.split("\x1e"):
            if not record.strip():
                continue
            # The separators count as whitespace, so stripping can eat the one before
            # an empty body. Pad instead of relying on it.
            fields = record.strip("\n").split("\x1f") + ["", ""]
            short_hash, subject, body = fields[:3]
            match = SUBJECT_RE.match(subject)
            if not match:
                continue
            kind, scope, bang, text = match.groups()
            section = SECTIONS.get(kind)
            if section is None:
                continue
            breaking = bool(bang) or "BREAKING CHANGE:" in body
            line = "- "
            if breaking:
                line += "**Breaking:** "
            if scope:
                line += f"**{scope}:** "
            line += f"{text} ({short_hash})"
            self.groups.setdefault(section, []).append(line)
            self.count += 1
            self.has_feature = self.has_feature or kind == "feat"
            self.is_breaking = self.is_breaking or breaking

    def notes(self) -> str:
        parts = []
        for section in dict.fromkeys(SECTIONS.values()):
            if section in self.groups:
                parts.append(f"### {section}\n\n" + "\n".join(self.groups[section]))
        return "\n\n".join(parts) or "No player-facing changes."


def unreleased() -> tuple[str | None, Changes]:
    """The last version tag and the changes made since."""
    tags = version_tags()
    last = tags[-1] if tags else None
    return last, Changes(f"{last}..HEAD" if last else "HEAD")


def next_version(last_tag: str | None, changes: Changes) -> str | None:
    """The version the unreleased changes call for, or None if they call for none."""
    if changes.count == 0:
        return None
    if last_tag is None:
        return FIRST_VERSION
    major, minor, patch, stage = VERSION_RE.match(last_tag[1:]).groups()
    major, minor, patch = int(major), int(minor), int(patch)
    if changes.is_breaking and major > 0:
        major, minor, patch = major + 1, 0, 0
    elif changes.has_feature or changes.is_breaking:
        minor, patch = minor + 1, 0
    else:
        patch += 1
    return f"{major}.{minor}.{patch}" + (f"-{stage}" if stage else "")


def build_changelog(new_version: str, new_changes: Changes) -> str:
    entries = []  # oldest first
    previous = None
    for tag in version_tags():
        changes = Changes(f"{previous}..{tag}" if previous else tag)
        date = git("log", "-1", "--format=%as", tag)
        entries.append((tag[1:], date, changes.notes()))
        previous = tag
    today = datetime.date.today().isoformat()
    entries.append((new_version, today, new_changes.notes()))

    text = "# Changelog\n\nWritten by `tools/release.py` from the commit history. Don't edit by hand.\n"
    for version, date, body in reversed(entries):
        text += f"\n## {version} ({date})\n\n{body}\n"
    return text


def set_version(version: str) -> None:
    text = PROJECT.read_text(encoding="utf-8")
    line = f'config/version="{version}"'
    if re.search(r"^config/version=.*$", text, flags=re.M):
        text = re.sub(r"^config/version=.*$", line, text, flags=re.M)
    else:
        text, count = re.subn(
            r"^(config/name=.*)$", rf"\1\n{line}", text, count=1, flags=re.M
        )
        if count == 0:
            sys.exit("project.godot has no config/name line to put the version after.")
    PROJECT.write_text(text, encoding="utf-8", newline="\n")


def release(version: str, changes: Changes) -> None:
    tag = f"v{version}"
    if not VERSION_RE.match(version):
        sys.exit(f"'{version}' is not a version like 0.2.0-alpha, 0.4.0-beta.2 or 1.0.0.")
    if tag in git("tag", "--list").splitlines():
        sys.exit(f"Tag {tag} already exists.")
    if git("diff", "--cached", "--name-only"):
        sys.exit("There are staged changes. Commit or unstage them first.")
    if git("status", "--porcelain", "--", "project.godot", "CHANGELOG.md"):
        # They would end up in the release commit.
        sys.exit("project.godot or CHANGELOG.md has uncommitted changes. Commit them first.")

    changelog = build_changelog(version, changes)
    set_version(version)
    CHANGELOG.write_text(changelog, encoding="utf-8", newline="\n")

    git("add", "project.godot", "CHANGELOG.md")
    git("commit", "-m", f"chore(release): {tag}")
    # `whitespace` keeps the "### Added" headings, which the default would strip as comments.
    git("tag", "-a", tag, "--cleanup=whitespace", "-m", f"{tag}\n\n{changes.notes()}")

    print(f"Released {tag}. Push with: git push origin main {tag}")

    # The release stands whether or not the build works; it can be redone with
    # `python tools/build.py release`.
    try:
        build.export(tag)
    except build.BuildError as error:
        print(f"No build of {tag}: {error}", file=sys.stderr)


def main() -> None:
    argument = sys.argv[1] if len(sys.argv) > 1 else ""
    last_tag, changes = unreleased()
    upcoming = next_version(last_tag, changes)
    since = f"since {last_tag}" if last_tag else "so far"

    if argument == "--summary":
        if upcoming:
            print(
                f"{changes.count} unreleased change(s) {since}; the next release would be"
                f" v{upcoming} (python tools/release.py next)."
            )
    elif argument == "":
        if upcoming:
            print(f"Next release: v{upcoming} ({changes.count} change(s) {since})\n")
            print(changes.notes())
        else:
            print(f"Nothing to release {since}.")
    elif argument == "next":
        if upcoming is None:
            sys.exit(f"Nothing to release {since}.")
        release(upcoming, changes)
    else:
        release(argument.removeprefix("v"), changes)


if __name__ == "__main__":
    main()
