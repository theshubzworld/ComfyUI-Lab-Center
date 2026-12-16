import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from collections import deque
from typing import Any, Dict, List, Optional


LABCENTER_DIR = os.path.dirname(os.path.abspath(__file__))


def get_user_data_dir(base_dir: Optional[str] = None, create: bool = False) -> str:
    d = os.path.join(base_dir or LABCENTER_DIR, "user_data")
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def resolve_user_data_file(filename: str, base_dir: Optional[str] = None) -> str:
    """Return path inside LabCenter/user_data/, auto-migrating any legacy root file cleanly."""
    root = base_dir or LABCENTER_DIR
    dst = os.path.join(get_user_data_dir(root, create=False), filename)
    legacy = os.path.join(root, filename)
    if os.path.isfile(legacy) and not os.path.exists(dst):
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(legacy, dst)
        except Exception:
            return legacy
    return dst


def atomic_write_text(path: str, content: str, encoding: str = "utf-8"):
    """Atomically write text file via temp file + os.replace to prevent corruption."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    tmp_path = f"{path}.tmp.{os.getpid()}.{threading.get_ident()}"
    try:
        with open(tmp_path, "w", encoding=encoding) as f:
            f.write(content)
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


def atomic_write_json(path: str, data: Any):
    atomic_write_text(path, json.dumps(data, indent=2))


def find_comfy_dir(lab_root: str) -> str:
    """Locate the ComfyUI directory inside any portable layout (with or without App/)."""
    for rel in (("App", "ComfyUI"), ("ComfyUI",), ("ComfyUI_windows_portable", "ComfyUI")):
        candidate = os.path.join(lab_root, *rel)
        if os.path.isfile(os.path.join(candidate, "main.py")):
            return candidate
    if os.path.isfile(os.path.join(lab_root, "main.py")):
        return os.path.abspath(lab_root)
    for rel in (("App", "ComfyUI"), ("ComfyUI",), ("ComfyUI_windows_portable", "ComfyUI")):
        candidate = os.path.join(lab_root, *rel)
        if os.path.isdir(candidate):
            return candidate
    return os.path.join(lab_root, "App", "ComfyUI")


def find_app_dir(lab_root: str) -> str:
    """Locate the runtime parent directory containing python_embeded and ComfyUI."""
    comfy = os.path.abspath(find_comfy_dir(lab_root))
    root_abs = os.path.abspath(lab_root)
    if os.path.normcase(comfy) == os.path.normcase(root_abs):
        return root_abs
    return os.path.dirname(comfy)


def find_python_exe(lab_root: str) -> tuple:
    """
    Universally locate Python for ComfyUI across portable (with/without App/) and venv installs.
    Returns (python_exe_path, is_embedded).
    """
    app_dir = find_app_dir(lab_root)
    comfy_dir = find_comfy_dir(lab_root)
    embedded_candidates = [
        os.path.join(app_dir, "python_embeded", "python.exe"),
        os.path.join(lab_root, "App", "python_embeded", "python.exe"),
        os.path.join(lab_root, "python_embeded", "python.exe"),
        os.path.join(lab_root, "ComfyUI_windows_portable", "python_embeded", "python.exe"),
    ]
    for p in embedded_candidates:
        if os.path.isfile(p):
            return os.path.abspath(p), True

    venv_candidates = [
        os.path.join(comfy_dir, ".venv", "Scripts", "python.exe"),
        os.path.join(comfy_dir, "venv", "Scripts", "python.exe"),
        os.path.join(app_dir, ".venv", "Scripts", "python.exe"),
        os.path.join(app_dir, "venv", "Scripts", "python.exe"),
        os.path.join(lab_root, ".venv", "Scripts", "python.exe"),
        os.path.join(lab_root, "venv", "Scripts", "python.exe"),
    ]
    for p in venv_candidates:
        if os.path.isfile(p):
            return os.path.abspath(p), False

    sys_py = shutil.which("python") or shutil.which("python3")
    return (sys_py, False) if sys_py else (None, False)


def find_git_exe(lab_root: str) -> Optional[str]:
    """Universally locate git.exe across portable git-portable/ installs and system PATH."""
    app_dir = find_app_dir(lab_root)
    candidates = [
        os.path.join(app_dir, "git-portable", "bin", "git.exe"),
        os.path.join(lab_root, "App", "git-portable", "bin", "git.exe"),
        os.path.join(lab_root, "git-portable", "bin", "git.exe"),
        os.path.join(lab_root, "ComfyUI_windows_portable", "git-portable", "bin", "git.exe"),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return os.path.abspath(p)
    return shutil.which("git")


def find_root_subdir(lab_root: str, keyword: str) -> Optional[str]:
    """Dynamically find a top-level folder matching keyword (e.g. 'workflow', 'prompt', 'model')."""
    if not os.path.isdir(lab_root):
        return None
    kw = keyword.lower()
    skip_prefixes = ("app", "labcenter", "update", ".")
    matches = []
    for entry in os.scandir(lab_root):
        if not entry.is_dir():
            continue
        low = entry.name.lower()
        if any(low == p or low.startswith(p + " ") or low.startswith(p + "_") for p in skip_prefixes):
            continue
        if kw in low:
            matches.append(entry.path)
    matches.sort(key=lambda p: (len(os.path.basename(p)), os.path.basename(p).lower()))
    return matches[0] if matches else None


def find_models_manifest_dirs(lab_root: str) -> Dict[str, Optional[str]]:
    """Dynamically locate the models manifest root, all-models manifest, and per-workflow manifests folder."""
    models_root = find_root_subdir(lab_root, "model")
    all_models_txt = None
    by_workflow_dir = None

    if models_root and os.path.isdir(models_root):
        for entry in os.scandir(models_root):
            if not entry.is_dir():
                continue
            low = entry.name.lower()
            if "workflow" in low and by_workflow_dir is None:
                by_workflow_dir = entry.path
            elif "all" in low and all_models_txt is None:
                cand = os.path.join(entry.path, "models.txt")
                if os.path.isfile(cand):
                    all_models_txt = cand
        if all_models_txt is None:
            direct = os.path.join(models_root, "models.txt")
            if os.path.isfile(direct):
                all_models_txt = direct

    return {
        "models_root": models_root,
        "all_models_txt": all_models_txt,
        "by_workflow_dir": by_workflow_dir,
    }


def find_prompts_dest(lab_root: str) -> str:
    """Dynamically locate the Inspire Pack prompts directory inside custom_nodes."""
    custom_nodes = os.path.join(find_comfy_dir(lab_root), "custom_nodes")
    if os.path.isdir(custom_nodes):
        for entry in os.scandir(custom_nodes):
            if entry.is_dir() and "inspire" in entry.name.lower():
                return os.path.join(entry.path, "prompts")
    return os.path.join(custom_nodes, "ComfyUI-Inspire-Pack", "prompts")


def ensure_smart_downloader_installed(lab_root: str) -> Dict[str, Any]:
    """Auto-sync bundled z_ComfyUI_Lab_SmartDownloader into <ComfyUI>/custom_nodes if ComfyUI exists."""
    comfy_dir = find_comfy_dir(lab_root)
    if not os.path.isfile(os.path.join(comfy_dir, "main.py")):
        return {"installed": False, "reason": "comfyui_not_present"}
    kit_root = os.path.dirname(LABCENTER_DIR)
    src_node = os.path.join(kit_root, "CustomNodes", "z_ComfyUI_Lab_SmartDownloader")
    if not os.path.isdir(src_node):
        return {"installed": False, "reason": "source_not_present"}
    dst_node = os.path.join(comfy_dir, "custom_nodes", "z_ComfyUI_Lab_SmartDownloader")
    os.makedirs(dst_node, exist_ok=True)
    updated = 0
    for root, dirs, files in os.walk(src_node):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        rel = os.path.relpath(root, src_node)
        out_dir = dst_node if rel == "." else os.path.join(dst_node, rel)
        os.makedirs(out_dir, exist_ok=True)
        for fn in files:
            src_f = os.path.join(root, fn)
            dst_f = os.path.join(out_dir, fn)
            try:
                if (not os.path.isfile(dst_f)) or os.path.getsize(src_f) != os.path.getsize(dst_f) or os.path.getmtime(src_f) > os.path.getmtime(dst_f):
                    shutil.copy2(src_f, dst_f)
                    updated += 1
            except Exception:
                shutil.copy2(src_f, dst_f)
                updated += 1
    return {"installed": True, "path": dst_node, "updated_files": updated}


def find_lab_root(start_dir: str) -> str:
    """Walk upward from start_dir or cwd to locate any ComfyUI Lab root folder."""
    candidates = [os.path.abspath(start_dir), os.path.abspath(os.getcwd())]
    for base in candidates:
        curr = base
        for _ in range(6):
            has_comfy = (
                os.path.isdir(os.path.join(curr, "App", "ComfyUI"))
                or os.path.isdir(os.path.join(curr, "ComfyUI"))
            )
            has_wf = find_root_subdir(curr, "workflow") is not None
            has_md = find_root_subdir(curr, "model") is not None
            if has_comfy or (has_wf and has_md):
                return curr
            parent = os.path.dirname(curr)
            if parent == curr:
                break
            curr = parent
    return os.path.abspath(os.path.join(start_dir, ".."))


def detect_lab_version(lab_root: str) -> str:
    """Detect Lab version dynamically from startup scripts or folder name."""
    app_dir = find_app_dir(lab_root)
    for script_name in ("START-sage.bat", "START.bat"):
        p = os.path.join(app_dir, script_name)
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8", errors="ignore") as f:
                    text = f.read()
                m = re.search(r"ComfyUI\s+Lab\s+(v?\d+(?:\.\d+)*)", text, re.IGNORECASE)
                if m:
                    ver = m.group(1)
                    return ver if ver.lower().startswith("v") else f"v{ver}"
            except Exception:
                pass
    folder_name = os.path.basename(os.path.abspath(lab_root))
    m = re.search(r"(v\d+(?:\.\d+)*)", folder_name, re.IGNORECASE)
    return m.group(1).lower() if m else "Universal"


def _get_ram_gb() -> float:
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        return round(stat.ullTotalPhys / (1024 ** 3), 1)
    except Exception:
        return 0.0


def _get_gpu_info() -> Dict[str, Any]:
    try:
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3,
            creationflags=flags,
        ).strip()
        if out:
            line = out.splitlines()[0]
            parts = [p.strip() for p in line.split(",")]
            name = parts[0]
            vram_mb = int(float(parts[1])) if len(parts) > 1 else 0
            return {"name": name, "vram_gb": round(vram_mb / 1024, 1)}
    except Exception:
        pass
    return {"name": "GPU not detected", "vram_gb": 0}


EXTRA_YAML_START = "# >>> COMFYUI_LAB_CENTER_START (auto-managed) >>>"
EXTRA_YAML_END = "# <<< COMFYUI_LAB_CENTER_END <<<"

STANDARD_MODEL_SUBFOLDERS = [
    "checkpoints",
    "clip",
    "clip_vision",
    "configs",
    "controlnet",
    "diffusers",
    "diffusion_models",
    "embeddings",
    "gligen",
    "hypernetworks",
    "inpaint",
    "insightface",
    "ipadapter",
    "latent_upscale_models",
    "loras",
    "mmaudio",
    "photomaker",
    "pulid",
    "sams",
    "style_models",
    "text_encoders",
    "ultralytics",
    "unet",
    "upscale_models",
    "vae",
    "vae_approx",
    "wan",
]


NON_MODEL_DIR_NAMES = {
    "custom_nodes",
    "comfy_extras",
    "comfy",
    "comfy_api",
    "comfy_api_nodes",
    "comfy_config",
    "comfy_execution",
    "api_server",
    "app",
    "input",
    "output",
    "temp",
    "user",
    "web",
    "tests",
    "utils",
    "notebooks",
    "script_examples",
    "styles",
    "uv-cache",
    "venv",
    ".venv",
    "python_embeded",
    "__pycache__",
    "models",
    "previews",
    "datasets",
}


def _resolve_models_dir(raw_path: str) -> str:
    """Resolve a ComfyUI root or Lab root to its actual models directory."""
    p = os.path.abspath(raw_path)
    if os.path.basename(p).lower() == "models":
        return p
    for candidate in (
        os.path.join(p, "models"),
        os.path.join(p, "App", "ComfyUI", "models"),
        os.path.join(p, "ComfyUI", "models"),
    ):
        if os.path.isdir(candidate):
            return os.path.abspath(candidate)
    return p


def _yaml_path_value(value: str) -> str:
    """Format a YAML path cleanly (unquoted forward-slash like ComfyUI docs unless quoting is needed)."""
    clean = value.replace("\\", "/")
    if any(ch in clean for ch in (": ", "#", "'", '"', "[", "]", "{", "}", ",")) or clean.startswith((" ", "-", "?", "*", "&", "!", "|", ">", "%", "@", "`")):
        return "'" + clean.replace("'", "''") + "'"
    return clean


def _build_extra_paths_block(external_locations: List[Dict[str, Any]]) -> str:
    if not external_locations:
        return ""
    lines = [EXTRA_YAML_START]
    for idx, loc in enumerate(external_locations, start=1):
        models_dir = _resolve_models_dir(loc["path"])
        if not os.path.isdir(models_dir):
            continue

        # Match official ComfyUI extra_model_paths.yaml style:
        # If folder is <root>/models, use base_path: <root>/ and prefix: models/
        # Otherwise (standalone models drive/folder), use base_path: <folder>/ and no prefix.
        if os.path.basename(models_dir).lower() == "models":
            base_dir = os.path.dirname(models_dir).replace("\\", "/").rstrip("/") + "/"
            prefix = "models/"
        else:
            base_dir = models_dir.replace("\\", "/").rstrip("/") + "/"
            prefix = ""

        raw_name = loc.get("name") or f"external_{idx}"
        section = re.sub(r"[^a-zA-Z0-9_]+", "_", raw_name).strip("_").lower() or f"external_{idx}"
        section = f"lab_ext_{idx}_{section}"

        subfolders = set(STANDARD_MODEL_SUBFOLDERS)
        try:
            for entry in os.scandir(models_dir):
                if entry.is_dir() and not entry.name.startswith("."):
                    if entry.name.lower() in NON_MODEL_DIR_NAMES:
                        continue
                    subfolders.add(entry.name)
        except Exception:
            pass

        lines.append(f"{section}:")
        lines.append(f"    base_path: {_yaml_path_value(base_dir)}")
        lines.append("")
        for sf in sorted(subfolders, key=lambda s: s.lower()):
            if sf.lower() in NON_MODEL_DIR_NAMES:
                continue
            lines.append(f"    {sf}: {prefix}{sf}/")

        # Custom-node alias keys (GGUF, Impact Pack, MMDets)
        lines.append(f"    unet_gguf: {prefix}unet/")
        lines.append(f"    clip_gguf: {prefix}clip/")
        if os.path.isdir(os.path.join(models_dir, "ultralytics", "bbox")):
            lines.append(f"    ultralytics_bbox: {prefix}ultralytics/bbox/")
        if os.path.isdir(os.path.join(models_dir, "ultralytics", "segm")):
            lines.append(f"    ultralytics_segm: {prefix}ultralytics/segm/")
        if os.path.isdir(os.path.join(models_dir, "mmdets", "bbox")):
            lines.append(f"    mmdets_bbox: {prefix}mmdets/bbox/")
        if os.path.isdir(os.path.join(models_dir, "mmdets", "segm")):
            lines.append(f"    mmdets_segm: {prefix}mmdets/segm/")

    lines.append(EXTRA_YAML_END)
    return "\n".join(lines) + "\n"


def sync_extra_model_paths(lab_root: str, locations: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Automatically sync external Target Locations into ComfyUI's native extra_model_paths.yaml."""
    comfy_dir = find_comfy_dir(lab_root)
    yaml_path = os.path.join(comfy_dir, "extra_model_paths.yaml")
    default_models = os.path.normcase(os.path.abspath(os.path.join(comfy_dir, "models")))

    external = []
    seen = set()
    for loc in locations:
        p = loc.get("path", "")
        if not p or not os.path.isdir(p):
            continue
        resolved = _resolve_models_dir(p)
        norm = os.path.normcase(os.path.abspath(resolved))
        if norm == default_models or norm in seen:
            continue
        if not loc.get("scan_enabled", True) and not loc.get("is_primary", False):
            continue
        seen.add(norm)
        external.append({**loc, "path": resolved})

    existing_content = ""
    if os.path.isfile(yaml_path):
        try:
            with open(yaml_path, "r", encoding="utf-8", errors="replace") as f:
                existing_content = f.read()
        except Exception:
            existing_content = ""

    # Strip previous auto-managed block while preserving any user custom YAML
    pattern = re.compile(
        re.escape(EXTRA_YAML_START) + r".*?" + re.escape(EXTRA_YAML_END) + r"\n?",
        re.DOTALL,
    )
    user_content = pattern.sub("", existing_content).strip()
    managed_block = _build_extra_paths_block(external)

    final_parts = [p for p in (user_content, managed_block.strip()) if p]
    changed = False
    if final_parts:
        new_content = "\n\n".join(final_parts) + "\n"
        if new_content != existing_content:
            atomic_write_text(yaml_path, new_content)
            changed = True
    elif os.path.isfile(yaml_path) and not user_content:
        try:
            os.remove(yaml_path)
            changed = True
        except Exception:
            pass

    if changed:
        comfy_manager.mark_yaml_dirty()

    return {
        "success": True,
        "yaml_path": yaml_path,
        "exists": os.path.isfile(yaml_path),
        "changed": changed,
        "linked_count": len(external),
        "linked_paths": [{"name": e.get("name", "External"), "path": e["path"]} for e in external],
    }


def get_extra_paths_status(lab_root: str, locations: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    comfy_dir = find_comfy_dir(lab_root)
    yaml_path = os.path.join(comfy_dir, "extra_model_paths.yaml")
    default_models = os.path.normcase(os.path.abspath(os.path.join(comfy_dir, "models")))

    linked = []
    if locations:
        seen = set()
        for loc in locations:
            p = loc.get("path", "")
            if not p or not os.path.isdir(p):
                continue
            resolved = _resolve_models_dir(p)
            norm = os.path.normcase(os.path.abspath(resolved))
            if norm == default_models or norm in seen:
                continue
            if not loc.get("scan_enabled", True) and not loc.get("is_primary", False):
                continue
            seen.add(norm)
            linked.append({"name": loc.get("name", "External"), "path": resolved})

    return {
        "yaml_path": yaml_path,
        "exists": os.path.isfile(yaml_path),
        "linked_count": len(linked),
        "linked_paths": linked,
    }


ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")


class ComfyProcessManager:
    def __init__(self):
        self.proc: Optional[subprocess.Popen] = None
        self.mode: str = ""
        self.last_sage: bool = True
        self.yaml_dirty: bool = False
        self.logs: deque = deque(maxlen=2500)
        self.lock = threading.Lock()
        self._live_probe_ts: float = 0.0
        self._live_probe_ok: bool = False

    def _find_comfy_pids(self, lab_root: Optional[str] = None) -> List[int]:
        """Find running python.exe PIDs for this Lab's ComfyUI main.py."""
        try:
            flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
            needle = os.path.join(find_comfy_dir(lab_root), "main.py").lower() if lab_root else "comfyui\\main.py"
            ps_cmd = (
                "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
                "ForEach-Object { if ($_.CommandLine) { \"$($_.ProcessId)|$($_.CommandLine)\" } }"
            )
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=4,
                creationflags=flags,
            )
            pids: List[int] = []
            for line in out.splitlines():
                if "|" not in line:
                    continue
                pid_s, cmd = line.split("|", 1)
                if pid_s.strip().isdigit() and needle in cmd.lower():
                    pids.append(int(pid_s.strip()))
            return pids
        except Exception:
            return []

    def _probe_port_8188(self, force: bool = False) -> bool:
        now = time.time()
        if not force and (now - self._live_probe_ts) < 2.0:
            return self._live_probe_ok
        ok = False
        try:
            req = urllib.request.Request("http://127.0.0.1:8188/system_stats", method="GET")
            with urllib.request.urlopen(req, timeout=0.35) as resp:
                ok = resp.status == 200
        except Exception:
            ok = False
        self._live_probe_ts = now
        self._live_probe_ok = ok
        return ok

    def mark_yaml_dirty(self):
        managed_running = self.proc is not None and self.proc.poll() is None
        live = managed_running or self._probe_port_8188(force=True)
        if live:
            self.yaml_dirty = True

    def _reader(self, proc: subprocess.Popen):
        try:
            if proc.stdout:
                for line in iter(proc.stdout.readline, ""):
                    if not line:
                        break
                    clean = ANSI_ESCAPE_RE.sub("", line).rstrip("\r\n")
                    with self.lock:
                        self.logs.append(clean)
        except Exception:
            pass

    def status(self) -> Dict[str, Any]:
        port_up = self._probe_port_8188()
        with self.lock:
            managed_running = self.proc is not None and self.proc.poll() is None
            if not managed_running and self.proc is not None:
                self.proc = None
            running = managed_running or port_up
            if not running:
                self.yaml_dirty = False
            mode = self.mode if managed_running else ("External (:8188)" if port_up else "")
            return {
                "running": running,
                "managed": managed_running,
                "external": port_up and not managed_running,
                "port_reachable": port_up,
                "yaml_dirty": bool(self.yaml_dirty and running),
                "pid": self.proc.pid if managed_running and self.proc else None,
                "mode": mode,
                "logs": list(self.logs)[-1000:],
            }

    def start(self, lab_root: str, sage: bool = False) -> Dict[str, Any]:
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                return {"success": True, "already_running": True, "pid": self.proc.pid, "mode": self.mode}

        ext_pids = self._find_comfy_pids(lab_root)
        if ext_pids:
            msg = f"ComfyUI is already running (PID {ext_pids[0]}). Click Restart to relaunch cleanly, or Stop first."
            with self.lock:
                self.logs.append(f"[LabCenter] {msg}")
            return {"success": False, "already_running": True, "pid": ext_pids[0], "error": msg}

        with self.lock:
            app_dir = find_app_dir(lab_root)
            comfy_dir = find_comfy_dir(lab_root)
            py_exe, is_embedded = find_python_exe(lab_root)
            main_py = os.path.join(comfy_dir, "main.py")
            if not py_exe or not os.path.isfile(main_py):
                return {"success": False, "error": f"ComfyUI runtime not found under {lab_root} (main.py or python missing)"}

            styles_dst = os.path.join(comfy_dir, "styles.csv")
            styles_src = os.path.join(app_dir, "PARTY", "styles.csv")
            if not os.path.exists(styles_dst) and os.path.isfile(styles_src):
                try:
                    shutil.copy2(styles_src, styles_dst)
                except Exception:
                    pass

            env = os.environ.copy()
            for git_bin in (os.path.join(app_dir, "git-portable", "bin"), os.path.join(lab_root, "git-portable", "bin")):
                if os.path.isdir(git_bin):
                    env["PATH"] = f"{git_bin};{env.get('PATH', '')}"
                    break

            cmd = [py_exe, "-W", "ignore::FutureWarning", "-s", main_py]
            if is_embedded:
                cmd.append("--windows-standalone-build")
            if sage:
                cmd.append("--use-sage-attention")

            self.logs.clear()
            self.last_sage = bool(sage)
            self.yaml_dirty = False
            self.mode = "SageAttention" if sage else "Standard"
            self.logs.append(f"[LabCenter] Launching ComfyUI ({self.mode})...")

            flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
            self.proc = subprocess.Popen(
                cmd,
                cwd=app_dir,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=flags,
            )
            self._live_probe_ts = 0.0
            threading.Thread(target=self._reader, args=(self.proc,), daemon=True).start()
            return {"success": True, "pid": self.proc.pid, "mode": self.mode}

    def stop(self, lab_root: Optional[str] = None) -> Dict[str, Any]:
        stopped_pids: List[int] = []
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0

        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                pid = self.proc.pid
                try:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, creationflags=flags)
                except Exception:
                    self.proc.terminate()
                stopped_pids.append(pid)
                self.proc = None

        for pid in self._find_comfy_pids(lab_root):
            if pid not in stopped_pids:
                try:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, creationflags=flags)
                    stopped_pids.append(pid)
                except Exception:
                    pass

        # Wait briefly so SQLite comfyui.db lock is fully released before any immediate restart
        if stopped_pids:
            deadline = time.time() + 4.0
            while time.time() < deadline:
                if not self._find_comfy_pids(lab_root):
                    break
                time.sleep(0.25)
            with self.lock:
                self.logs.append(f"[LabCenter] Stopped ComfyUI (PID {', '.join(map(str, stopped_pids))}).")
                self.yaml_dirty = False
                self._live_probe_ts = 0.0
            return {"success": True, "stopped_pids": stopped_pids}

        return {"success": True, "message": "ComfyUI is not running"}

    def restart(self, lab_root: str, sage: Optional[bool] = None) -> Dict[str, Any]:
        use_sage = self.last_sage if sage is None else bool(sage)
        self.stop(lab_root)
        time.sleep(0.6)
        return self.start(lab_root, sage=use_sage)


def verify_live_comfyui_models(port: int = 8188) -> Dict[str, Any]:
    """Query live ComfyUI HTTP API to verify which synced models ComfyUI actually sees."""
    categories = [
        "checkpoints",
        "loras",
        "diffusion_models",
        "text_encoders",
        "vae",
        "controlnet",
        "upscale_models",
        "ultralytics",
    ]
    counts: Dict[str, int] = {}
    total = 0
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/system_stats", method="GET")
        with urllib.request.urlopen(req, timeout=0.6) as resp:
            if resp.status != 200:
                return {"reachable": False, "counts": {}, "total": 0}
    except Exception:
        return {"reachable": False, "counts": {}, "total": 0}

    for cat in categories:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/models/{cat}", method="GET")
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(data, list):
                    counts[cat] = len(data)
                    total += len(data)
        except Exception:
            counts[cat] = 0
    return {"reachable": True, "counts": counts, "total": total}


comfy_manager = ComfyProcessManager()


def get_system_info(lab_root: str, locations: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    drive = os.path.splitdrive(os.path.abspath(lab_root))[0] or "C:"
    try:
        total, used, free = shutil.disk_usage(drive + "\\")
        disk = {
            "drive": drive,
            "total_gb": round(total / (1024 ** 3), 1),
            "free_gb": round(free / (1024 ** 3), 1),
        }
    except Exception:
        disk = {"drive": drive, "total_gb": 0, "free_gb": 0}

    wf_dir = find_root_subdir(lab_root, "workflow")
    prompts_dir = find_root_subdir(lab_root, "prompt")
    models_info = find_models_manifest_dirs(lab_root)
    app_dir = find_app_dir(lab_root)
    comfy_dir = find_comfy_dir(lab_root)

    return {
        "lab_root": lab_root,
        "version": detect_lab_version(lab_root),
        "gpu": _get_gpu_info(),
        "ram_gb": _get_ram_gb(),
        "disk": disk,
        "extra_paths": get_extra_paths_status(lab_root, locations),
        "comfyui": comfy_manager.status(),
        "detected_folders": {
            "workflows": os.path.basename(wf_dir) if wf_dir else None,
            "prompts": os.path.basename(prompts_dir) if prompts_dir else None,
            "models_manifests": os.path.basename(models_info["models_root"]) if models_info["models_root"] else None,
        },
        "paths": {
            "has_start": os.path.isfile(os.path.join(app_dir, "START.bat")),
            "has_sage": os.path.isfile(os.path.join(app_dir, "START-sage.bat")),
            "has_workflows": bool(wf_dir),
            "has_prompts": bool(prompts_dir),
            "has_log": os.path.isfile(os.path.join(comfy_dir, "user", "comfyui.log")),
        },
    }


def open_folder(lab_root: str, key: str) -> Dict[str, Any]:
    comfy_dir = find_comfy_dir(lab_root)
    wf_src = find_root_subdir(lab_root, "workflow") or os.path.join(lab_root, "1-WORKFLOWS")
    prompts_src = find_root_subdir(lab_root, "prompt") or find_prompts_dest(lab_root)

    mapping = {
        "root": lab_root,
        "input": os.path.join(comfy_dir, "input"),
        "output": os.path.join(comfy_dir, "output"),
        "workflows_comfy": os.path.join(comfy_dir, "user", "default", "workflows"),
        "workflows_src": wf_src,
        "prompts": prompts_src,
        "models": os.path.join(comfy_dir, "models"),
    }
    target = mapping.get(key)
    if not target:
        return {"success": False, "error": f"Unknown folder key: {key}"}
    os.makedirs(target, exist_ok=True)
    os.startfile(target)
    return {"success": True, "path": target}


def create_desktop_shortcuts(lab_root: str) -> Dict[str, Any]:
    app_dir = find_app_dir(lab_root)
    static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

    default_ico = os.path.join(static_dir, "icon.ico")
    if not os.path.isfile(default_ico):
        default_ico = os.path.join(app_dir, "icon.ico")
    if not os.path.isfile(default_ico):
        parent_icon = os.path.join(lab_root, "icon.ico")
        default_ico = parent_icon if os.path.isfile(parent_icon) else ""

    sage_ico = os.path.join(static_dir, "icon-sage.ico")
    if not os.path.isfile(sage_ico):
        sage_ico = default_ico

    ps_script = r"""
$appDir = $env:LAB_APP_DIR
$rootDir = $env:LAB_ROOT_DIR
$desktop = [Environment]::GetFolderPath('Desktop')
$wsh = New-Object -ComObject WScript.Shell
$items = @(
  @{ Name = 'ComfyUI LAB Control Center'; Target = (Join-Path $rootDir 'COMFYUI-LAB.bat'); WorkDir = $rootDir; Icon = $env:LAB_ICON_STD },
  @{ Name = 'ComfyUI LAB'; Target = (Join-Path $appDir 'START.bat'); WorkDir = $appDir; Icon = $env:LAB_ICON_STD },
  @{ Name = 'ComfyUI LAB (SageAttention)'; Target = (Join-Path $appDir 'START-sage.bat'); WorkDir = $appDir; Icon = $env:LAB_ICON_SAGE }
)
$created = @()
foreach ($item in $items) {
  if (-not (Test-Path -LiteralPath $item.Target)) { continue }
  $lnkPath = Join-Path $desktop ($item.Name + '.lnk')
  $sc = $wsh.CreateShortcut($lnkPath)
  $sc.TargetPath = $item.Target
  $sc.WorkingDirectory = $item.WorkDir
  if ($item.Icon -and (Test-Path -LiteralPath $item.Icon)) {
    $sc.IconLocation = $item.Icon + ',0'
  }
  $sc.Save()
  $created += $lnkPath
}
$created -join "`n"
"""
    env = os.environ.copy()
    env["LAB_APP_DIR"] = app_dir
    env["LAB_ROOT_DIR"] = lab_root
    env["LAB_ICON_STD"] = default_ico
    env["LAB_ICON_SAGE"] = sage_ico
    flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        env=env,
        capture_output=True,
        text=True,
        creationflags=flags,
    )
    if res.returncode != 0:
        return {"success": False, "error": res.stderr.strip() or "PowerShell shortcut creation failed"}
    created = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    return {"success": len(created) > 0, "created": created}


def sync_workflows(lab_root: str) -> Dict[str, Any]:
    src = find_root_subdir(lab_root, "workflow")
    if not src or not os.path.isdir(src):
        return {"success": False, "error": f"No workflows folder detected inside {lab_root}"}

    app_dir = find_app_dir(lab_root)
    comfy_dir = find_comfy_dir(lab_root)
    dst = os.path.join(comfy_dir, "user", "default", "workflows")

    n = 1
    while os.path.exists(os.path.join(app_dir, f"backup_{n}")):
        n += 1
    backup_dir = os.path.join(app_dir, f"backup_{n}")
    os.makedirs(backup_dir, exist_ok=True)
    if os.path.isdir(dst):
        shutil.copytree(dst, os.path.join(backup_dir, "DESTINATION_WORKFLOWS"), dirs_exist_ok=True)
        shutil.rmtree(dst, ignore_errors=True)

    def _ignore_helpers(_dir: str, names: List[str]) -> List[str]:
        return [name for name in names if name.lower().endswith(".bat")]

    shutil.copytree(src, dst, ignore=_ignore_helpers, dirs_exist_ok=True)
    return {"success": True, "source": os.path.basename(src), "destination": dst, "backup": backup_dir}


def sync_prompts(lab_root: str) -> Dict[str, Any]:
    src = find_root_subdir(lab_root, "prompt")
    if not src or not os.path.isdir(src):
        return {"success": False, "error": f"No prompts folder detected inside {lab_root}"}

    dst = find_prompts_dest(lab_root)
    if os.path.isdir(dst):
        shutil.rmtree(dst, ignore_errors=True)

    def _ignore_helpers(_dir: str, names: List[str]) -> List[str]:
        ignored = []
        for name in names:
            low = name.lower()
            if low.endswith(".bat") or low.endswith(".png") or "style picker" in low:
                ignored.append(name)
        return ignored

    shutil.copytree(src, dst, ignore=_ignore_helpers, dirs_exist_ok=True)
    return {"success": True, "source": os.path.basename(src), "destination": dst}


def get_error_logs(lab_root: str, tail: int = 2000) -> Dict[str, Any]:
    log_path = os.path.join(find_comfy_dir(lab_root), "user", "comfyui.log")
    if not os.path.isfile(log_path):
        return {"success": False, "exists": False, "path": log_path, "content": ""}
    with open(log_path, "r", encoding="utf-8", errors="replace") as f:
        lines = deque(f, maxlen=max(100, min(tail, 5000)))
    return {
        "success": True,
        "exists": True,
        "path": log_path,
        "line_count": len(lines),
        "content": "".join(lines),
    }


def pick_folder_dialog() -> Optional[str]:
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
        "$d.Description = 'Select external models folder'; "
        "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $d.SelectedPath }"
    )
    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-STA", "-Command", ps],
        capture_output=True,
        text=True,
    )
    path = res.stdout.strip()
    return path if path else None


def open_extra_paths_file(lab_root: str) -> Dict[str, Any]:
    yaml_path = os.path.join(find_comfy_dir(lab_root), "extra_model_paths.yaml")
    if not os.path.isfile(yaml_path):
        return {"success": False, "error": "No extra_model_paths.yaml yet (add an external folder in Target Locations first)."}
    os.startfile(yaml_path)
    return {"success": True, "path": yaml_path}


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
VIDEO_EXTS = {".mp4", ".webm", ".mov"}


def _gallery_base_dir(lab_root: str, source: str) -> str:
    comfy_dir = find_comfy_dir(lab_root)
    sub = "input" if source == "input" else "output"
    return os.path.abspath(os.path.join(comfy_dir, sub))


def resolve_gallery_file(lab_root: str, source: str, rel_path: str) -> Optional[str]:
    base = _gallery_base_dir(lab_root, source)
    if not rel_path:
        return None
    candidate = os.path.abspath(os.path.join(base, rel_path.replace("/", os.sep)))
    try:
        if os.path.commonpath([base, candidate]) != base:
            return None
    except ValueError:
        return None
    return candidate if os.path.isfile(candidate) else None


def list_gallery_media(lab_root: str, source: str = "output", limit: int = 200) -> Dict[str, Any]:
    src = "input" if source == "input" else "output"
    base = _gallery_base_dir(lab_root, src)
    if not os.path.isdir(base):
        return {"source": src, "folder": base, "total": 0, "items": []}

    items: List[Dict[str, Any]] = []
    for root, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fname in files:
            ext = os.path.splitext(fname)[1].lower()
            if ext in IMAGE_EXTS:
                media_type = "image"
            elif ext in VIDEO_EXTS:
                media_type = "video"
            else:
                continue
            full = os.path.join(root, fname)
            try:
                st = os.stat(full)
            except OSError:
                continue
            rel = os.path.relpath(full, base).replace("\\", "/")
            items.append({
                "name": fname,
                "rel_path": rel,
                "media_type": media_type,
                "size_kb": round(st.st_size / 1024, 1),
                "mtime": st.st_mtime,
            })

    items.sort(key=lambda x: x["mtime"], reverse=True)
    total = len(items)
    return {
        "source": src,
        "folder": base,
        "total": total,
        "items": items[: max(1, min(limit, 500))],
    }


def reveal_gallery_file(lab_root: str, source: str, rel_path: str) -> Dict[str, Any]:
    target = resolve_gallery_file(lab_root, source, rel_path)
    if not target:
        return {"success": False, "error": "File not found"}
    subprocess.Popen(["explorer", f"/select,{target}"])
    return {"success": True, "path": target}


def copy_output_to_input(lab_root: str, rel_path: str) -> Dict[str, Any]:
    src = resolve_gallery_file(lab_root, "output", rel_path)
    if not src:
        return {"success": False, "error": "Output file not found"}
    input_dir = _gallery_base_dir(lab_root, "input")
    os.makedirs(input_dir, exist_ok=True)
    base_name = os.path.basename(src)
    dst = os.path.join(input_dir, base_name)
    if os.path.exists(dst):
        stem, ext = os.path.splitext(base_name)
        idx = 1
        while os.path.exists(os.path.join(input_dir, f"{stem}_{idx}{ext}")):
            idx += 1
        dst = os.path.join(input_dir, f"{stem}_{idx}{ext}")
    shutil.copy2(src, dst)
    return {"success": True, "destination": dst, "filename": os.path.basename(dst)}


def delete_gallery_file(lab_root: str, source: str, rel_path: str) -> Dict[str, Any]:
    target = resolve_gallery_file(lab_root, source, rel_path)
    if not target:
        return {"success": False, "error": "File not found"}
    os.remove(target)
    return {"success": True, "deleted": rel_path}


def get_or_create_thumbnail(lab_root: str, source: str, rel_path: str, max_px: int = 360) -> Optional[str]:
    """Generate and disk-cache a lightweight WebP thumbnail (~20KB instead of 20MB raw PNG)."""
    target = resolve_gallery_file(lab_root, source, rel_path)
    if not target:
        return None
    ext = os.path.splitext(target)[1].lower()
    if ext not in IMAGE_EXTS:
        return None

    try:
        st = os.stat(target)
    except OSError:
        return None

    cache_dir = os.path.join(get_user_data_dir(create=True), ".thumb_cache")
    os.makedirs(cache_dir, exist_ok=True)
    key_raw = f"{target}|{st.st_mtime_ns}|{st.st_size}|{max_px}".encode("utf-8", errors="ignore")
    cache_file = os.path.join(cache_dir, hashlib.md5(key_raw).hexdigest() + ".webp")

    if os.path.isfile(cache_file):
        return cache_file

    try:
        from PIL import Image, ImageOps

        with Image.open(target) as im:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((max_px, max_px), Image.Resampling.BILINEAR)
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGB")
            tmp_file = cache_file + f".{threading.get_ident()}.tmp"
            im.save(tmp_file, format="WEBP", quality=78, method=2)
            os.replace(tmp_file, cache_file)
        return cache_file
    except Exception:
        return target


def list_workspace_workflows(lab_root: str) -> Dict[str, Any]:
    """List real .json workflows inside the Lab's workflows folder (e.g. 1-WORKFLOWS)."""
    wf_dir = find_root_subdir(lab_root, "workflow")
    if not wf_dir or not os.path.isdir(wf_dir):
        comfy_wf = os.path.join(find_comfy_dir(lab_root), "user", "default", "workflows")
        wf_dir = comfy_wf if os.path.isdir(comfy_wf) else ""
    if not wf_dir:
        return {"root": "", "count": 0, "files": []}

    files: List[Dict[str, Any]] = []
    for root, _, names in os.walk(wf_dir):
        for fn in names:
            if not fn.lower().endswith(".json"):
                continue
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, wf_dir).replace("\\", "/")
            category = rel.split("/")[0] if "/" in rel else "General"
            files.append({
                "name": fn,
                "rel_path": rel,
                "category": category,
            })
    files.sort(key=lambda x: x["rel_path"].lower())
    return {"root": wf_dir, "count": len(files), "files": files}


def read_workspace_workflow(lab_root: str, rel_path: str) -> Optional[str]:
    """Safely read a .json workflow file inside the Lab's workflows folder."""
    info = list_workspace_workflows(lab_root)
    base = info.get("root", "")
    if not base or not rel_path:
        return None
    norm_rel = rel_path.replace("\\", "/").lstrip("/")
    if ".." in norm_rel.split("/"):
        return None
    target = os.path.abspath(os.path.join(base, norm_rel))
    if not os.path.normcase(target).startswith(os.path.normcase(os.path.abspath(base)) + os.sep):
        return None
    if not os.path.isfile(target):
        return None
    try:
        with open(target, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except Exception:
        return None


def run_setup_doctor(lab_root: str, locations: List[Dict[str, Any]], has_hf_token: bool = False) -> Dict[str, Any]:
    """Run a fast preflight diagnostic checklist for remote client installs & troubleshooting."""
    checks: List[Dict[str, Any]] = []
    app_dir = find_app_dir(lab_root)
    comfy_dir = find_comfy_dir(lab_root)

    # 1. ComfyUI Runtime
    py_exe, is_embedded = find_python_exe(lab_root)
    main_py = os.path.join(comfy_dir, "main.py")
    if py_exe and os.path.isfile(main_py):
        py_kind = "python_embeded" if is_embedded else "venv/system Python"
        layout_label = "Flat root" if os.path.normcase(os.path.abspath(comfy_dir)) == os.path.normcase(os.path.abspath(lab_root)) else os.path.relpath(comfy_dir, lab_root)
        checks.append({"id": "runtime", "label": "ComfyUI Portable Runtime", "status": "ok", "detail": f"Layout: {layout_label} · {py_kind}"})
    else:
        checks.append({"id": "runtime", "label": "ComfyUI Portable Runtime", "status": "fail", "detail": f"Missing main.py or Python runtime under {lab_root}"})

    # 2. Required Python packages
    missing_pkgs = []
    for mod in ("fastapi", "uvicorn", "yaml", "PIL", "huggingface_hub"):
        try:
            __import__(mod)
        except Exception:
            missing_pkgs.append(mod)
    if not missing_pkgs:
        checks.append({"id": "packages", "label": "LabCenter Python Dependencies", "status": "ok", "detail": "fastapi, uvicorn, pyyaml, Pillow, huggingface_hub ready"})
    else:
        checks.append({"id": "packages", "label": "LabCenter Python Dependencies", "status": "warn", "detail": f"Missing optional/core module(s): {', '.join(missing_pkgs)}"})

    # 3. GPU & VRAM
    gpu = _get_gpu_info()
    if gpu.get("vram_gb", 0) > 0:
        status = "ok" if gpu["vram_gb"] >= 12 else "warn"
        note = "Ready for heavy FLUX / Wan 2.2" if gpu["vram_gb"] >= 16 else "Use GGUF / FP8 quantized weights for large video models"
        checks.append({"id": "gpu", "label": "NVIDIA GPU & VRAM", "status": status, "detail": f"{gpu['name']} ({gpu['vram_gb']} GB VRAM) — {note}"})
    else:
        checks.append({"id": "gpu", "label": "NVIDIA GPU & VRAM", "status": "warn", "detail": "nvidia-smi did not report an NVIDIA GPU"})

    # 4. extra_model_paths.yaml health
    yaml_path = os.path.join(comfy_dir, "extra_model_paths.yaml")
    if os.path.isfile(yaml_path):
        try:
            import yaml  # type: ignore

            with open(yaml_path, "r", encoding="utf-8", errors="replace") as f:
                parsed = yaml.safe_load(f) or {}
            bad_paths = []
            has_custom_nodes = False
            sections = 0
            for sec, cfg in parsed.items():
                if not isinstance(cfg, dict):
                    continue
                sections += 1
                bp = cfg.get("base_path")
                if bp and not os.path.isdir(bp):
                    bad_paths.append(bp)
                if "custom_nodes" in cfg:
                    has_custom_nodes = True
            if bad_paths:
                checks.append({"id": "yaml", "label": "extra_model_paths.yaml", "status": "fail", "detail": f"Missing base_path folder(s): {', '.join(bad_paths)}"})
            elif has_custom_nodes:
                checks.append({"id": "yaml", "label": "extra_model_paths.yaml", "status": "warn", "detail": "Contains custom_nodes entry (may double-load nodes). Click Sync YAML Now to clean."})
            else:
                checks.append({"id": "yaml", "label": "extra_model_paths.yaml", "status": "ok", "detail": f"Valid YAML with {sections} external model library section(s)"})
        except Exception as e:
            checks.append({"id": "yaml", "label": "extra_model_paths.yaml", "status": "fail", "detail": f"YAML parse error: {e}"})
    else:
        checks.append({"id": "yaml", "label": "extra_model_paths.yaml", "status": "ok", "detail": "Local-only mode (no external libraries configured yet)"})

    # 5. Primary Disk Space
    primary = next((l for l in locations if l.get("is_primary")), locations[0] if locations else None)
    if primary and primary.get("path"):
        drive = os.path.splitdrive(os.path.abspath(primary["path"]))[0] or "C:"
        try:
            _, _, free = shutil.disk_usage(drive + "\\")
            free_gb = round(free / (1024 ** 3), 1)
            st = "ok" if free_gb >= 30 else ("warn" if free_gb >= 10 else "fail")
            checks.append({"id": "disk", "label": "Primary Download Storage", "status": st, "detail": f"{free_gb} GB free on {drive} ({primary['path']})"})
        except Exception:
            checks.append({"id": "disk", "label": "Primary Download Storage", "status": "warn", "detail": f"Could not check free space for {primary['path']}"})

    # 6. Live ComfyUI (:8188)
    live = verify_live_comfyui_models()
    if live.get("reachable"):
        c = live.get("counts", {})
        st = "warn" if comfy_manager.yaml_dirty else "ok"
        dirty_msg = " — Restart ComfyUI to apply recent YAML changes!" if comfy_manager.yaml_dirty else ""
        checks.append({
            "id": "live_comfy",
            "label": "Live ComfyUI (:8188)",
            "status": st,
            "detail": f"Online · Sees {c.get('checkpoints', 0)} checkpoints, {c.get('loras', 0)} LoRAs, {c.get('diffusion_models', 0)} diffusion, {c.get('vae', 0)} VAEs{dirty_msg}",
        })
    else:
        checks.append({"id": "live_comfy", "label": "Live ComfyUI (:8188)", "status": "ok", "detail": "Not running right now (start from Launchpad to verify live models)"})

    # 7. Hugging Face Token
    checks.append({
        "id": "hf_token",
        "label": "Hugging Face Access Token",
        "status": "ok" if has_hf_token else "warn",
        "detail": "Token saved (gated FLUX / SD3.5 repos unlocked)" if has_hf_token else "Not set (optional — needed only for gated HF repos)",
    })

    summary = {
        "ok": sum(1 for c in checks if c["status"] == "ok"),
        "warn": sum(1 for c in checks if c["status"] == "warn"),
        "fail": sum(1 for c in checks if c["status"] == "fail"),
    }
    return {"success": True, "summary": summary, "checks": checks}
