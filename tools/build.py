"""Export a release build of the game, the way a player would get it.

    python tools/build.py            build the working tree into <builds>/latest
    python tools/build.py run        the same, then start it
    python tools/build.py release    build into <builds>/v<version> (release.py does this)

<builds> is a folder named after the project in `builds` next to the project
folder (D:/Godot/builds/incremental-game), or the folder in GODOT_BUILDS. The
Godot binary is the newest console binary of the project's Godot version next
to the project folder, or the one in GODOT.

The build uses the "Windows Desktop" preset in export_presets.cfg and needs the
export templates of that Godot version. It is a release build: developer mode
is off, and it reads and writes the same save as a run from the editor.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECT = ROOT / "project.godot"
PRESET = "Windows Desktop"
NAME = ROOT.name


class BuildError(Exception):
    pass


def project_setting(key: str) -> str:
    text = PROJECT.read_text(encoding="utf-8")
    match = re.search(rf'^{re.escape(key)}=(.*)$', text, flags=re.M)
    if not match:
        raise BuildError(f"project.godot has no {key}.")
    return match.group(1)


def game_version() -> str:
    return project_setting("config/version").strip('"')


def godot_binary() -> Path:
    override = os.environ.get("GODOT")
    if override:
        if not Path(override).is_file():
            raise BuildError(f"GODOT points to '{override}', which is not a file.")
        return Path(override)
    # config/features=PackedStringArray("4.7", "Forward Plus")
    engine = re.search(r'"(\d+\.\d+)"', project_setting("config/features"))
    if not engine:
        raise BuildError("project.godot does not say which Godot version it needs.")
    pattern = f"Godot_v{engine.group(1)}*_console.exe"
    found = sorted(
        ROOT.parent.glob(pattern),
        key=lambda path: [int(n) for n in re.findall(r"\d+", path.name)],
    )
    if not found:
        raise BuildError(
            f"No {pattern} in {ROOT.parent}. Set GODOT to the Godot console binary."
        )
    return found[-1]


def builds_dir() -> Path:
    override = os.environ.get("GODOT_BUILDS")
    return Path(override) if override else ROOT.parent / "builds" / NAME


def git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, encoding="utf-8"
    )
    return result.stdout.strip() if result.returncode == 0 else ""


class EditorConnection:
    """Keeps an open editor's MCP connection alive across a headless export.

    The headless Godot loads the MCP Toolkit plugin too. It would write a new
    token over the editor's, replace the editor's entry in the machine-wide
    registry and delete that entry on exit, after which the MCP tools no longer
    find the editor. So the token goes to a throwaway file and the registry is
    put back as it was.
    """

    def __init__(self) -> None:
        self.registry = Path(os.environ.get("APPDATA", "")) / "godot-mcp-toolkit"
        self.files: dict[Path, bytes] = {}

    def __enter__(self) -> dict[str, str]:
        if self.registry.is_dir():
            for path in self.registry.rglob("*.json"):
                self.files[path] = path.read_bytes()
        scratch = Path(tempfile.mkdtemp(prefix="godot-build-"))
        self.scratch = scratch
        return {**os.environ, "GODOT_MCP_TOKEN_PATH": str(scratch / "mcp_token")}

    def __exit__(self, *_) -> None:
        if self.registry.is_dir():
            for path in self.registry.rglob("*.json"):
                if path not in self.files:
                    path.unlink(missing_ok=True)
        for path, content in self.files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        shutil.rmtree(self.scratch, ignore_errors=True)


def export(folder_name: str) -> Path:
    """Export into <builds>/<folder_name> and return the path of the exe."""
    godot = godot_binary()
    folder = builds_dir() / folder_name
    exe = folder / f"{NAME}.exe"
    folder.mkdir(parents=True, exist_ok=True)
    if exe.exists():
        try:
            exe.open("ab").close()
        except OSError:
            raise BuildError(f"{exe} is still running. Close the game first.")

    commit = git("rev-parse", "--short", "HEAD") or "unknown"
    dirty = bool(git("status", "--porcelain"))
    started = time.time()
    with EditorConnection() as environment:
        result = subprocess.run(
            [str(godot), "--path", str(ROOT), "--headless", "--export-release", PRESET, str(exe)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=environment,
        )
    log = result.stdout + result.stderr
    fresh = exe.exists() and exe.stat().st_mtime >= started - 1
    if result.returncode != 0 or not fresh:
        # Godot's export log is one line per packed file; only the complaints help.
        problems = [line for line in log.splitlines() if "ERROR" in line or "error" in line]
        raise BuildError("The export failed.\n" + "\n".join(problems or log.splitlines()[-20:]))

    info = f"version {game_version()}\ncommit  {commit}{' + uncommitted changes' if dirty else ''}\n"
    info += f"built   {time.strftime('%Y-%m-%d %H:%M')}\n"
    (folder / "build-info.txt").write_text(info, encoding="utf-8", newline="\n")

    print(f"Built {exe} in {time.time() - started:.0f} s ({info.splitlines()[1].strip()}).")
    return exe


def run(exe: Path) -> None:
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(exe)], cwd=exe.parent, creationflags=flags, close_fds=True)
    print("Started. It uses the real save, not the developer one.")


def main() -> None:
    argument = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if argument == "":
            export("latest")
        elif argument == "run":
            run(export("latest"))
        elif argument == "release":
            export(f"v{game_version()}")
        else:
            sys.exit(__doc__)
    except BuildError as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
