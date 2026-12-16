"""
Online Updates Hub & Sanitized Support Bundle Manager for ComfyUI Lab Control Center.
Zero-cost GitHub manifest architecture:
  - Announcements feed (direct creator-to-client updates)
  - 1-click Workflow Pack installer with auto-backup + zip-slip protection
  - 1-click LabCenter self-updater preserving client runtime state
  - 1-click sanitized Support Bundle .zip (never includes HF tokens or keys)
"""

import hashlib
import io
import json
import mimetypes
import os
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

try:
    from PIL import Image
except Exception:
    Image = None

import lab_ops

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LABCENTER_VERSION = "4.4.1"
DEFAULT_MANIFEST_URL = "https://raw.githubusercontent.com/theshubzworld/ComfyUI-Lab-Center/main/manifest.json"
INSTALLED_PACKS_PATH = lab_ops.resolve_user_data_file("installed_packs.json", BASE_DIR)
INSTALLED_WORKFLOWS_PATH = lab_ops.resolve_user_data_file("installed_workflows.json", BASE_DIR)
UPDATES_CACHE_PATH = lab_ops.resolve_user_data_file(".updates_cache.json", BASE_DIR)
WORKFLOWS_CATALOG_CACHE_PATH = lab_ops.resolve_user_data_file(".workflows_catalog_cache.json", BASE_DIR)
STORE_THUMBS_CACHE_DIR = os.path.join(tempfile.gettempdir(), "labcenter_store_thumbs")

PRESERVE_CLIENT_FILES = {
    "locations.json",
    "settings.json",
    "hf_token.txt",
    "catalog.json",
    "installed_packs.json",
    "installed_workflows.json",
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


def load_installed_workflows() -> Dict[str, Any]:
    if not os.path.isfile(INSTALLED_WORKFLOWS_PATH):
        return {}
    try:
        with open(INSTALLED_WORKFLOWS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_installed_workflows(data: Dict[str, Any]):
    lab_ops.atomic_write_json(INSTALLED_WORKFLOWS_PATH, data)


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


def resolve_store_asset_bytes(base_url: str, rel_path: str, access_key: str = "", timeout: int = 12) -> Tuple[bytes, str]:
    """Fetch a store asset (cover image or workflow JSON) from local store folder or remote URL."""
    rel = (rel_path or "").strip().replace("\\", "/").lstrip("/")
    if not rel or ".." in rel.split("/"):
        raise ValueError(f"Invalid asset path: {rel_path}")
    base = (base_url or "").strip()
    if not base:
        raise ValueError("Missing store base_url")

    if os.path.isdir(base):
        full = os.path.abspath(os.path.join(base, rel.replace("/", os.sep)))
        base_abs = os.path.abspath(base)
        if not os.path.normcase(full).startswith(os.path.normcase(base_abs) + os.sep):
            raise ValueError("Path escapes store root")
        with open(full, "rb") as f:
            raw = f.read()
    else:
        url = base.rstrip("/") + "/" + urllib.parse.quote(rel, safe="/-_.")
        raw = _fetch_bytes(url, access_key=access_key, timeout=timeout)

    mime, _ = mimetypes.guess_type(rel)
    if rel.lower().endswith(".webp"):
        mime = "image/webp"
    return raw, (mime or "application/octet-stream")


def get_cached_cover(base_url: str, rel_path: str, width: int = 420, access_key: str = "") -> Tuple[bytes, str]:
    """Serve fast resized WebP cover thumbnails cached in system temp (clean master kit safe)."""
    w = max(0, min(1920, int(width or 0)))
    if w > 0:
        os.makedirs(STORE_THUMBS_CACHE_DIR, exist_ok=True)
        cache_key = hashlib.sha256(f"{base_url}|{rel_path}|w{w}".encode("utf-8")).hexdigest()
        cache_path = os.path.join(STORE_THUMBS_CACHE_DIR, f"{cache_key}_w{w}.webp")
        if os.path.isfile(cache_path):
            with open(cache_path, "rb") as f:
                return f.read(), "image/webp"

    raw, mime = resolve_store_asset_bytes(base_url, rel_path, access_key=access_key, timeout=15)
    if w > 0 and Image is not None:
        try:
            with Image.open(io.BytesIO(raw)) as im:
                if im.width > w:
                    im.thumbnail((w, w * 2), Image.LANCZOS)
                mode = "RGBA" if im.mode in ("RGBA", "LA", "PA") else "RGB"
                out_im = im.convert(mode)
                buf = io.BytesIO()
                out_im.save(buf, format="WEBP", quality=84, method=4)
                thumb_bytes = buf.getvalue()
                try:
                    with open(cache_path, "wb") as f:
                        f.write(thumb_bytes)
                except Exception:
                    pass
                return thumb_bytes, "image/webp"
        except Exception:
            pass
    return raw, mime


def fetch_updates_feed(
    manifest_url: str = "", access_key: str = "", lab_root: str = "", include_xxx: bool = False
) -> Dict[str, Any]:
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
            "store_categories": [],
            "store_workflows": [],
            "has_access_key": bool((access_key or "").strip()),
            "include_xxx": bool(include_xxx),
            "error": error_msg or "Updates manifest not published yet at this URL.",
        }

    # Support pointing manifest_url directly at a workflows_catalog.json file too
    direct_catalog = isinstance(raw_manifest.get("workflows"), list) and not raw_manifest.get("workflows_catalog_url")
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

    store_catalog_url = url if direct_catalog else (raw_manifest.get("workflows_catalog_url") or "").strip()
    store_categories: List[Dict[str, Any]] = []
    store_workflows: List[Dict[str, Any]] = []
    store_error = ""

    if store_catalog_url:
        raw_store = raw_manifest if direct_catalog else None
        if raw_store is None:
            try:
                spayload = _fetch_bytes(store_catalog_url, access_key=access_key, timeout=8)
                raw_store = json.loads(spayload.decode("utf-8", errors="replace"))
                if isinstance(raw_store, dict):
                    lab_ops.atomic_write_json(WORKFLOWS_CATALOG_CACHE_PATH, raw_store)
            except Exception as exc:
                store_error = str(exc)
                if os.path.isfile(WORKFLOWS_CATALOG_CACHE_PATH):
                    try:
                        with open(WORKFLOWS_CATALOG_CACHE_PATH, "r", encoding="utf-8") as f:
                            raw_store = json.load(f)
                    except Exception:
                        raw_store = None

        if isinstance(raw_store, dict):
            store_categories = raw_store.get("categories", [])
            installed_wfs = load_installed_workflows()
            if os.path.isfile(store_catalog_url):
                base_url = os.path.dirname(os.path.abspath(store_catalog_url))
            elif store_catalog_url.lower().startswith("file:///"):
                local_cat = store_catalog_url[8:].replace("/", os.sep)
                base_url = os.path.dirname(os.path.abspath(local_cat))
            else:
                base_url = store_catalog_url.rsplit("/", 1)[0] if "/" in store_catalog_url else os.path.dirname(store_catalog_url)

            has_key = bool((access_key or "").strip())
            expected_vip = str(raw_manifest.get("vip_key") or raw_store.get("vip_key") or "").strip()

            for w in raw_store.get("workflows", []):
                if not isinstance(w, dict) or not w.get("id"):
                    continue
                wid = str(w["id"])
                cur_v = str(w.get("current_version", "v1.0"))
                inst = installed_wfs.get(wid, {})
                inst_v = inst.get("version", "")
                if not inst_v:
                    wstatus = "new"
                elif is_newer_version(cur_v, inst_v):
                    wstatus = "update_available"
                else:
                    wstatus = "installed"
                versions = w.get("versions", [])
                latest_entry = versions[-1] if versions else {}
                tier = str(w.get("tier") or ("vip" if w.get("requires_key") else "standard")).lower()
                if tier not in ("standard", "vip", "xxx"):
                    tier = "standard"
                vip_unlocked = (
                    True if tier != "vip" else (
                        has_key and (not expected_vip or access_key.strip() == expected_vip or access_key.strip().startswith(("ghp_", "github_pat_")))
                    )
                )
                store_workflows.append({
                    **w,
                    "tier": tier,
                    "vip_locked": not vip_unlocked,
                    "installed_version": inst_v,
                    "status": wstatus,
                    "latest_changelog": latest_entry.get("changelog", ""),
                    "latest_guide_md": latest_entry.get("guide_md", "") if (w.get("show_guide") or latest_entry.get("guide_md")) else "",
                    "latest_models": latest_entry.get("models", []),
                    "latest_file": latest_entry.get("file", ""),
                    "base_url": base_url,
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
        "workflows_catalog_url": store_catalog_url,
        "store_categories": store_categories,
        "store_workflows": store_workflows,
        "store_error": store_error,
        "has_access_key": bool((access_key or "").strip()),
        "include_xxx": bool(include_xxx),
        "error": error_msg if source_mode == "cached" else "",
    }


def inspect_store_workflow_models(
    wf: Dict[str, Any], catalog_models: List[Dict[str, Any]], locations_mgr: Any
) -> Dict[str, Any]:
    """Match a store workflow's required models against client's connected libraries + downloader catalog."""
    cat_by_fn = {m["filename"].lower(): m for m in catalog_models}
    ready = []
    missing_in_catalog = []
    missing_unknown = []

    models_list = wf.get("latest_models") or (wf.get("versions", [{}])[-1].get("models", []) if wf.get("versions") else [])
    for fname in models_list:
        fn_low = fname.lower()
        cat_m = cat_by_fn.get(fn_low)
        folder = cat_m["folder"] if cat_m else "checkpoints"
        exp_sz = cat_m.get("size_bytes", 0) if cat_m else 0
        scan = locations_mgr.scan_model(folder, fname, exp_sz)
        if scan.get("status") in ("downloaded", "found_secondary"):
            ready.append({"filename": fname, "folder": folder, "location_name": scan.get("location_name", "Local")})
        elif cat_m:
            missing_in_catalog.append({
                "filename": fname,
                "folder": cat_m["folder"],
                "key": cat_m["key"],
                "size_gb": round(cat_m.get("size_bytes", 0) / (1024 ** 3), 2),
            })
        else:
            missing_unknown.append({"filename": fname, "folder": folder})

    return {
        "success": True,
        "ready": ready,
        "in_catalog": missing_in_catalog,
        "unknown": missing_unknown,
    }


def install_single_workflow(lab_root: str, wf: Dict[str, Any], access_key: str = "") -> Dict[str, Any]:
    """
    Install or update an individual versioned workflow into:
      ComfyUI/user/default/workflows/Shubz-Lab/<Category>/<SubCategory>/<Name> <Version>.json
    Moves any previous versions of the same workflow safely into _backups/.
    """
    tier = str(wf.get("tier") or ("vip" if wf.get("requires_key") else "standard")).lower()
    if tier == "vip" and wf.get("vip_locked") and not (access_key or "").strip():
        return {"success": False, "error": "VIP Access Key required to install this workflow."}

    wid = str(wf.get("id") or "workflow").strip()
    name = str(wf.get("name") or wid).strip()
    safe_name = "".join(c for c in name if c not in '<>:"/\\|?*').strip() or wid
    ver = str(wf.get("current_version") or "v1.0").strip()
    if not ver.lower().startswith("v"):
        ver = f"v{ver}"

    rel_file = (wf.get("latest_file") or "").strip()
    base_url = (wf.get("base_url") or "").strip()
    dl_url = (wf.get("download_url") or "").strip()
    if not dl_url and rel_file:
        if os.path.isdir(base_url):
            dl_url = os.path.join(base_url, rel_file.replace("/", os.sep))
        elif base_url:
            dl_url = base_url.rstrip("/") + "/" + rel_file.lstrip("/")

    if not dl_url:
        return {"success": False, "error": "Workflow has no downloadable file URL."}

    try:
        raw = _fetch_bytes(dl_url, access_key=access_key, timeout=30)
        json.loads(raw.decode("utf-8", errors="replace"))
    except Exception as exc:
        return {"success": False, "error": f"Failed to fetch valid workflow JSON: {exc}"}

    comfy_wf_root = os.path.join(lab_ops.find_comfy_dir(lab_root), "user", "default", "workflows")
    cat_seg = "".join(c for c in str(wf.get("category_name") or "General") if c not in '<>:"/\\|?*').strip() or "General"
    sub_seg = "".join(c for c in str(wf.get("subcategory_name") or "") if c not in '<>:"/\\|?*').strip()

    dest_dir = os.path.join(comfy_wf_root, "Shubz-Lab", cat_seg, sub_seg) if sub_seg else os.path.join(comfy_wf_root, "Shubz-Lab", cat_seg)
    os.makedirs(dest_dir, exist_ok=True)

    # Archive previous versions of this same workflow into _backups/
    backed_up: List[str] = []
    backup_dir = os.path.join(comfy_wf_root, "_backups")
    prefix = (safe_name + " v").lower()
    unversioned = (safe_name + ".json").lower()
    for entry in os.scandir(dest_dir):
        if not entry.is_file() or not entry.name.lower().endswith(".json"):
            continue
        low = entry.name.lower()
        if low.startswith(prefix) or low == unversioned:
            os.makedirs(backup_dir, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            dst_bk = os.path.join(backup_dir, f"{stamp}_{entry.name}")
            shutil.move(entry.path, dst_bk)
            backed_up.append(entry.name)

    target_file = os.path.join(dest_dir, f"{safe_name} {ver}.json")
    with open(target_file, "wb") as f:
        f.write(raw)

    installed_wfs = load_installed_workflows()
    installed_wfs[wid] = {
        "version": ver,
        "name": safe_name,
        "path": target_file,
        "installed_at": datetime.now().isoformat(),
    }
    save_installed_workflows(installed_wfs)

    return {
        "success": True,
        "workflow_id": wid,
        "version": ver,
        "target_file": target_file,
        "backed_up": backed_up,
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
            dirs[:] = [d for d in dirs if d not in ("__pycache__", ".thumb_cache", "models", "user_data")]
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
