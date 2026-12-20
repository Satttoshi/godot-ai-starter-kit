"""Start a pipeline command detached from the terminal, so it survives the terminal
(or Claude Code) closing or crashing. Output goes to a log file.

    python run_detached.py --log .dump/make-asset/wooden_stool/run.log -- make_asset.py --id wooden_stool ...

Prints 'DETACHED pid=<n> log=<path>'. Watch the log for a line starting with
'RESULT', 'FAILED:' or 'PIPELINE_EXIT'.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from common import SCRIPTS_DIR


def main():
    argv = sys.argv[1:]
    if "--log" not in argv or "--" not in argv:
        print(__doc__)
        return 1
    log = Path(argv[argv.index("--log") + 1]).resolve()  # relative to the current directory
    cmd = argv[argv.index("--") + 1:]
    script = SCRIPTS_DIR / cmd[0] if not Path(cmd[0]).is_absolute() else Path(cmd[0])
    log.parent.mkdir(parents=True, exist_ok=True)
    # Wrapper appends an exit marker so watchers always see an end state.
    inner = (f"import runpy,sys; sys.argv={[str(script)] + cmd[1:]!r}; code=0\n"
             f"try:\n runpy.run_path({str(script)!r}, run_name='__main__')\n"
             f"except SystemExit as e:\n code=e.code if isinstance(e.code,int) else (0 if e.code is None else 1)\n"
             f"except BaseException as e:\n import traceback; traceback.print_exc(); code=1\n"
             f"print('PIPELINE_EXIT', code, flush=True); sys.exit(code)")
    flags = 0
    if sys.platform == "win32":
        flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
                 | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000))
    if log.exists():  # fresh log per launch, so an old PIPELINE_EXIT line can't fool a watcher
        log.replace(log.with_suffix(".prev.log"))
    out = open(log, "w", encoding="utf-8")
    kw = dict(cwd=str(SCRIPTS_DIR), stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
              env={**__import__("os").environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"})
    try:
        p = subprocess.Popen([sys.executable, "-c", inner], creationflags=flags, **kw)
    except OSError:  # breakaway not allowed in this environment: detach without it
        p = subprocess.Popen([sys.executable, "-c", inner],
                             creationflags=flags & ~0x01000000, **kw)
    try:  # make the job visible to status.py and the status line in every terminal
        import jobs
        jobs.register(p.pid, str(script), cmd[1:], log)
    except Exception as e:
        print(f"(could not register the job for status display: {e})")
    print(f"DETACHED pid={p.pid} log={log}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
