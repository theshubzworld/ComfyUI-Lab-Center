import asyncio
import json
import os
import queue
import shutil
import socket
import subprocess
import sys
import threading
import webbrowser
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import build_catalog
import lab_ops
import model_tools
import updates_manager
from download_engine import DownloadEngine
from locations_manager import LocationsManager, get_drive_space

LAB_ROOT = lab_ops.find_lab_root(BASE_DIR)
CATALOG_PATH = lab_ops.resolve_user_data_file("catalog.json", BASE_DIR)
TOKEN_PATH = lab_ops.resolve_user_data_file("hf_token.txt", BASE_DIR)
SETTINGS_PATH = lab_ops.resolve_user_data_file("settings.json", BASE_DIR)

DEFAULT_SETTINGS = {
    "max_workers": 3,
    "use_mirror": False,
    "use_hf_engine": True,
    "updates_manifest_url": updates_manager.DEFAULT_MANIFEST_URL,
    "updates_access_key": "",
    "include_xxx": False,
}


def load_settings() -> dict:
    settings = dict(DEFAULT_SETTINGS)
    if os.path.exists(SETTINGS_PATH):
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                if "max_workers" in data:
                    try:
                        settings["max_workers"] = max(1, min(8, int(data["max_workers"])))
                    except Exception:
                        pass
                if "use_mirror" in data:
                    settings["use_mirror"] = bool(data["use_mirror"])
                if "use_hf_engine" in data:
                    settings["use_hf_engine"] = bool(data["use_hf_engine"])
                if isinstance(data.get("updates_manifest_url"), str):
                    settings["updates_manifest_url"] = data["updates_manifest_url"].strip() or updates_manager.DEFAULT_MANIFEST_URL
                if isinstance(data.get("updates_access_key"), str):
                    settings["updates_access_key"] = data["updates_access_key"].strip()
                if "include_xxx" in data:
                    settings["include_xxx"] = bool(data["include_xxx"])
        except Exception as e:
            print(f"[WARN] Failed to load settings.json: {e}")
    return settings


def save_settings(settings: dict):
    try:
        payload = {
            "max_workers": max(1, min(8, int(settings.get("max_workers", 3)))),
            "use_mirror": bool(settings.get("use_mirror", False)),
            "use_hf_engine": bool(settings.get("use_hf_engine", True)),
            "updates_manifest_url": str(settings.get("updates_manifest_url") or updates_manager.DEFAULT_MANIFEST_URL).strip(),
            "updates_access_key": str(settings.get("updates_access_key") or "").strip(),
            "include_xxx": bool(settings.get("include_xxx", False)),
        }
        lab_ops.atomic_write_json(SETTINGS_PATH, payload)
    except Exception as e:
        print(f"[WARN] Failed to save settings.json: {e}")


def get_default_models_dir() -> str:
    comfy_dir = lab_ops.find_comfy_dir(LAB_ROOT)
    if os.path.isdir(comfy_dir):
        models_dir = os.path.join(comfy_dir, "models")
        os.makedirs(models_dir, exist_ok=True)
        return os.path.abspath(models_dir)
    fallback = os.path.join(lab_ops.get_user_data_dir(BASE_DIR), "models")
    os.makedirs(fallback, exist_ok=True)
    return os.path.abspath(fallback)


def load_hf_token() -> str:
    token = os.environ.get("HF_TOKEN", "").strip()
    if token:
        return token
    if os.path.exists(TOKEN_PATH):
        try:
            with open(TOKEN_PATH, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        return line
        except Exception:
            pass
    return ""


def save_hf_token(token: str):
    try:
        content = f"# Place your Hugging Face Access Token here (starts with hf_...)\n{token.strip()}\n"
        lab_ops.atomic_write_text(TOKEN_PATH, content)
    except Exception as e:
        print(f"[WARN] Failed to save HF token: {e}")


def find_existing_instance(start_port: int = 7860, max_tries: int = 25) -> Optional[str]:
    """Check if LabCenter is already running for this LAB_ROOT to enforce single-instance safety."""
    import urllib.request

    target_root = os.path.normcase(os.path.abspath(LAB_ROOT))
    for port in range(start_port, start_port + max_tries):
        url = f"http://127.0.0.1:{port}"
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=0.35) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    if data.get("app") == "ComfyUI Lab Control Center":
                        existing_root = os.path.normcase(os.path.abspath(data.get("lab_root", "")))
                        if existing_root == target_root:
                            return url
        except Exception:
            continue
    return None


def find_free_port(start_port: int = 7860, max_tries: int = 25) -> int:
    for port in range(start_port, start_port + max_tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return start_port


DEFAULT_MODELS_DIR = get_default_models_dir()
CURRENT_HF_TOKEN = load_hf_token()
CURRENT_SETTINGS = load_settings()

locations_mgr = LocationsManager(default_path=DEFAULT_MODELS_DIR, async_index=True)
primary_loc = locations_mgr.get_primary()
lab_ops.sync_extra_model_paths(LAB_ROOT, locations_mgr.get_locations())
try:
    lab_ops.ensure_smart_downloader_installed(LAB_ROOT)
except Exception:
    pass

engine = DownloadEngine(
    target_base_dir=primary_loc["path"],
    max_workers=CURRENT_SETTINGS["max_workers"],
    hf_token=CURRENT_HF_TOKEN,
    use_mirror=CURRENT_SETTINGS["use_mirror"],
    use_hf_engine=CURRENT_SETTINGS["use_hf_engine"],
)

app = FastAPI(title="ComfyUI Lab Center", version="4.4.0")


@app.middleware("http")
async def add_no_cache_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


STATIC_DIR = os.path.join(BASE_DIR, "static")
os.makedirs(STATIC_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def load_catalog_with_status():
    if build_catalog.needs_rebuild(LAB_ROOT):
        build_catalog.build(lab_root=LAB_ROOT, probe_remote=False)

    with open(CATALOG_PATH, "r", encoding="utf-8") as f:
        catalog = json.load(f)

    models = catalog.get("models", [])
    primary = locations_mgr.get_primary()
    locations_mgr.update_location_stats(models)

    ready_count = 0
    ready_bytes = 0

    for m in models:
        key = m["key"]
        folder = m["folder"]
        fname = m["filename"]
        expected_size = m.get("size_bytes", 0)

        if key in engine.jobs:
            job = engine.jobs[key]
            m["status"] = job.status
            m["bytes_downloaded"] = job.bytes_downloaded
            m["percent"] = job.percent
            m["speed_mb"] = round(job.speed_bps / (1024 * 1024), 2)
            m["eta_seconds"] = int(job.eta_seconds)
            m["location_name"] = primary.get("name", "Primary")
            m["is_skipped"] = job.status == "completed"
            if job.status == "completed":
                ready_count += 1
                ready_bytes += expected_size
            continue

        scan = locations_mgr.scan_model(folder, fname, expected_size)
        m["status"] = scan["status"]
        m["location_name"] = scan.get("location_name", "")
        m["location_id"] = scan.get("location_id", "")
        m["is_skipped"] = scan.get("is_skipped", False)
        m["bytes_downloaded"] = scan.get("bytes", 0)

        if scan["status"] in ["downloaded", "found_secondary"]:
            m["percent"] = 100.0
            ready_count += 1
            ready_bytes += expected_size
        elif scan["status"] == "partial":
            m["percent"] = round((scan.get("bytes", 0) / expected_size) * 100, 1) if expected_size > 0 else 0
        else:
            m["percent"] = 0.0

    catalog["version"] = lab_ops.detect_lab_version(LAB_ROOT)
    catalog["ready_count"] = ready_count
    catalog["ready_bytes"] = ready_bytes
    catalog["ready_gb"] = round(ready_bytes / (1024 ** 3), 2)
    catalog["missing_count"] = len(models) - ready_count
    catalog["locations"] = locations_mgr.get_locations()
    catalog["primary_location"] = primary
    catalog["disk"] = get_drive_space(primary["path"])
    catalog["engine"] = engine.get_summary()
    return catalog


@app.get("/favicon.ico")
def serve_favicon():
    ico_path = os.path.join(STATIC_DIR, "favicon.ico")
    if os.path.isfile(ico_path):
        return FileResponse(ico_path, media_type="image/x-icon")
    return JSONResponse({"error": "favicon not found"}, status_code=404)


@app.get("/")
def serve_index():
    index_file = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_file):
        with open(index_file, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse("<h1>ComfyUI Lab Control Center starting up...</h1>")


# ==================== LAB CONTROL ENDPOINTS ====================

@app.get("/api/health")
def api_health():
    return {
        "ok": True,
        "app": "ComfyUI Lab Control Center",
        "lab_root": LAB_ROOT,
        "pid": os.getpid(),
        "version": lab_ops.detect_lab_version(LAB_ROOT),
    }


@app.get("/api/lab/info")
def api_lab_info():
    return lab_ops.get_system_info(LAB_ROOT, locations_mgr.get_locations())


class StartComfyRequest(BaseModel):
    sage: bool = False


@app.post("/api/lab/start")
def api_lab_start(req: StartComfyRequest):
    return lab_ops.comfy_manager.start(LAB_ROOT, sage=req.sage)


class RestartComfyRequest(BaseModel):
    sage: Optional[bool] = None


@app.post("/api/lab/restart")
def api_lab_restart(req: RestartComfyRequest):
    return lab_ops.comfy_manager.restart(LAB_ROOT, sage=req.sage)


@app.post("/api/lab/stop")
def api_lab_stop():
    return lab_ops.comfy_manager.stop(LAB_ROOT)


@app.get("/api/lab/verify-comfyui")
def api_lab_verify_comfyui():
    return lab_ops.verify_live_comfyui_models()


@app.get("/api/lab/doctor")
def api_lab_doctor():
    return lab_ops.run_setup_doctor(LAB_ROOT, locations_mgr.get_locations(), has_hf_token=bool(load_hf_token()))


@app.get("/api/lab/workflow-files")
def api_lab_workflow_files():
    return lab_ops.list_workspace_workflows(LAB_ROOT)


@app.get("/api/lab/support-bundle")
def api_lab_support_bundle():
    zip_bytes = updates_manager.build_support_bundle_zip(
        LAB_ROOT, locations_mgr.get_locations(), has_hf_token=bool(load_hf_token())
    )
    from datetime import datetime as _dt

    fname = f"comfyui-lab-support-{_dt.now().strftime('%Y%m%d-%H%M')}.zip"
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# ==================== UPDATES HUB ENDPOINTS ====================

@app.get("/api/updates/feed")
def api_updates_feed():
    return updates_manager.fetch_updates_feed(
        manifest_url=CURRENT_SETTINGS.get("updates_manifest_url", ""),
        access_key=CURRENT_SETTINGS.get("updates_access_key", ""),
        lab_root=LAB_ROOT,
        include_xxx=bool(CURRENT_SETTINGS.get("include_xxx", False)),
    )


@app.get("/api/updates/cover")
def api_updates_cover(base_url: str = "", rel: str = "", w: int = 420):
    if not base_url or not rel:
        return Response(status_code=404)
    try:
        raw, mime = updates_manager.get_cached_cover(
            base_url=base_url,
            rel_path=rel,
            width=w,
            access_key=CURRENT_SETTINGS.get("updates_access_key", ""),
        )
        return Response(
            content=raw,
            media_type=mime,
            headers={"Cache-Control": "public, max-age=3600"},
        )
    except Exception:
        return Response(status_code=404)


@app.post("/api/updates/git-pull")
def api_updates_git_pull():
    return updates_manager.git_pull_self_update(LAB_ROOT)


class UpdatesConfigRequest(BaseModel):
    manifest_url: Optional[str] = None
    access_key: Optional[str] = None
    include_xxx: Optional[bool] = None


@app.post("/api/updates/config")
def api_updates_config(req: UpdatesConfigRequest):
    if req.manifest_url is not None:
        CURRENT_SETTINGS["updates_manifest_url"] = req.manifest_url.strip() or updates_manager.DEFAULT_MANIFEST_URL
    if req.access_key is not None:
        CURRENT_SETTINGS["updates_access_key"] = req.access_key.strip()
    if req.include_xxx is not None:
        CURRENT_SETTINGS["include_xxx"] = bool(req.include_xxx)
    save_settings(CURRENT_SETTINGS)
    return {
        "success": True,
        "manifest_url": CURRENT_SETTINGS["updates_manifest_url"],
        "has_access_key": bool(CURRENT_SETTINGS["updates_access_key"]),
        "include_xxx": bool(CURRENT_SETTINGS.get("include_xxx", False)),
        "feed": updates_manager.fetch_updates_feed(
            manifest_url=CURRENT_SETTINGS["updates_manifest_url"],
            access_key=CURRENT_SETTINGS["updates_access_key"],
            lab_root=LAB_ROOT,
            include_xxx=bool(CURRENT_SETTINGS.get("include_xxx", False)),
        ),
    }


class InstallPackRequest(BaseModel):
    pack: dict


@app.post("/api/updates/install-pack")
def api_updates_install_pack(req: InstallPackRequest):
    res = updates_manager.install_workflow_pack(
        LAB_ROOT, req.pack, access_key=CURRENT_SETTINGS.get("updates_access_key", "")
    )
    if res.get("success"):
        try:
            build_catalog.build(lab_root=LAB_ROOT, probe_remote=False)
        except Exception:
            pass
    return res


class SelfUpdateRequest(BaseModel):
    download_url: str


@app.post("/api/updates/self-update")
def api_updates_self_update(req: SelfUpdateRequest):
    return updates_manager.apply_labcenter_update(
        LAB_ROOT, req.download_url, access_key=CURRENT_SETTINGS.get("updates_access_key", "")
    )


class StoreWorkflowReq(BaseModel):
    workflow: dict


@app.post("/api/updates/workflow-details")
def api_updates_workflow_details(req: StoreWorkflowReq):
    cat = load_catalog_with_status()
    return updates_manager.inspect_store_workflow_models(req.workflow, cat.get("models", []), locations_mgr)


@app.post("/api/updates/install-workflow")
def api_updates_install_workflow(req: StoreWorkflowReq):
    return updates_manager.install_single_workflow(
        LAB_ROOT, req.workflow, access_key=CURRENT_SETTINGS.get("updates_access_key", "")
    )


class OpenFolderRequest(BaseModel):
    key: str


@app.post("/api/lab/open-folder")
def api_lab_open_folder(req: OpenFolderRequest):
    return lab_ops.open_folder(LAB_ROOT, req.key)


@app.post("/api/lab/shortcuts")
def api_lab_shortcuts():
    return lab_ops.create_desktop_shortcuts(LAB_ROOT)


@app.post("/api/lab/sync-workflows")
def api_lab_sync_workflows():
    return lab_ops.sync_workflows(LAB_ROOT)


@app.post("/api/lab/sync-prompts")
def api_lab_sync_prompts():
    return lab_ops.sync_prompts(LAB_ROOT)


@app.get("/api/lab/logs")
def api_lab_logs(tail: int = 2000):
    return lab_ops.get_error_logs(LAB_ROOT, tail=tail)


@app.post("/api/lab/pick-folder")
def api_lab_pick_folder():
    path = lab_ops.pick_folder_dialog()
    return {"success": bool(path), "path": path or ""}


@app.post("/api/lab/sync-extra-paths")
def api_lab_sync_extra_paths():
    return lab_ops.sync_extra_model_paths(LAB_ROOT, locations_mgr.get_locations())


@app.post("/api/lab/open-extra-paths")
def api_lab_open_extra_paths():
    return lab_ops.open_extra_paths_file(LAB_ROOT)


# ==================== GALLERY ENDPOINTS ====================

@app.get("/api/gallery")
def api_gallery_list(source: str = "output", limit: int = 200):
    return lab_ops.list_gallery_media(LAB_ROOT, source=source, limit=limit)


@app.get("/api/gallery/file")
def api_gallery_file(source: str = "output", path: str = ""):
    target = lab_ops.resolve_gallery_file(LAB_ROOT, source, path)
    if not target:
        return JSONResponse({"error": "File not found"}, status_code=404)
    return FileResponse(target, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/gallery/thumb")
def api_gallery_thumb(source: str = "output", path: str = ""):
    thumb = lab_ops.get_or_create_thumbnail(LAB_ROOT, source, path, max_px=360)
    if not thumb:
        return JSONResponse({"error": "Thumbnail unavailable"}, status_code=404)
    media_type = "image/webp" if thumb.endswith(".webp") else None
    return FileResponse(thumb, media_type=media_type, headers={"Cache-Control": "public, max-age=86400"})


class GalleryFileRequest(BaseModel):
    source: str = "output"
    rel_path: str


@app.post("/api/gallery/reveal")
def api_gallery_reveal(req: GalleryFileRequest):
    return lab_ops.reveal_gallery_file(LAB_ROOT, req.source, req.rel_path)


@app.post("/api/gallery/send-to-input")
def api_gallery_send_to_input(req: GalleryFileRequest):
    return lab_ops.copy_output_to_input(LAB_ROOT, req.rel_path)


@app.post("/api/gallery/delete")
def api_gallery_delete(req: GalleryFileRequest):
    return lab_ops.delete_gallery_file(LAB_ROOT, req.source, req.rel_path)


# ==================== MODEL TOOLS (HF SEARCH, DUPLICATES, JSON SCANNER, CUSTOM URL) ====================

class HfSearchRequest(BaseModel):
    filename: str


@app.post("/api/tools/hf-search")
def api_tools_hf_search(req: HfSearchRequest):
    return model_tools.search_huggingface_for_file(req.filename, hf_token=load_hf_token())


class CustomDownloadRequest(BaseModel):
    url: str
    folder: str = "checkpoints"
    filename: Optional[str] = ""


@app.post("/api/tools/download-custom")
def api_tools_download_custom(req: CustomDownloadRequest):
    url = build_catalog.clean_url(req.url)
    if not (url.startswith("http://") or url.startswith("https://")):
        return JSONResponse({"success": False, "error": "Invalid URL"}, status_code=400)
    folder = req.folder.strip().replace("\\", "/").strip("/") or "checkpoints"
    fname = (req.filename or "").strip() or os.path.basename(url.split("?")[0])
    if not fname:
        return JSONResponse({"success": False, "error": "Could not determine filename from URL"}, status_code=400)
    key = f"{folder}/{fname}".lower()
    job = engine.add_job(key=key, url=url, folder=folder, filename=fname, expected_size=0)
    return {"success": True, "job": job.to_dict(), "summary": engine.get_summary()}


@app.get("/api/tools/duplicates")
def api_tools_duplicates():
    return model_tools.find_disk_duplicates(locations_mgr.get_locations())


class DeleteDuplicateRequest(BaseModel):
    path: str


@app.post("/api/tools/duplicates/delete")
def api_tools_delete_duplicate(req: DeleteDuplicateRequest):
    res = model_tools.delete_duplicate_file(req.path, locations_mgr.get_locations())
    if res.get("success"):
        locations_mgr.rebuild_all_indexes()
    return res


class ScanWorkflowRequest(BaseModel):
    filename: Optional[str] = ""
    content: str


@app.post("/api/tools/scan-workflow")
def api_tools_scan_workflow(req: ScanWorkflowRequest):
    cat = load_catalog_with_status()
    return model_tools.scan_workflow_json_models(req.content, cat.get("models", []), locations_mgr)


class ScanWorkspaceWorkflowRequest(BaseModel):
    rel_path: str


@app.post("/api/tools/scan-workflow-file")
def api_tools_scan_workflow_file(req: ScanWorkspaceWorkflowRequest):
    content = lab_ops.read_workspace_workflow(LAB_ROOT, req.rel_path)
    if content is None:
        return JSONResponse({"success": False, "error": "Workflow file not found"}, status_code=404)
    cat = load_catalog_with_status()
    res = model_tools.scan_workflow_json_models(content, cat.get("models", []), locations_mgr)
    res["filename"] = os.path.basename(req.rel_path)
    res["rel_path"] = req.rel_path
    return res


class CheckLinksRequest(BaseModel):
    model_keys: list


@app.post("/api/tools/check-links")
def api_tools_check_links(req: CheckLinksRequest):
    cat = load_catalog_with_status()
    mmap = {m["key"]: m for m in cat.get("models", [])}
    targets = [mmap[k] for k in req.model_keys if k in mmap]
    return model_tools.check_model_links(targets, hf_token=load_hf_token())


# ==================== CATALOG & DOWNLOADER ENDPOINTS ====================

@app.get("/api/catalog")
def api_catalog():
    return load_catalog_with_status()


class RebuildCatalogRequest(BaseModel):
    probe_remote: bool = False


@app.post("/api/catalog/rebuild")
def api_rebuild_catalog(req: RebuildCatalogRequest):
    build_catalog.build(lab_root=LAB_ROOT, probe_remote=req.probe_remote)
    locations_mgr.rebuild_all_indexes()
    return {"success": True, "catalog": load_catalog_with_status()}


@app.get("/api/locations")
def api_get_locations():
    return {
        "locations": locations_mgr.get_locations(),
        "primary": locations_mgr.get_primary(),
        "search_all": locations_mgr.search_all_locations,
        "suggestions": locations_mgr.find_suggested_locations(),
        "yaml_imports": locations_mgr.discover_yaml_chain_locations(),
    }


class AddLocationRequest(BaseModel):
    path: str
    name: Optional[str] = None
    is_primary: Optional[bool] = False
    scan_enabled: Optional[bool] = True


@app.post("/api/locations/add")
def api_add_location(req: AddLocationRequest):
    new_loc = locations_mgr.add_location(req.path, req.name, bool(req.is_primary), bool(req.scan_enabled))
    if req.is_primary:
        engine.update_config(target_base_dir=new_loc["path"])
    extra = lab_ops.sync_extra_model_paths(LAB_ROOT, locations_mgr.get_locations())
    return {
        "success": True,
        "locations": locations_mgr.get_locations(),
        "primary": locations_mgr.get_primary(),
        "extra_paths": extra,
        "catalog": load_catalog_with_status(),
    }


class SetPrimaryRequest(BaseModel):
    id: str


@app.post("/api/locations/set-primary")
def api_set_primary(req: SetPrimaryRequest):
    ok = locations_mgr.set_primary(req.id)
    if ok:
        new_primary = locations_mgr.get_primary()
        engine.update_config(target_base_dir=new_primary["path"])
    extra = lab_ops.sync_extra_model_paths(LAB_ROOT, locations_mgr.get_locations())
    return {
        "success": ok,
        "locations": locations_mgr.get_locations(),
        "primary": locations_mgr.get_primary(),
        "extra_paths": extra,
    }


class RemoveLocationRequest(BaseModel):
    id: str


@app.post("/api/locations/remove")
def api_remove_location(req: RemoveLocationRequest):
    ok = locations_mgr.remove_location(req.id)
    new_primary = locations_mgr.get_primary()
    engine.update_config(target_base_dir=new_primary["path"])
    extra = lab_ops.sync_extra_model_paths(LAB_ROOT, locations_mgr.get_locations())
    return {
        "success": ok,
        "locations": locations_mgr.get_locations(),
        "primary": new_primary,
        "extra_paths": extra,
        "catalog": load_catalog_with_status(),
    }


class ToggleSearchRequest(BaseModel):
    search_all: bool


@app.post("/api/locations/toggle-search")
def api_toggle_search(req: ToggleSearchRequest):
    locations_mgr.search_all_locations = req.search_all
    locations_mgr.save()
    return {"success": True, "search_all": locations_mgr.search_all_locations, "catalog": load_catalog_with_status()}


class ToggleLocScanRequest(BaseModel):
    id: str
    scan_enabled: bool


@app.post("/api/locations/toggle-scan")
def api_toggle_loc_scan(req: ToggleLocScanRequest):
    ok = locations_mgr.toggle_scan(req.id, req.scan_enabled)
    extra = lab_ops.sync_extra_model_paths(LAB_ROOT, locations_mgr.get_locations())
    return {
        "success": ok,
        "locations": locations_mgr.get_locations(),
        "extra_paths": extra,
        "catalog": load_catalog_with_status(),
    }


@app.post("/api/locations/rescan")
def api_rescan_locations():
    locations_mgr.rebuild_all_indexes()
    extra = lab_ops.sync_extra_model_paths(LAB_ROOT, locations_mgr.get_locations())
    cat = load_catalog_with_status()
    return {
        "success": True,
        "locations": locations_mgr.get_locations(),
        "primary": locations_mgr.get_primary(),
        "extra_paths": extra,
        "ready_count": cat.get("ready_count", 0),
        "ready_gb": cat.get("ready_gb", 0),
        "catalog": cat,
    }


@app.get("/api/status")
def api_status():
    summary = engine.get_summary()
    jobs_list = [j.to_dict() for j in engine.jobs.values()]
    primary = locations_mgr.get_primary()
    return {"summary": summary, "jobs": jobs_list, "primary": primary, "disk": get_drive_space(primary["path"])}


class DownloadRequest(BaseModel):
    model_keys: list
    skip_existing: Optional[bool] = True


@app.post("/api/download")
def api_start_download(req: DownloadRequest):
    if not os.path.exists(CATALOG_PATH):
        return JSONResponse({"error": "Catalog not built"}, status_code=500)

    with open(CATALOG_PATH, "r", encoding="utf-8") as f:
        catalog = json.load(f)

    models_map = {m["key"]: m for m in catalog.get("models", [])}
    added_jobs = []
    skipped_jobs = []

    for key in req.model_keys:
        if key in models_map:
            m = models_map[key]
            if req.skip_existing:
                scan = locations_mgr.scan_model(m["folder"], m["filename"], m.get("size_bytes", 0))
                if scan.get("status") in ["downloaded", "found_secondary"]:
                    skipped_jobs.append(m["filename"])
                    continue

            job = engine.add_job(
                key=key,
                url=m["url"],
                folder=m["folder"],
                filename=m["filename"],
                expected_size=m.get("size_bytes", 0),
            )
            added_jobs.append(job.to_dict())

    return {
        "success": True,
        "queued_count": len(added_jobs),
        "skipped_count": len(skipped_jobs),
        "skipped_models": skipped_jobs,
        "summary": engine.get_summary(),
    }


class ActionRequest(BaseModel):
    key: Optional[str] = None


@app.post("/api/pause")
def api_pause(req: ActionRequest):
    if req.key:
        engine.pause_job(req.key)
    else:
        engine.pause_all()
    return {"success": True, "summary": engine.get_summary()}


@app.post("/api/resume")
def api_resume(req: ActionRequest):
    if req.key:
        engine.resume_job(req.key)
    else:
        engine.resume_all()
    return {"success": True, "summary": engine.get_summary()}


@app.post("/api/cancel")
def api_cancel(req: ActionRequest):
    if req.key:
        engine.cancel_job(req.key)
    else:
        engine.cancel_all()
    return {"success": True, "summary": engine.get_summary()}


class SettingsRequest(BaseModel):
    target_dir: Optional[str] = None
    max_workers: Optional[int] = None
    use_mirror: Optional[bool] = None
    hf_token: Optional[str] = None
    use_hf_engine: Optional[bool] = None


@app.get("/api/settings")
def api_get_settings():
    token = load_hf_token()
    return {
        "max_workers": CURRENT_SETTINGS["max_workers"],
        "use_mirror": CURRENT_SETTINGS["use_mirror"],
        "use_hf_engine": CURRENT_SETTINGS["use_hf_engine"],
        "hf_token": token,
        "has_hf_token": bool(token),
        "primary": locations_mgr.get_primary(),
    }


@app.post("/api/settings")
def api_settings(req: SettingsRequest):
    if req.hf_token is not None:
        save_hf_token(req.hf_token)

    if req.max_workers is not None:
        CURRENT_SETTINGS["max_workers"] = max(1, min(8, int(req.max_workers)))
    if req.use_mirror is not None:
        CURRENT_SETTINGS["use_mirror"] = bool(req.use_mirror)
    if req.use_hf_engine is not None:
        CURRENT_SETTINGS["use_hf_engine"] = bool(req.use_hf_engine)
    save_settings(CURRENT_SETTINGS)

    if req.target_dir:
        locations_mgr.add_location(req.target_dir, is_primary=True)
        primary = locations_mgr.get_primary()
        target_path = primary["path"]
        lab_ops.sync_extra_model_paths(LAB_ROOT, locations_mgr.get_locations())
    else:
        target_path = locations_mgr.get_primary()["path"]

    engine.update_config(
        target_base_dir=target_path,
        max_workers=CURRENT_SETTINGS["max_workers"],
        hf_token=req.hf_token,
        use_mirror=CURRENT_SETTINGS["use_mirror"],
        use_hf_engine=CURRENT_SETTINGS["use_hf_engine"],
    )

    return {
        "success": True,
        "settings": dict(CURRENT_SETTINGS),
        "summary": engine.get_summary(),
        "primary": locations_mgr.get_primary(),
        "disk": get_drive_space(target_path),
    }


@app.get("/api/stream")
async def api_sse_stream(request: Request):
    q = engine.subscribe_events()

    async def event_generator():
        try:
            yield f"data: {json.dumps({'event': 'initial_state', 'data': engine.get_summary()})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = q.get_nowait()
                    yield f"data: {json.dumps(event)}\n\n"
                except queue.Empty:
                    await asyncio.sleep(0.2)
        except asyncio.CancelledError:
            pass
        finally:
            engine.unsubscribe_events(q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


def auto_open_app_window(url: str):
    import time

    time.sleep(1.0)
    try:
        webbrowser.open(url)
    except Exception:
        pass


if __name__ == "__main__":
    import uvicorn

    existing_url = find_existing_instance(7860)
    if existing_url:
        print(f"[LabCenter] Already running at {existing_url} — reusing active instance.")
        if "--no-browser" not in sys.argv:
            try:
                webbrowser.open(existing_url)
            except Exception:
                pass
        sys.exit(0)

    port = find_free_port(7860)
    server_url = f"http://127.0.0.1:{port}"
    ver = lab_ops.detect_lab_version(LAB_ROOT)

    print("==========================================================")
    print("               COMFYUI LAB CONTROL CENTER")
    print(f"                  Universal Edition ({ver})")
    print("                 Discord: SHUBZCAFE")
    print(f"             Lab Root : {LAB_ROOT}")
    print(f"             Server   : {server_url}")
    print(f"             Models   : {locations_mgr.get_primary()['path']}")
    print("==========================================================")

    if "--no-browser" not in sys.argv:
        threading.Thread(target=auto_open_app_window, args=(server_url,), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
