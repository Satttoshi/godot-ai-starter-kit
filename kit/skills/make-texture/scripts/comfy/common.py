"""Shared helpers for the make-asset pipeline: config, plain-language errors,
and a small ComfyUI HTTP client. Standard library only."""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[2]  # <kit>/skills/make-texture
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SKILL_DIR.parent.parent / "lib"))
import gamekit  # noqa: E402

# Workflows are built from the ComfyUI install of this computer (build_workflows.py) and kept per machine;
# the copies shipped with the kit are used until then.
WORKFLOWS_DIR = gamekit.MACHINE_DIR / "comfy-workflows"
SHIPPED_WORKFLOWS_DIR = SKILL_DIR / "workflows"
PROJECT_DIR = gamekit.project_dir()


class PipelineError(Exception):
    """An error with a plain explanation (what) and a suggestion (hint)."""

    def __init__(self, what: str, hint: str = ""):
        super().__init__(what)
        self.what = what
        self.hint = hint


def run_main(main):
    """Run main(); turn PipelineError into a readable message and exit code 2."""
    try:
        sys.exit(main() or 0)
    except PipelineError as e:
        print("\n" + "=" * 70, flush=True)
        print("FAILED: " + e.what)
        if e.hint:
            print("TRY:    " + e.hint)
        print("=" * 70, flush=True)
        sys.exit(2)
    except KeyboardInterrupt:
        print("\nStopped by user.")
        sys.exit(130)


def log(msg: str):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def load_config() -> dict:
    return gamekit.load_config("make-texture")


def load_workflow(name: str):
    for d in (WORKFLOWS_DIR, SHIPPED_WORKFLOWS_DIR):
        api_p, meta_p = d / f"{name}.api.json", d / f"{name}.meta.json"
        if api_p.exists() and meta_p.exists():
            return json.loads(api_p.read_text(encoding="utf-8")), json.loads(meta_p.read_text(encoding="utf-8"))
    raise PipelineError(f"Workflow '{name}' hasn't been built yet.",
                        "Run: python <kit>/skills/make-texture/scripts/comfy/build_workflows.py")


def project_path(rel: str) -> Path:
    return (PROJECT_DIR / rel).resolve()


def find_template(cfg: dict, filename: str) -> Path:
    """Locate a ComfyUI built-in template file. Uses config dir, else searches the
    Comfy Desktop install (its venv path changes between updates)."""
    d = cfg.get("comfy_templates_dir")
    if d and (Path(d) / filename).exists():
        return Path(d) / filename
    root = Path(os.environ.get("LOCALAPPDATA", "")) / "Comfy-Desktop" / "ComfyUI-Installs"
    hits = sorted(root.glob(f"**/comfyui_workflow_templates_json/templates/{filename}"),
                  key=lambda p: p.stat().st_mtime, reverse=True)
    if hits:
        return hits[0]
    raise PipelineError(f"Can't find the ComfyUI template file '{filename}'.",
                        "Set comfy_templates_dir in ~/.claude/godot-kit/machine.json to the folder holding "
                        "ComfyUI's template .json files, or export the workflow from the ComfyUI UI "
                        "(Workflow > Export) and pass it with --template.")


# ---------------------------------------------------------------- ComfyUI client

class Comfy:
    def __init__(self, url: str):
        self.url = url.rstrip("/")
        self.client_id = "make-asset-" + uuid.uuid4().hex[:8]

    def _req(self, path, data=None, method=None, timeout=60, headers=None, raw=False):
        body = None
        hdrs = dict(headers or {})
        if data is not None and not isinstance(data, (bytes, bytearray)):
            body = json.dumps(data).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        elif data is not None:
            body = bytes(data)
        req = urllib.request.Request(self.url + path, data=body, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                payload = r.read()
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")
            raise _HttpError(e.code, text) from None
        except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
            raise PipelineError(
                f"Can't reach ComfyUI at {self.url} ({getattr(e, 'reason', e)}).",
                "Start Comfy Desktop and wait until its UI has loaded, then run the command again.")
        if raw:
            return payload
        return json.loads(payload) if payload else None

    def ping(self):
        return self._req("/system_stats", timeout=10)

    def object_info(self):
        return self._req("/object_info", timeout=120)

    def models(self, folder):
        return self._req(f"/models/{folder}", timeout=30) or []

    def queue_busy(self) -> int:
        q = self._req("/queue", timeout=20)
        return len(q.get("queue_running", [])) + len(q.get("queue_pending", []))

    def wait_until_idle(self, max_wait=2700):  # one 3D job can take 15 min; allow for a queue
        """Never run two GPU jobs at once: wait for anything already queued."""
        start = time.time()
        n = self.queue_busy()
        if n:
            log(f"ComfyUI already has {n} job(s) queued or running; waiting for them to finish...")
        while n:
            if time.time() - start > max_wait:
                raise PipelineError(
                    "ComfyUI stayed busy with another job (possibly one started by hand) for "
                    f"{max_wait // 60} minutes.",
                    "Let that job finish or cancel it in the ComfyUI queue panel, then re-run.")
            time.sleep(5)
            n = self.queue_busy()

    def job_state(self, prompt_id: str) -> str:
        """'queued', 'done' or 'unknown' for a prompt id (used to re-attach after a crash)."""
        q = self._req("/queue", timeout=20)
        for item in q.get("queue_running", []) + q.get("queue_pending", []):
            if len(item) > 1 and item[1] == prompt_id:
                return "queued"
        try:
            h = self._req(f"/history/{prompt_id}", timeout=30)
        except _HttpError:
            h = None
        return "done" if (h or {}).get(prompt_id) else "unknown"

    def free_vram(self):
        """Unload all models so the next stage gets the whole GPU."""
        try:
            self._req("/free", {"unload_models": True, "free_memory": True}, method="POST")
        except _HttpError:
            pass
        time.sleep(2)

    def upload_image(self, path: Path) -> str:
        boundary = "----makeasset" + uuid.uuid4().hex
        data = Path(path).read_bytes()
        name = f"make-asset_{Path(path).stem}_{uuid.uuid4().hex[:6]}{Path(path).suffix}"
        parts = []
        for field, value in (("overwrite", "true"), ("type", "input")):
            parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"\r\n\r\n{value}\r\n".encode())
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{name}\"\r\n"
            f"Content-Type: image/png\r\n\r\n".encode() + data + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        res = self._req("/upload/image", b"".join(parts), method="POST",
                        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        sub = res.get("subfolder") or ""
        return f"{sub}/{res['name']}" if sub else res["name"]

    def submit(self, prompt: dict) -> str:
        try:
            res = self._req("/prompt", {"prompt": prompt, "client_id": self.client_id}, method="POST")
        except _HttpError as e:
            raise explain_submit_error(e.text) from None
        return res["prompt_id"]

    def wait(self, prompt_id: str, timeout: int, label: str) -> dict:
        start = time.time()
        last_note = start
        while True:
            try:
                h = self._req(f"/history/{prompt_id}", timeout=30)
            except _HttpError:
                h = None
            entry = (h or {}).get(prompt_id)
            if entry:
                status = entry.get("status", {})
                if status.get("status_str") == "error" or not status.get("completed", True):
                    raise explain_execution_error(status)
                return entry
            now = time.time()
            if now - start > timeout:
                try:
                    self._req("/interrupt", {}, method="POST")
                except Exception:
                    pass
                raise PipelineError(
                    f"{label} took longer than {timeout // 60} minutes and was stopped.",
                    "Check the ComfyUI window for a stuck job or a model still downloading. If the GPU "
                    "was busy with something else (a game, another tool), close it and retry.")
            if now - last_note >= 30:
                log(f"  ...{label} still running ({int(now - start)}s)")
                last_note = now
            time.sleep(2)

    def download(self, fileinfo: dict, dest: Path):
        q = urllib.parse.urlencode({"filename": fileinfo["filename"],
                                    "subfolder": fileinfo.get("subfolder", ""),
                                    "type": fileinfo.get("type", "output")})
        data = self._req(f"/view?{q}", raw=True, timeout=300)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return dest


class _HttpError(Exception):
    def __init__(self, code, text):
        super().__init__(f"HTTP {code}: {text[:500]}")
        self.code = code
        self.text = text


def explain_submit_error(text: str) -> PipelineError:
    try:
        j = json.loads(text)
    except ValueError:
        return PipelineError(f"ComfyUI rejected the job: {text[:300]}")
    details = []
    missing_value = False
    for nid, ne in (j.get("node_errors") or {}).items():
        for err in ne.get("errors", []):
            d = f"node {nid} ({ne.get('class_type')}): {err.get('message')} {err.get('details', '')}".strip()
            details.append(d)
            if "not in list" in d.lower() or "value_not_in_list" in str(err.get("type")):
                missing_value = True
    top = (j.get("error") or {}).get("message", "ComfyUI rejected the job")
    what = top + (": " + "; ".join(details) if details else "")
    if "not found" in top.lower() and "class_type" in text:
        hint = ("ComfyUI no longer knows one of the node types. ComfyUI was probably updated; "
                "regenerate the workflows: python <kit>/skills/make-texture/scripts/comfy/build_workflows.py")
    elif missing_value:
        hint = ("A model file the workflow expects is missing or was renamed. Check the file names "
                "above against D:\\Comfy\\models, then regenerate the workflows with build_workflows.py.")
    else:
        hint = "Regenerate the workflows with build_workflows.py; if it still fails, ComfyUI changed and the skill needs updating."
    return PipelineError(what, hint)


def explain_execution_error(status: dict) -> PipelineError:
    msg, node = "", ""
    for kind, data in status.get("messages", []):
        if kind == "execution_error":
            msg = data.get("exception_message", "")
            node = f"{data.get('node_type')} (node {data.get('node_id')})"
        elif kind == "execution_interrupted":
            return PipelineError("The ComfyUI job was interrupted (cancelled in the UI or ComfyUI restarted).",
                                 "Just run the same command again.")
    low = msg.lower()
    if "out of memory" in low or "outofmemory" in low or "cuda error: out of memory" in low:
        return PipelineError(f"The GPU ran out of memory in {node}.",
                             "Close other GPU-heavy programs (games, browsers with video, other AI tools), "
                             "make sure nothing else is queued in ComfyUI, then retry. If it keeps happening, "
                             "lower bake_texture_size (or image_size) under 'defaults' in config.json.")
    if "unable to allocate" in low or "memoryerror" in low or "not enough memory" in low or "defaultcpuallocator" in low:
        return PipelineError(f"The PC ran out of system RAM (not GPU memory) in {node}. The 3D step needs about "
                             "10 GB of free RAM on top of what ComfyUI already holds.",
                             "Close memory-heavy programs (game launchers like Overwolf, browsers, Discord, a second "
                             "IDE), then retry the same asset; the run was not counted as an attempt. If it keeps "
                             "happening, restart Comfy Desktop before a batch (it keeps the image model in RAM) or "
                             "enlarge the Windows page file.")
    return PipelineError(f"ComfyUI failed in {node or 'an unknown node'}: {msg.strip()[:400] or 'no message'}",
                         "Look at the ComfyUI console window for the full error. Retrying with another --seed "
                         "sometimes helps; if every retry fails the same way, ComfyUI or a model is broken.")


def outputs_of(entry: dict, node_id: str) -> dict:
    return (entry.get("outputs") or {}).get(str(node_id)) or {}


def apply_patch(prompt: dict, point, value):
    """point = [node_id, input_name]"""
    nid, field = point
    if nid not in prompt:
        raise PipelineError(f"Workflow is missing node {nid}.",
                            "Regenerate the workflows with build_workflows.py.")
    prompt[nid]["inputs"][field] = value


# ---------------------------------------------------------------- one pipeline at a time

def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":  # os.kill would terminate the process on Windows
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class PipelineLock:
    """Cross-session lock so only one job uses ComfyUI at a time; later runs wait their turn."""

    def __init__(self, path: Path, owner: str, max_wait=5400, on_wait=None):
        self.path, self.owner, self.max_wait, self.on_wait = path, owner, max_wait, on_wait

    def _holder(self):
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            return d if pid_alive(int(d.get("pid", 0))) else None
        except (OSError, ValueError):
            return None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        start, announced = time.time(), None
        while True:
            h = self._holder()
            if h is None or h.get("pid") == os.getpid():
                try:
                    fd = os.open(self.path.with_suffix(".tmp"), os.O_CREAT | os.O_WRONLY | os.O_TRUNC)
                    os.write(fd, json.dumps({"pid": os.getpid(), "id": self.owner,
                                             "since": time.strftime("%H:%M")}).encode())
                    os.close(fd)
                    os.replace(self.path.with_suffix(".tmp"), self.path)
                except OSError:
                    pass
                h2 = self._holder()
                if h2 and h2.get("pid") == os.getpid():
                    return self
            elif announced != h.get("id"):
                announced = h.get("id")
                if self.on_wait:
                    self.on_wait(h)
            if time.time() - start > self.max_wait:
                raise PipelineError(f"Another prop ({h.get('id') if h else '?'}) kept the pipeline busy for "
                                    f"{self.max_wait // 60} minutes.",
                                    "Check `python status.py`; if nothing is really running, delete "
                                    f"{self.path} and retry.")
            time.sleep(10)

    def __exit__(self, *exc):
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            if d.get("pid") == os.getpid():
                self.path.unlink()
        except (OSError, ValueError):
            pass
        return False
