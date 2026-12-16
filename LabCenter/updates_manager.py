"""
Online Updates Hub & Sanitized Support Bundle Manager for ComfyUI Lab Control Center.
Zero-cost GitHub manifest architecture:
  - Announcements feed (direct creator-to-client updates)
  - 1-click Workflow Pack installer with auto-backup + zip-slip protection
  - 1-click LabCenter self-updater preserving client runtime state
  - 1-click sanitized Support Bundle .zip (never includes HF tokens or keys)
"""

import io
import json
import os
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import lab_ops

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LABCENTER_VERSION = "4.1"
DEFAULT_MANIFEST_URL = "https://raw.githubusercontent.com/theshubzworld/ComfyUI-Lab-Center/main/manifest.json"
INSTALLED_PACKS_PATH = os.path.join(BASE_DIR, "installed_packs.json")
UPDATES_CACHE_PATH = os.path.join(BASE_DIR, ".updates_cache.json")

PRESERVE_CLIENT_FILES = {
    "locations.json",
    "settings.json",
    "hf_token.txt",
    "catalog.json",
    "installed_packs.json",
}


def _parse_semver(v: str) -> Tuple[int, ...]:
    nums = []
    for part in str(v or "0").lstrip("vV").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        nums.append(int(digits) if digits else 0)
    return tuple(nums) if nums else (0,)


def is_newer_version(remote_v: str, local_v: str) -> bool:
    return _parse_semver(remote_v) > _parse_semver(local_v)


def load_installed_packs() -> Dict[str, Any]:
    if not os.path.isfile(INSTALLED_PACKS_PATH):
        return {}
    try:
        with open(INSTALLED_PACKS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_installed_packs(data: Dict[str, Any]):
    lab_ops.atomic_write_json(INSTALLED_PACKS_PATH, data)


def _fetch_bytes(url: str, access_key: str = "", timeout: int = 12) -> bytes:
    u = (url or "").strip()
    if not u:
        raise ValueError("Empty URL")
    if os.path.isfile(u):
        with open(u, "rb") as f:
            return f.read()
    if u.lower().startswith("file:///"):
        local_p = u[8:].replace("/", os.sep)
        with open(local_p, "rb") as f:
            return f.read()
    headers = {"User-Agent": f"ComfyUI-LabCenter/{LABCENTER_VERSION}"}
    if access_key:
        headers["Authorization"] = f"Bearer {access_key.strip()}"
        headers["X-Lab-Access-Key"] = access_key.strip()
    req = urllib.request.Request(u, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _run_git(git_exe: str, args: List[str], cwd: str, timeout: int = 30) -> Tuple[int, str, str]:
    flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
    proc = subprocess.run(
        [git_exe] + args,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=flags,
    )
    return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()


def _find_git_repo_dir(lab_root: str) -> Optional[str]:
    """Detect if LabCenter itself (or its parent kit) was installed via git clone."""
    for cand in (BASE_DIR, os.path.join(lab_root, "LabCenter"), lab_root):
        if os.path.isdir(os.path.join(cand, ".git")):
            return os.path.abspath(cand)
    return None


def get_git_status(lab_root: str, fetch: bool = False) -> Dict[str, Any]:
    git_exe = lab_ops.find_git_exe(lab_root)
    repo_dir = _find_git_repo_dir(lab_root)
    if not git_exe or not repo_dir:
        return {
            "is_git_repo": False,
            "git_available": bool(git_exe),
            "repo_dir": repo_dir or "",
            "branch": "",
            "commit": "",
            "behind_count": 0,
            "remote_url": "",
        }

    _, branch, _ = _run_git(git_exe, ["rev-parse", "--abbrev-ref", "HEAD"], repo_dir, timeout=8)
    _, commit, _ = _run_git(git_exe, ["rev-parse", "--short", "HEAD"], repo_dir, timeout=8)
    _, remote_url, _ = _run_git(git_exe, ["remote", "get-url", "origin"], repo_dir, timeout=8)
    behind = 0
    if fetch and remote_url:
        _run_git(git_exe, ["fetch", "--quiet", "origin"], repo_dir, timeout=15)
        rc, cnt, _ = _run_git(git_exe, ["rev-list", "--count", f"HEAD..origin/{branch}"], repo_dir, timeout=8)
        if rc == 0 and cnt.isdigit():
            behind = int(cnt)

    return {
        "is_git_repo": True,
        "git_available": True,
        "repo_dir": repo_dir,
        "branch": branch or "main",
        "commit": commit or "",
        "behind_count": behind,
        "remote_url": remote_url or "",
    }


def git_pull_self_update(lab_root: str) -> Dict[str, Any]:
    """Run fast-forward git pull on a git-cloned ComfyUI-Lab-Center install."""
    git_exe = lab_ops.find_git_exe(lab_root)
    repo_dir = _find_git_repo_dir(lab_root)
    if not git_exe:
        return {"success": False, "error": "git.exe not found (neither git-portable nor system git)."}
    if not repo_dir:
        return {"success": False, "error": "This LabCenter install is not a git clone. Use the .zip updater instead."}

    rc, out, err = _run_git(git_exe, ["pull", "--ff-only"], repo_dir, timeout=45)
    if rc != 0:
        return {"success": False, "error": err or out or "git pull --ff-only failed"}

    # Re-sync bundled CustomNodes (e.g. z_ComfyUI_Lab_SmartDownloader) if present in the repo
    src_nodes = os.path.join(repo_dir, "CustomNodes")
    if os.path.isdir(src_nodes):
        dst_nodes = os.path.join(lab_ops.find_comfy_dir(lab_root), "custom_nodes")
        os.makedirs(dst_nodes, exist_ok=True)
        for entry in os.scandir(src_nodes):
            if entry.is_dir():
                shutil.copytree(entry.path, os.path.join(dst_nodes, entry.name), dirs_exist_ok=True)

    return {
        "success": True,
        "output": out or "Already up to date.",
        "git_status": get_git_status(lab_root, fetch=False),
        "message": "Git pull complete! Restart COMFYUI-LAB.bat to apply backend updates.",
    }


def fetch_updates_feed(manifest_url: str = "", access_key: str = "", lab_root: str = "") -> Dict[str, Any]:
    """Fetch remote updates manifest (with graceful offline cache fallback)."""
    url = (manifest_url or "").strip() or DEFAULT_MANIFEST_URL
    installed = load_installed_packs()
    git_info = get_git_status(lab_root, fetch=False) if lab_root else {"is_git_repo": False, "git_available": False}
    raw_manifest = None
    source_mode = "live"
    error_msg = ""

    try:
        payload = _fetch_bytes(url, access_key=access_key, timeout=8)
        raw_manifest = json.loads(payload.decode("utf-8", errors="replace"))
        if isinstance(raw_manifest, dict):
            lab_ops.atomic_write_json(UPDATES_CACHE_PATH, raw_manifest)
    except Exception as exc:
        error_msg = str(exc)
        if os.path.isfile(UPDATES_CACHE_PATH):
            try:
                with open(UPDATES_CACHE_PATH, "r", encoding="utf-8") as f:
                    raw_manifest = json.load(f)
                source_mode = "cached"
            except Exception:
                raw_manifest = None

    if not isinstance(raw_manifest, dict):
        return {
            "success": False,
            "source_mode": "offline",
            "manifest_url": url,
            "current_version": LABCENTER_VERSION,
            "latest_version": LABCENTER_VERSION,
            "update_available": False,
            "git_status": git_info,
            "announcements": [],
            "workflow_packs": [],
            "error": error_msg or "Updates manifest not published yet at this URL.",
        }

    latest_ver = str(raw_manifest.get("latest_labcenter_version", LABCENTER_VERSION))
    update_avail = is_newer_version(latest_ver, LABCENTER_VERSION)

    packs_out = []
    for p in raw_manifest.get("workflow_packs", []):
        if not isinstance(p, dict) or not p.get("id"):
            continue
        pid = str(p["id"])
        inst = installed.get(pid, {})
        inst_ver = inst.get("version", "")
        pack_ver = str(p.get("version", "1.0"))
        if not inst_ver:
            status = "new"
        elif is_newer_version(pack_ver, inst_ver):
            status = "update_available"
        else:
            status = "installed"
        packs_out.append({
            "id": pid,
            "name": p.get("name", pid),
            "version": pack_ver,
            "installed_version": inst_ver,
            "status": status,
            "min_vram_gb": p.get("min_vram_gb", 8),
            "category": p.get("category", "Workflow Pack"),
            "description": p.get("description", ""),
            "changelog": p.get("changelog", ""),
            "download_url": p.get("download_url", ""),
            "git_url": p.get("git_url", ""),
            "git_branch": p.get("git_branch", ""),
            "requires_key": bool(p.get("requires_key", False)),
            "folder_name": p.get("folder_name", pid),
        })

    return {
        "success": True,
        "source_mode": source_mode,
        "manifest_url": url,
        "current_version": LABCENTER_VERSION,
        "latest_version": latest_ver,
        "update_available": update_avail,
        "git_status": git_info,
        "labcenter_update_url": raw_manifest.get("labcenter_update_url", ""),
        "labcenter_changelog": raw_manifest.get("labcenter_changelog", ""),
        "announcements": raw_manifest.get("announcements", []),
        "workflow_packs": packs_out,
        "error": error_msg if source_mode == "cached" else "",
    }


def _safe_extract_zip(zip_bytes: bytes, dest_dir: str) -> List[str]:
    """Extract zip safely while blocking zip-slip path traversal."""
    os.makedirs(dest_dir, exist_ok=True)
    dest_abs = os.path.abspath(dest_dir)
    extracted: List[str] = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            rel = member.filename.replace("\\", "/").lstrip("/")
            if ".." in rel.split("/"):
                raise ValueError(f"Blocked unsafe zip path: {member.filename}")
            target = os.path.abspath(os.path.join(dest_abs, rel))
            if not os.path.normcase(target).startswith(os.path.normcase(dest_abs) + os.sep):
                raise ValueError(f"Blocked path escape: {member.filename}")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(member, "r") as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted.append(target)
    return extracted


def install_workflow_pack(lab_root: str, pack: Dict[str, Any], access_key: str = "") -> Dict[str, Any]:
    """Install/update a workflow pack via git clone/pull (if git_url set) or .zip/.json download."""
    git_url = (pack.get("git_url") or "").strip()
    git_branch = (pack.get("git_branch") or "").strip()
    url = (pack.get("download_url") or "").strip()
    pid = str(pack.get("id") or "pack").strip()
    folder_name = "".join(c for c in str(pack.get("folder_name") or pid) if c.isalnum() or c in ("-", "_", " ")).strip() or pid

    comfy_wf_root = os.path.join(lab_ops.find_comfy_dir(lab_root), "user", "default", "workflows")
    managed_root = os.path.join(comfy_wf_root, "Shubz-Lab")
    os.makedirs(managed_root, exist_ok=True)
    target_dir = os.path.join(managed_root, folder_name)

    # Git-backed workflow pack (git clone --depth 1 / git pull --ff-only)
    if git_url:
        git_exe = lab_ops.find_git_exe(lab_root)
        if not git_exe:
            return {"success": False, "error": "git.exe not found for git-backed workflow pack."}
        if os.path.isdir(os.path.join(target_dir, ".git")):
            rc, out, err = _run_git(git_exe, ["pull", "--ff-only"], target_dir, timeout=60)
            if rc != 0:
                return {"success": False, "error": f"git pull failed: {err or out}"}
        else:
            if os.path.isdir(target_dir):
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                backup_root = os.path.join(comfy_wf_root, "_backups")
                os.makedirs(backup_root, exist_ok=True)
                shutil.move(target_dir, os.path.join(backup_root, f"{folder_name}_{stamp}"))
            clone_args = ["clone", "--depth", "1"]
            if git_branch:
                clone_args += ["-b", git_branch]
            clone_args += [git_url, target_dir]
            rc, out, err = _run_git(git_exe, clone_args, comfy_wf_root, timeout=90)
            if rc != 0:
                return {"success": False, "error": f"git clone failed: {err or out}"}

        json_files = []
        total_files = 0
        for root, dirs, files in os.walk(target_dir):
            dirs[:] = [d for d in dirs if d != ".git"]
            for fn in files:
                total_files += 1
                if fn.lower().endswith(".json"):
                    json_files.append(fn)

        installed = load_installed_packs()
        installed[pid] = {
            "version": str(pack.get("version", "1.0")),
            "name": pack.get("name", pid),
            "installed_at": datetime.now().isoformat(),
            "path": target_dir,
            "mode": "git",
        }
        save_installed_packs(installed)
        return {
            "success": True,
            "mode": "git",
            "pack_id": pid,
            "version": str(pack.get("version", "1.0")),
            "target_dir": target_dir,
            "files_installed": total_files,
            "json_workflows": json_files,
        }

    if not url:
        return {"success": False, "error": "Pack has neither git_url nor download_url"}

    try:
        raw = _fetch_bytes(url, access_key=access_key, timeout=45)
    except Exception as exc:
        return {"success": False, "error": f"Download failed: {exc}"}

    backup_path = ""
    if os.path.isdir(target_dir):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_root = os.path.join(comfy_wf_root, "_backups")
        os.makedirs(backup_root, exist_ok=True)
        backup_path = os.path.join(backup_root, f"{folder_name}_{stamp}")
        shutil.copytree(target_dir, backup_path, dirs_exist_ok=True)

    installed_files: List[str] = []
    if url.lower().endswith(".json") and not raw[:2] == b"PK":
        os.makedirs(target_dir, exist_ok=True)
        fname = os.path.basename(url.split("?")[0]) or f"{folder_name}.json"
        out_file = os.path.join(target_dir, fname)
        with open(out_file, "wb") as f:
            f.write(raw)
        installed_files.append(out_file)
    else:
        installed_files = _safe_extract_zip(raw, target_dir)

    installed = load_installed_packs()
    installed[pid] = {
        "version": str(pack.get("version", "1.0")),
        "name": pack.get("name", pid),
        "installed_at": datetime.now().isoformat(),
        "path": target_dir,
    }
    save_installed_packs(installed)

    json_files = [os.path.basename(p) for p in installed_files if p.lower().endswith(".json")]
    return {
        "success": True,
        "pack_id": pid,
        "version": str(pack.get("version", "1.0")),
        "target_dir": target_dir,
        "backup_path": backup_path,
        "files_installed": len(installed_files),
        "json_workflows": json_files,
    }


def apply_labcenter_update(lab_root: str, download_url: str, access_key: str = "") -> Dict[str, Any]:
    """Self-update LabCenter from a clean release zip while preserving client runtime configs."""
    if not download_url:
        return {"success": False, "error": "No LabCenter update URL provided."}
    try:
        raw = _fetch_bytes(download_url, access_key=access_key, timeout=45)
    except Exception as exc:
        return {"success": False, "error": f"Failed to download update: {exc}"}

    updated_count = 0
    with tempfile.TemporaryDirectory() as td:
        extracted = _safe_extract_zip(raw, td)
        # Support zip rooted at LAB_UNIVERSAL_KIT/ or directly containing LabCenter/
        kit_base = td
        if not os.path.isdir(os.path.join(td, "LabCenter")):
            for entry in os.scandir(td):
                if entry.is_dir() and os.path.isdir(os.path.join(entry.path, "LabCenter")):
                    kit_base = entry.path
                    break

        src_lc = os.path.join(kit_base, "LabCenter")
        if not os.path.isdir(src_lc):
            return {"success": False, "error": "Update archive does not contain LabCenter/"}

        dst_lc = os.path.join(lab_root, "LabCenter")
        os.makedirs(dst_lc, exist_ok=True)
        for root, dirs, files in os.walk(src_lc):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", ".thumb_cache", "models")]
            rel = os.path.relpath(root, src_lc)
            out_dir = dst_lc if rel == "." else os.path.join(dst_lc, rel)
            os.makedirs(out_dir, exist_ok=True)
            for fn in files:
                if rel == "." and fn in PRESERVE_CLIENT_FILES:
                    continue
                shutil.copy2(os.path.join(root, fn), os.path.join(out_dir, fn))
                updated_count += 1

        src_bat = os.path.join(kit_base, "COMFYUI-LAB.bat")
        if os.path.isfile(src_bat):
            shutil.copy2(src_bat, os.path.join(lab_root, "COMFYUI-LAB.bat"))

        src_nodes = os.path.join(kit_base, "CustomNodes")
        if os.path.isdir(src_nodes):
            dst_nodes = os.path.join(lab_ops.find_comfy_dir(lab_root), "custom_nodes")
            os.makedirs(dst_nodes, exist_ok=True)
            for entry in os.scandir(src_nodes):
                if entry.is_dir():
                    shutil.copytree(entry.path, os.path.join(dst_nodes, entry.name), dirs_exist_ok=True)

    return {
        "success": True,
        "updated_files": updated_count,
        "message": f"Updated {updated_count} file(s). Restart COMFYUI-LAB.bat to apply.",
    }


def build_support_bundle_zip(lab_root: str, locations: List[Dict[str, Any]], has_hf_token: bool) -> bytes:
    """
    Build a sanitized in-memory .zip diagnostic bundle for Discord support (shubzcafe).
    NEVER includes hf_token.txt, access keys, or credentials.
    """
    buf = io.BytesIO()
    comfy_dir = lab_ops.find_comfy_dir(lab_root)
    doctor = lab_ops.run_setup_doctor(lab_root, locations, has_hf_token=has_hf_token)
    sys_info = lab_ops.get_system_info(lab_root, locations)
    # Strip live console tail duplication from sys_info JSON
    if isinstance(sys_info.get("comfyui"), dict):
        sys_info["comfyui"] = {k: v for k, v in sys_info["comfyui"].items() if k != "logs"}
    sys_info["labcenter_version"] = LABCENTER_VERSION
    sys_info["generated_at"] = datetime.now().isoformat()

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("setup_doctor.json", json.dumps(doctor, indent=2))
        zf.writestr("system_info.json", json.dumps(sys_info, indent=2))

        yaml_path = os.path.join(comfy_dir, "extra_model_paths.yaml")
        if os.path.isfile(yaml_path):
            zf.write(yaml_path, arcname="extra_model_paths.yaml")

        logs = lab_ops.get_error_logs(lab_root, tail=2000)
        if logs.get("exists"):
            zf.writestr("comfyui_log_tail.txt", logs.get("content", ""))
        else:
            zf.writestr("comfyui_log_tail.txt", "(comfyui.log not found yet)\n")

        # Include sanitized locations list (paths & names only)
        safe_locs = [
            {
                "name": l.get("name"),
                "path": l.get("path"),
                "is_primary": l.get("is_primary"),
                "scan_enabled": l.get("scan_enabled"),
                "models_found": l.get("models_found"),
            }
            for l in locations
        ]
        zf.writestr("locations_summary.json", json.dumps(safe_locs, indent=2))

    return buf.getvalue()
