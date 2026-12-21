---
name: release
description: Export a release build of this Godot game, raise its version, write the changelog and tag a release (tools/build.py, tools/release.py). Use when the user asks for a build, an exe or app to play, a version, a release, a changelog or a tag, after finishing a playable milestone (a new area or system, a balance pass, a round of fixes after a playtest), and when deciding how to word feat and fix commit subjects.
---

# release: builds, versions and the changelog

The scripts are in the game's own `tools/` folder (installed and updated by the kit's setup). Run them from the game
folder with `python` (`python3` on macOS).

- **Builds.** A run from the editor is a debug build. `python tools/build.py` exports a release build of the working
  tree to `<parent folder>/builds/<project folder>/latest/` (`run` also starts it). It uses the preset of this computer
  ("Windows Desktop" or "macOS" in `export_presets.cfg`) and needs that Godot version's export templates. The game must
  be closed before it can be rebuilt. A build shares the real save.
- **Version.** `application/config/version` in `project.godot`, read with
  `ProjectSettings.get_setting("application/config/version")`. Semantic versioning with a stage suffix while unfinished:
  `0.1.0-alpha` (the first release), later `0.4.0-beta`, then `1.0.0`. During alpha, the minor number rises for a new
  playable milestone and the patch number for fixes and tuning. A save format version is separate and only changes
  with the save format.
- **When to release.** A version marks a playable milestone (a new area, a new system, a finished balance pass, a round
  of fixes after a playtest). When one is finished, checked in the running game and committed, run
  `python tools/release.py next` without being asked, and say so. Don't release half-done work or after every commit.
- **Release.** `python tools/release.py next` works out the version from the commits since the last tag (`feat` or a
  breaking change → minor, fixes and other changelog entries → patch), sets it, rebuilds `CHANGELOG.md`, commits
  `chore(release): v<version>`, tags `v<version>` and exports a build into `builds/<project>/v<version>/` (redo a failed
  build with `python tools/build.py release`). Without an argument it only previews; pass a version for a stage change.
  It does not push: `git push origin main v<version>`.
- **Changelog.** Generated from commit subjects; never edit it by hand. `feat` → Added, `fix` → Fixed, `perf` and
  `refactor` → Changed; `docs`, `chore`, `style`, `test`, `build`, `ci` are left out. Write `feat` and `fix` subjects so a
  player could read them.
- **Pushing.** `tools/release.py` does not push; the `pre-push` hook prints a reminder when there are unreleased
  changes and never blocks.
