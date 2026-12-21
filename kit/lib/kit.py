"""Set up a Godot project for the kit, check it, and feed each session its working rules.

    python kit.py setup      [--project DIR] [--godot P] [--blender P] [--comfy-python P]
    python kit.py status     [--project DIR]
    python kit.py machine    [--godot P] [--blender P] [--comfy-python P] [--comfy-url U]
    python kit.py session-start            (SessionStart hook; prints the rules for a Godot project)

setup is safe to run again (it is also how a game gets the kit's newer files):
  * template files (tools/, .githooks/, vfx/ and world/lighting/ support files, .gitattributes, .editorconfig,
    export_presets.cfg) are copied in when missing, and updated when the game still has the kit's old copy
    unchanged. A file the game changed itself is left alone and reported. What was installed is recorded in
    .claude/game/kit-lock.json.
  * .gitignore gets the kit's lines; project.godot gets the MCP Toolkit plugin and its autoload.
  * the Godot MCP Toolkit addon is copied in when missing (from the starter repo on GitHub).
  * .claude/settings.json enables the plugin; .mcp.json starts the Godot MCP bridge on Windows and macOS.
  * .claude/game/ gets the game's own copies of the style files, so they can be changed per game.
  * CLAUDE.md is created from the kit's template when the game has none.
  * this computer: ~/.claude/godot-kit/machine.json (tool paths, found automatically where possible) and the
    status line in .claude/settings.local.json.
Standard library only. Works on Windows and macOS (and Linux).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gamekit  # noqa: E402

KIT = gamekit.KIT_ROOT
TEMPLATE = KIT / "template"
MARKETPLACE = "godot-ai-starter-kit"
PLUGIN = "godot-kit"
REPO = "Satttoshi/godot-ai-starter-kit"
ADDON = "addons/godot_mcp_toolkit"
LOCK = Path(".claude") / "game" / "kit-lock.json"
# The game's own copies of per-game files, made on setup so they are visibly the game's to change.
GAME_FILES = [("meshy-asset", "style.txt"), ("make-texture", "style.txt"), ("make-vfx", "style.json")]
GAME_CONFIGS = {"light-scene": {"game_scene": "res://main.tscn", "views": []}}
MCP_LAUNCH = ("const {spawn}=require('child_process');"
              "const p=spawn('npx',['-y','@npgamedev/godot-mcp-server@latest'],"
              "{stdio:'inherit',shell:process.platform==='win32'});"
              "p.on('exit',c=>process.exit(c??0));")
WIN, MAC = sys.platform == "win32", sys.platform == "darwin"


def sha(data: bytes) -> str:
    return hashlib.sha1(data.replace(b"\r\n", b"\n")).hexdigest()


def read_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except ValueError:
        raise SystemExit(f"FAILED: {p} is not valid JSON. Fix it by hand, then run setup again.")


def write_json(p: Path, data: dict):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def kit_version() -> str:
    try:
        out = subprocess.run(["git", "-C", str(KIT), "log", "-1", "--format=%h %cs"], capture_output=True,
                             text=True, timeout=10).stdout.strip()
        if out:
            return out
    except Exception:
        pass
    return KIT.parent.name if re.match(r"^[0-9a-f]{7,}$", KIT.name) is None else KIT.name


# ---------------------------------------------------------------- template files

def template_files() -> list[Path]:
    return sorted(p for p in TEMPLATE.rglob("*") if p.is_file() and p.name != "gitignore.txt")


def render(rel: str, data: bytes, project: Path) -> bytes:
    if rel == "export_presets.cfg":
        return data.replace(b"{{NAME}}", project.name.encode("utf-8"))
    return data


def plan_files(project: Path):
    """(rel, action, new_bytes) with action in: add, update, same, changed (by the game), kit-old."""
    lock = read_json(project / LOCK).get("files", {})
    out = []
    for src in template_files():
        rel = src.relative_to(TEMPLATE).as_posix()
        new = render(rel, src.read_bytes(), project)
        dest = project / rel
        if not dest.exists():
            out.append((rel, "add", new))
            continue
        have = sha(dest.read_bytes())
        if have == sha(new):
            out.append((rel, "same", new))
        elif rel == "export_presets.cfg":
            out.append((rel, "changed", new))      # presets are the game's once they exist
        elif lock.get(rel) == have:
            out.append((rel, "update", new))       # still the kit's old copy: safe to replace
        else:
            out.append((rel, "changed", new))
    return out


def install_files(project: Path, report: list[str]):
    lock_path = project / LOCK
    lock = read_json(lock_path)
    files = lock.setdefault("files", {})
    for rel, action, new in plan_files(project):
        dest = project / rel
        if action in ("add", "update"):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(new)
            if rel.startswith(".githooks/"):
                os.chmod(dest, 0o755)
            files[rel] = sha(new)
            report.append(f"{'added' if action == 'add' else 'updated'}  {rel}")
        elif action == "same":
            files[rel] = sha(new)
        else:
            report.append(f"kept     {rel}  (the game changed it; the kit's version is in {TEMPLATE / rel})")
    lock["kit"] = kit_version()
    write_json(lock_path, lock)


def merge_gitignore(project: Path, report: list[str]):
    p = project / ".gitignore"
    have = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
    want = (TEMPLATE / "gitignore.txt").read_text(encoding="utf-8").splitlines()
    missing = [l for l in want if l.strip() and not l.startswith("#") and l not in have]
    if missing:
        text = "\n".join(have).rstrip() + ("\n\n" if have else "") + "# Godot AI kit\n" + "\n".join(missing) + "\n"
        p.write_text(text.lstrip("\n"), encoding="utf-8", newline="\n")
        report.append(f"updated  .gitignore (+{len(missing)} lines)")


# ---------------------------------------------------------------- project.godot and the MCP addon

def ensure_addon(project: Path, report: list[str]):
    dest = project / ADDON
    if dest.exists():
        return
    local = KIT.parent / ADDON  # running from a checkout of the starter repo
    if local.exists():
        shutil.copytree(local, dest)
        report.append(f"added    {ADDON}/ (from {local.parent.parent})")
        return
    url = f"https://codeload.github.com/{REPO}/tar.gz/refs/heads/main"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "godot-kit-setup"}), timeout=120) as r:
        data = r.read()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        prefix = None
        for m in tar.getmembers():
            parts = m.name.split("/", 1)
            if len(parts) < 2 or not parts[1].startswith(ADDON + "/") or not m.isfile():
                continue
            prefix = parts[0]
            target = project / parts[1]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(m).read())
    if prefix is None:
        raise SystemExit(f"FAILED: the starter repo on GitHub has no {ADDON}/.")
    report.append(f"added    {ADDON}/ (downloaded from github.com/{REPO})")


def set_ini(text: str, section: str, key: str, value: str) -> str:
    """Set key=value in [section] of project.godot, keeping everything else as it is."""
    lines = text.split("\n")
    start = next((i for i, l in enumerate(lines) if l.strip() == f"[{section}]"), None)
    if start is None:
        return text.rstrip("\n") + f"\n\n[{section}]\n\n{key}={value}\n"
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("[")), len(lines))
    for i in range(start + 1, end):
        if lines[i].split("=", 1)[0] == key:
            lines[i] = f"{key}={value}"
            return "\n".join(lines)
    insert = end
    while insert > start + 1 and not lines[insert - 1].strip():
        insert -= 1
    lines.insert(insert, f"{key}={value}")
    return "\n".join(lines)


def ensure_project_settings(project: Path, report: list[str]):
    p = project / "project.godot"
    text = p.read_text(encoding="utf-8")
    new = text
    cfg = f"res://{ADDON}/plugin.cfg"
    m = re.search(r"^enabled=PackedStringArray\((.*)\)$", text, flags=re.M)
    if not m or cfg not in m.group(1):
        items = [s for s in re.findall(r'"([^"]*)"', m.group(1))] if m else []
        items.append(cfg)
        new = set_ini(new, "editor_plugins", "enabled", "PackedStringArray(" + ", ".join(f'"{s}"' for s in items) + ")")
    if "MCPRuntimeServer=" not in new:
        new = set_ini(new, "autoload", "MCPRuntimeServer", f'"*res://{ADDON}/runtime/mcp_runtime_server.gd"')
    if not re.search(r"^config/version=", new, flags=re.M):
        new = set_ini(new, "application", "config/version", '"0.0.0"')
    if new != text:
        p.write_text(new, encoding="utf-8", newline="\n")
        report.append("updated  project.godot (MCP Toolkit plugin, its autoload, config/version)")


# ---------------------------------------------------------------- Claude settings

def ensure_claude_settings(project: Path, report: list[str]):
    p = project / ".claude" / "settings.json"
    s = read_json(p)
    before = json.dumps(s, sort_keys=True)
    s.setdefault("enabledPlugins", {})[f"{PLUGIN}@{MARKETPLACE}"] = True
    s.setdefault("extraKnownMarketplaces", {}).setdefault(
        MARKETPLACE, {"source": {"source": "github", "repo": REPO}, "autoUpdate": True})
    servers = s.setdefault("enabledMcpjsonServers", [])
    if "godot-mcp-toolkit" not in servers:
        servers.append("godot-mcp-toolkit")
    if json.dumps(s, sort_keys=True) != before:
        write_json(p, s)
        report.append("updated  .claude/settings.json (kit plugin, marketplace, Godot MCP server)")

    mcp = project / ".mcp.json"
    m = read_json(mcp)
    server = m.setdefault("mcpServers", {}).get("godot-mcp-toolkit")
    if not server or server.get("command") == "cmd":   # "cmd /c npx" (what the dock writes on Windows) fails on a Mac
        m["mcpServers"]["godot-mcp-toolkit"] = {
            "command": "node", "args": ["-e", MCP_LAUNCH], "env": {"GODOT_MCP_CONFIG_VERSION": "1"}}
        write_json(mcp, m)
        report.append("updated  .mcp.json (Godot MCP bridge, works on Windows and macOS)")


def ensure_game_files(project: Path, report: list[str]):
    for skill, name in GAME_FILES:
        dest = gamekit.game_skill_dir(skill, project) / name
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(gamekit.SKILLS_DIR / skill / name, dest)
            report.append(f"added    {dest.relative_to(project).as_posix()} (the game's art style: agree it with the user)")
    for skill, cfg in GAME_CONFIGS.items():
        dest = gamekit.game_skill_dir(skill, project) / "config.json"
        if not dest.exists():
            write_json(dest, cfg)
            report.append(f"added    {dest.relative_to(project).as_posix()}")
    claude_md = project / "CLAUDE.md"
    if not claude_md.exists():
        text = (KIT / "CLAUDE.template.md").read_text(encoding="utf-8").replace("{{NAME}}", project.name)
        claude_md.write_text(text, encoding="utf-8", newline="\n")
        report.append("added    CLAUDE.md (fill in what the game is as it takes shape)")


# ---------------------------------------------------------------- this computer

def find_tool(name: str) -> str | None:
    if name == "godot":
        cands = [*sorted(Path("/Applications").glob("Godot*.app/Contents/MacOS/Godot"))] if MAC else []
        for d in (Path.cwd(), Path.cwd().parent):  # Windows: Godot zips are often unpacked next to the projects
            cands += sorted(d.glob("Godot_v*_console.exe"), key=lambda p: [int(n) for n in re.findall(r"\d+", p.name)])[::-1]
        on_path = shutil.which("godot") or shutil.which("godot4")
    elif name == "blender":
        cands = [Path("/Applications/Blender.app/Contents/MacOS/Blender")] if MAC else []
        if WIN:
            cands += sorted(Path("C:/Program Files/Blender Foundation").glob("Blender*/blender.exe"))[::-1]
        on_path = shutil.which("blender")
    else:
        return None
    if on_path:
        return on_path
    for c in cands:
        if c.exists():
            return c.as_posix()
    return None


def ensure_machine(args, report: list[str]) -> dict:
    m = gamekit.machine()
    before = dict(m)
    for key, val in (("godot", args.godot), ("blender", args.blender), ("comfy_python", args.comfy_python),
                     ("comfy_url", getattr(args, "comfy_url", None))):
        if val:
            m[key] = val
    for key in ("godot", "blender"):
        if not m.get(key) or not Path(m[key]).exists():
            found = find_tool(key)
            if found:
                m[key] = found
    if m != before:
        write_json(gamekit.MACHINE_FILE, m)
        report.append(f"updated  {gamekit.MACHINE_FILE}")
    for key, why in (("godot", "every skill"), ("blender", "meshy-asset props")):
        if not m.get(key) or not Path(m[key]).exists():
            report.append(f"MISSING  {key} on this computer (needed by {why}): kit.py machine --{key} <path>")
    return m


def ensure_statusline(project: Path, report: list[str]):
    shim = gamekit.MACHINE_DIR / "statusline.py"
    shim.parent.mkdir(parents=True, exist_ok=True)
    shim.write_text(STATUSLINE_SHIM, encoding="utf-8", newline="\n")
    (gamekit.MACHINE_DIR / "plugin_root.txt").write_text(str(KIT), encoding="utf-8")
    p = project / ".claude" / "settings.local.json"
    s = read_json(p)
    cmd = f'"{Path(sys.executable).as_posix()}" "{shim.as_posix()}"'
    cur = (s.get("statusLine") or {}).get("command", "")
    if cur and "godot-kit" not in cur and "session_changes" not in cur:
        report.append("kept     .claude/settings.local.json statusLine (it is your own; the kit's is " + cmd + ")")
        return
    if cur != cmd:
        s["statusLine"] = {"type": "command", "command": cmd, "refreshInterval": 10}
        write_json(p, s)
        report.append("updated  .claude/settings.local.json (status line: this session's uncommitted files)")


STATUSLINE_SHIM = '''"""Status line of the Godot AI kit. Finds the installed plugin (its folder changes with every update)."""
import subprocess, sys
from pathlib import Path
here = Path(__file__).resolve().parent
try:
    root = Path((here / "plugin_root.txt").read_text(encoding="utf-8").strip())
    script = root / "scripts" / "session_changes.py"
    raw = sys.stdin.buffer.read()
    out = subprocess.run([sys.executable, str(script), "statusline"], input=raw, capture_output=True, timeout=9).stdout
    sys.stdout.buffer.write(out)
except Exception as e:
    print(f"kit | status line unavailable ({type(e).__name__})")
'''


def git_hooks(project: Path, report: list[str]):
    if not (project / ".git").exists():
        report.append("note     not a git repository yet: run `git init`, then setup again for the commit hooks")
        return
    cur = subprocess.run(["git", "-C", str(project), "config", "core.hooksPath"], capture_output=True, text=True).stdout.strip()
    if cur != ".githooks":
        subprocess.run(["git", "-C", str(project), "config", "core.hooksPath", ".githooks"], check=False)
        report.append("set      git core.hooksPath = .githooks (Conventional Commits)")


# ---------------------------------------------------------------- commands

def cmd_setup(a):
    project = Path(a.project).resolve() if a.project else gamekit.find_project()
    report: list[str] = []
    install_files(project, report)
    merge_gitignore(project, report)
    ensure_addon(project, report)
    ensure_project_settings(project, report)
    ensure_claude_settings(project, report)
    ensure_game_files(project, report)
    ensure_machine(a, report)
    ensure_statusline(project, report)
    git_hooks(project, report)
    print(f"Godot AI kit ({kit_version()}) set up in {project}")
    print("\n".join("  " + r for r in report) or "  everything was already up to date")
    print("\nNext: open the project in Godot once (the MCP plugin starts), then restart Claude Code so it "
          "connects. Check Meshy with mcp__meshy__get_balance.")


def cmd_status(a):
    try:
        project = Path(a.project).resolve() if a.project else gamekit.find_project()
    except gamekit.NoProject as e:
        print(e)
        return
    for line in status_lines(project):
        print(line)


def status_lines(project: Path) -> list[str]:
    out = []
    plan = plan_files(project)
    todo = [f"{act}: {rel}" for rel, act, _ in plan if act in ("add", "update")]
    kept = [rel for rel, act, _ in plan if act == "changed"]
    if todo:
        out.append(f"Kit files missing or out of date in this game ({len(todo)}): " + ", ".join(todo[:6])
                   + (" ..." if len(todo) > 6 else "") + ". Run kit setup to bring them in.")
    if kept:
        out.append("Kit files this game changed itself (kept): " + ", ".join(kept[:6]))
    if not (project / ADDON).exists():
        out.append(f"The Godot MCP Toolkit ({ADDON}) is missing: run kit setup.")
    m = gamekit.machine()
    for key in ("godot", "blender"):
        if not m.get(key) or not Path(m[key]).exists():
            out.append(f"'{key}' is not set for this computer in {gamekit.MACHINE_FILE}: run kit.py machine.")
    return out


def cmd_machine(a):
    report: list[str] = []
    m = ensure_machine(a, report)
    print(json.dumps(m, indent=2))
    print("\n".join(report))


def cmd_session_start(_a):
    """SessionStart hook: the kit's working rules plus a short status, only inside a Godot project."""
    try:
        project = gamekit.find_project()
    except gamekit.NoProject:
        return
    try:
        (gamekit.MACHINE_DIR / "plugin_root.txt").parent.mkdir(parents=True, exist_ok=True)
        (gamekit.MACHINE_DIR / "plugin_root.txt").write_text(str(KIT), encoding="utf-8")
    except OSError:
        pass
    py = "python" if WIN else "python3"
    parts = [f"# Godot AI kit, this session\n\n- Kit {kit_version()}, installed at `{KIT}`.\n"
             f"- Run the kit's Python scripts with `{py}` on this computer ({sys.platform}).\n"
             f"- Kit setup and status: `{py} \"{KIT / 'lib' / 'kit.py'}\" setup` (or `status`)."]
    try:
        issues = status_lines(project)
    except Exception as e:  # never break a session start
        issues = [f"kit status failed: {e}"]
    if issues:
        parts.append("- Needs attention (tell the user once, briefly):\n" + "\n".join(f"  - {i}" for i in issues))
    parts.append("\n" + (KIT / "rules.md").read_text(encoding="utf-8"))
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(parts))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("setup", "machine"):
        s = sub.add_parser(name)
        if name == "setup":
            s.add_argument("--project")
        s.add_argument("--godot"); s.add_argument("--blender"); s.add_argument("--comfy-python")
        s.add_argument("--comfy-url")
    st = sub.add_parser("status"); st.add_argument("--project")
    sub.add_parser("session-start")
    a = ap.parse_args()
    {"setup": cmd_setup, "status": cmd_status, "machine": cmd_machine, "session-start": cmd_session_start}[a.cmd](a)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "session-start":
        try:
            main()
        except BaseException:
            pass  # a session must always start
        sys.exit(0)
    main()
