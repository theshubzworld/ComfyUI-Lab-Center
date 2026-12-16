"""
ComfyUI-Lab SmartDownloader Companion Hook
==========================================
Transparently upgrades ComfyUI-Studio-nodes' `HuggingFaceDownloader` node at
startup without changing its node name, inputs, or breaking any existing
workflow JSON.

Capabilities added automatically:
  1. Multi-location duplicate skip: searches ALL ComfyUI `folder_paths`
     (including every external drive in `extra_model_paths.yaml`, folder aliases
     like unet<->diffusion_models & clip<->text_encoders, and nested subfolders)
     PLUS all enabled libraries in `LabCenter/locations.json`.
  2. Active Download Target: saves newly downloaded models to the primary
     destination configured in `LabCenter/locations.json` (fallback: local models/).
  3. Auto-applies `LabCenter/hf_token.txt` (when node token is blank) and
     `LabCenter/settings.json` (`use_mirror` -> hf-mirror.com) + fixes /blob/ links.
  4. HTML / corrupt weight response guard so gated/dead links never save fake
     .safetensors files to disk.
"""

import json
import logging
import os
import threading
import time
from typing import Dict, List, Optional, Tuple

import folder_paths

NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}

WEIGHT_EXTENSIONS = (".safetensors", ".ckpt", ".gguf", ".bin", ".pt", ".pth", ".onnx", ".sft")
MIN_VALID_WEIGHT_BYTES = 32 * 1024  # 32 KB guard against HTML/corrupt stubs

FOLDER_ALIASES: Dict[str, List[str]] = {
    "unet": ["unet", "diffusion_models"],
    "diffusion_models": ["diffusion_models", "unet"],
    "clip": ["clip", "text_encoders"],
    "text_encoders": ["text_encoders", "clip"],
    "controlnet": ["controlnet", "t2i_adapter"],
    "t2i_adapter": ["t2i_adapter", "controlnet"],
    "ultralytics/bbox": ["ultralytics_bbox", "ultralytics"],
    "ultralytics/segm": ["ultralytics_segm", "ultralytics"],
    "mmdets/bbox": ["mmdets_bbox", "mmdets"],
    "mmdets/segm": ["mmdets_segm", "mmdets"],
}

_PATCHED = False
_PATCH_LOCK = threading.Lock()


def _find_labcenter_dir() -> Optional[str]:
    """Walk up from ComfyUI base_path to locate LabCenter/ universally."""
    base = os.path.abspath(getattr(folder_paths, "base_path", os.path.dirname(folder_paths.models_dir)))
    cur = base
    for _ in range(5):
        cand = os.path.join(cur, "LabCenter")
        if os.path.isdir(cand):
            return cand
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return None


def _resolve_labcenter_state_file(filename: str) -> Optional[str]:
    lc = _find_labcenter_dir()
    if not lc:
        return None
    for cand in (os.path.join(lc, "user_data", filename), os.path.join(lc, filename)):
        if os.path.isfile(cand):
            return cand
    return None


def _load_labcenter_locations() -> List[Dict]:
    loc_file = _resolve_labcenter_state_file("locations.json")
    if not loc_file:
        return []
    try:
        with open(loc_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("locations", []) if isinstance(data, dict) else []
    except Exception:
        return []


def _load_labcenter_token() -> str:
    env_tok = os.environ.get("HF_TOKEN", "").strip()
    if env_tok:
        return env_tok
    tok_file = _resolve_labcenter_state_file("hf_token.txt")
    if not tok_file:
        return ""
    try:
        with open(tok_file, "r", encoding="utf-8") as f:
            for line in f:
                s = line.strip()
                if s and not s.startswith("#"):
                    return s
    except Exception:
        pass
    return ""


def _load_labcenter_settings() -> Dict:
    set_file = _resolve_labcenter_state_file("settings.json")
    if not set_file:
        return {}
    try:
        with open(set_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _resolve_models_root(path: str) -> str:
    p = os.path.abspath(path)
    if os.path.basename(p).lower() == "models":
        return p
    for cand in (
        os.path.join(p, "models"),
        os.path.join(p, "App", "ComfyUI", "models"),
        os.path.join(p, "ComfyUI", "models"),
    ):
        if os.path.isdir(cand):
            return os.path.abspath(cand)
    return p


def _resolve_primary_models_dir() -> str:
    """Return active primary download destination from LabCenter, falling back to ComfyUI models_dir."""
    locs = _load_labcenter_locations()
    for loc in locs:
        if loc.get("is_primary") and loc.get("path"):
            resolved = _resolve_models_root(loc["path"])
            if os.path.isdir(resolved):
                return resolved
    return folder_paths.models_dir


def _friendly_location_label(found_path: str, lab_locations: List[Dict]) -> str:
    norm_found = os.path.normcase(os.path.abspath(found_path))
    for loc in lab_locations:
        p = loc.get("path", "")
        if not p:
            continue
        norm_loc = os.path.normcase(_resolve_models_root(p))
        if norm_found.startswith(norm_loc + os.sep):
            return (loc.get("name") or os.path.basename(os.path.dirname(norm_loc)) or "Library").replace(
                "(Primary Target)", ""
            ).strip()
    local_models = os.path.normcase(os.path.abspath(folder_paths.models_dir))
    if norm_found.startswith(local_models + os.sep):
        return "Local ComfyUI"
    parts = [p for p in os.path.abspath(found_path).replace("\\", "/").split("/") if p]
    for idx, part in enumerate(parts):
        if part.lower() == "models" and idx > 0:
            prev = parts[idx - 1]
            if prev.lower() in ("comfyui", "app") and idx > 1:
                return parts[idx - 2]
            return prev
    return "External Library"


def _is_valid_existing_file(path: str) -> bool:
    try:
        if not os.path.isfile(path):
            return False
        sz = os.path.getsize(path)
        if path.lower().endswith(WEIGHT_EXTENSIONS):
            return sz >= MIN_VALID_WEIGHT_BYTES
        return sz > 0
    except OSError:
        return False


def _clean_hf_url(url: str, use_mirror: bool = False) -> str:
    cleaned = url.strip()
    if "huggingface.co/" in cleaned and "/blob/" in cleaned:
        cleaned = cleaned.replace("/blob/", "/resolve/", 1)
    if use_mirror and cleaned.startswith("https://huggingface.co/"):
        cleaned = "https://hf-mirror.com/" + cleaned[len("https://huggingface.co/"):]
    return cleaned


def find_existing_model_anywhere(folder: str, filename: str) -> Optional[Tuple[str, int, str]]:
    """
    Search ALL ComfyUI folder_paths (including extra_model_paths.yaml) and ALL
    enabled LabCenter locations for an existing copy of `filename`.

    Returns (full_path, size_bytes, location_label) or None.
    """
    target_name = os.path.basename(filename.strip())
    if not target_name:
        return None
    target_lower = target_name.lower()
    norm_folder = folder.strip().replace("\\", "/").strip("/")
    top_folder = norm_folder.split("/")[0] if norm_folder else ""
    sub_rel = norm_folder[len(top_folder) + 1:] if "/" in norm_folder else ""

    lab_locations = _load_labcenter_locations()

    # 1. Gather category search dirs from ComfyUI's live folder_paths (covers extra_model_paths.yaml!)
    candidate_keys: List[str] = []
    for k in (norm_folder, top_folder):
        if k and k not in candidate_keys:
            candidate_keys.append(k)
        for alias in FOLDER_ALIASES.get(k.lower(), []):
            if alias not in candidate_keys:
                candidate_keys.append(alias)

    category_dirs: List[str] = []
    seen_dirs = set()

    def _add_dir(d: str):
        if not d or not os.path.isdir(d):
            return
        nd = os.path.normcase(os.path.abspath(d))
        if nd not in seen_dirs:
            seen_dirs.add(nd)
            category_dirs.append(os.path.abspath(d))

    for key in candidate_keys:
        try:
            for p in folder_paths.get_folder_paths(key):
                if sub_rel:
                    _add_dir(os.path.join(p, sub_rel))
                _add_dir(p)
        except Exception:
            pass

    # 2. Also gather enabled LabCenter locations (models/<folder> and aliases)
    lab_model_roots: List[str] = []
    seen_roots = set()
    for loc in lab_locations:
        if not loc.get("scan_enabled", True) and not loc.get("is_primary", False):
            continue
        raw_p = loc.get("path", "")
        if not raw_p:
            continue
        mroot = _resolve_models_root(raw_p)
        if os.path.isdir(mroot):
            nm = os.path.normcase(mroot)
            if nm not in seen_roots:
                seen_roots.add(nm)
                lab_model_roots.append(mroot)
            for key in candidate_keys:
                _add_dir(os.path.join(mroot, key.replace("/", os.sep)))

    # Always include local ComfyUI models_dir
    local_root = os.path.abspath(folder_paths.models_dir)
    if os.path.isdir(local_root):
        if os.path.normcase(local_root) not in seen_roots:
            lab_model_roots.append(local_root)
        for key in candidate_keys:
            _add_dir(os.path.join(local_root, key.replace("/", os.sep)))

    # 3. Fast O(1) direct check in every candidate category dir
    for d in category_dirs:
        direct = os.path.join(d, target_name)
        if _is_valid_existing_file(direct):
            return direct, os.path.getsize(direct), _friendly_location_label(direct, lab_locations)

    # 4. Recursive subfolder check inside category dirs (e.g. loras/FLUX/foo.safetensors)
    for d in category_dirs:
        try:
            for root, dirs, files in os.walk(d):
                dirs[:] = [x for x in dirs if not x.startswith(".")]
                for fn in files:
                    if fn.lower() == target_lower:
                        full = os.path.join(root, fn)
                        if _is_valid_existing_file(full):
                            return full, os.path.getsize(full), _friendly_location_label(full, lab_locations)
        except Exception:
            pass

    # 5. Broad fallback across all connected model roots (handles models placed in sibling category folders)
    for mroot in lab_model_roots:
        try:
            for root, dirs, files in os.walk(mroot):
                dirs[:] = [x for x in dirs if not x.startswith(".")]
                for fn in files:
                    if fn.lower() == target_lower:
                        full = os.path.join(root, fn)
                        if _is_valid_existing_file(full):
                            return full, os.path.getsize(full), _friendly_location_label(full, lab_locations)
        except Exception:
            pass

    return None


def patch_huggingface_downloader(cls) -> bool:
    """Wrap HuggingFaceDownloader.download_models and download_file_worker cleanly."""
    if getattr(cls, "_lab_smart_patched", False):
        return True

    orig_worker = cls.download_file_worker

    def smart_download_file_worker(
        self, download_info, enable_notifications, max_speed_mbps, enable_resume, validate_files, hf_token
    ):
        url, filepath, key, folder, filename = download_info
        settings = _load_labcenter_settings()
        use_mirror = bool(settings.get("use_mirror", False))
        effective_token = (hf_token or "").strip() or _load_labcenter_token()
        clean_url = _clean_hf_url(url, use_mirror=use_mirror)

        # Quick HEAD content-type guard for weight files to avoid saving HTML 404/login pages
        if filename.lower().endswith(WEIGHT_EXTENSIONS):
            try:
                import requests

                hdrs = {"Authorization": f"Bearer {effective_token}"} if effective_token else {}
                head = requests.head(clean_url, headers=hdrs, allow_redirects=True, timeout=10)
                ctype = (head.headers.get("content-type") or "").lower()
                if head.status_code >= 400:
                    raise RuntimeError(f"HTTP {head.status_code} from host (check link or HF token)")
                if "text/html" in ctype:
                    raise RuntimeError("Link returned an HTML webpage instead of model weights (gated repo or dead URL)")
            except RuntimeError as err:
                self.download_status[key] = {
                    "status": "error",
                    "progress": 0,
                    "error": str(err),
                    "speed": 0,
                    "filename": filename,
                }
                print(f"[HF Downloader] ✗ {filename}: {err}")
                return
            except Exception:
                # Network hiccup on HEAD — let main streaming GET attempt the download
                pass

        return orig_worker(
            self,
            (clean_url, filepath, key, folder, filename),
            enable_notifications,
            max_speed_mbps,
            enable_resume,
            validate_files,
            effective_token,
        )

    def smart_download_models(
        self,
        download_links,
        auto_download,
        max_concurrent_downloads,
        max_download_speed_mbps,
        enable_resume,
        validate_files,
        enable_notifications,
        auto_organize,
        hf_token="",
    ):
        lines = [line.strip() for line in (download_links or "").split("\n") if line.strip()]
        if not lines:
            return ("No download links provided", self.get_download_history_summary())

        effective_token = (hf_token or "").strip() or _load_labcenter_token()
        primary_models_dir = _resolve_primary_models_dir()
        self.base_models_path = primary_models_dir

        results = []
        self.download_status.clear()
        self.filenames.clear()

        for i, line in enumerate(lines):
            url, folder, filename, error = self.parse_download_line(line)
            if error:
                results.append(f"Line {i + 1}: ERROR - {error}")
                continue

            final_folder = self.get_organized_folder(folder, filename, auto_organize)

            # Smart multi-location check across extra_model_paths.yaml + LabCenter libraries
            found = find_existing_model_anywhere(final_folder, filename)
            if found:
                found_path, file_size, loc_label = found
                if validate_files:
                    remote_info = self.get_remote_file_info(_clean_hf_url(url), effective_token)
                    if remote_info["size"] > 0 and abs(file_size - remote_info["size"]) > 1024:
                        results.append(f"⚠ {filename}: Size mismatch in {loc_label}, will re-download")
                    else:
                        msg = f"✓ {filename}: Already exists in {loc_label} ({self.format_size(file_size)}) — skipped"
                        print(f"[HF Downloader] {msg}")
                        results.append(msg)
                        continue
                else:
                    msg = f"✓ {filename}: Already exists in {loc_label} ({self.format_size(file_size)}) — skipped"
                    print(f"[HF Downloader] {msg}")
                    results.append(msg)
                    continue

            folder_path = os.path.join(primary_models_dir, final_folder)
            filepath = os.path.join(folder_path, filename)

            if not auto_download:
                results.append(f"⏸ {filename}: Ready to download to {primary_models_dir} (auto_download disabled)")
                continue

            key = f"download_{i}"
            self.filenames[key] = filename
            self.download_queue.put((url, filepath, key, final_folder, filename))

        if auto_download and not self.download_queue.empty():
            print(
                f"\n[HF Downloader] Starting {self.download_queue.qsize()} missing download(s) -> {primary_models_dir} "
                f"({max_concurrent_downloads} concurrent)"
            )
            self.interrupt_flag.clear()
            self.download_threads.clear()

            queue_thread = threading.Thread(
                target=self.download_queue_manager,
                args=(
                    max_concurrent_downloads,
                    enable_notifications,
                    max_download_speed_mbps,
                    enable_resume,
                    validate_files,
                    effective_token,
                ),
            )
            queue_thread.daemon = True
            queue_thread.start()

            last_progress_time = time.time()
            while queue_thread.is_alive():
                if self.check_interrupt():
                    self.interrupt_downloads()
                    break
                now = time.time()
                if now - last_progress_time >= 5.0:
                    progress_str = self.get_live_progress()
                    if progress_str:
                        print(f"\n{progress_str}")
                    last_progress_time = now
                time.sleep(0.5)

            queue_thread.join(timeout=2.0)

            for key, status_info in self.download_status.items():
                line_num = int(key.split("_")[1])
                _, folder, filename, _ = self.parse_download_line(lines[line_num])
                final_folder = self.get_organized_folder(folder, filename, auto_organize)
                st = status_info.get("status")
                if st == "completed":
                    size_str = self.format_size(status_info.get("size", 0))
                    results.append(f"✓ {filename}: Downloaded successfully to {final_folder}/ ({size_str})")
                elif st == "interrupted":
                    results.append(f"⏸ {filename}: Download interrupted by user")
                elif st == "error":
                    results.append(f"✗ {filename}: Download failed - {status_info.get('error', 'Unknown error')}")

        self.save_history()

        total_files = len(lines)
        successful = len([r for r in results if r.startswith("✓") and "Downloaded successfully" in r])
        failed = len([r for r in results if r.startswith("✗")])
        interrupted = len([r for r in results if "interrupted" in r])
        skipped = len([r for r in results if "Already exists" in r])

        if auto_download and successful > 0:
            self.send_notification(
                "Downloads Complete",
                f"Downloaded {successful}/{total_files} missing file(s) ({skipped} skipped)",
                enable_notifications,
            )

        summary = (
            f"=== DOWNLOAD REPORT (Smart Multi-Location Mode) ===\n"
            f"Total files: {total_files}\n"
            f"Successful downloads: {successful}\n"
            f"Skipped (already on disk): {skipped}\n"
            f"Interrupted: {interrupted}\n"
            f"Failed: {failed}\n"
            f"Target destination: {primary_models_dir}\n\n"
            f"Details:\n" + "\n".join(results)
        )
        return (summary, self.get_download_history_summary())

    cls.download_file_worker = smart_download_file_worker
    cls.download_models = smart_download_models
    cls._lab_smart_patched = True
    return True


def _try_apply_patch() -> bool:
    global _PATCHED
    with _PATCH_LOCK:
        if _PATCHED:
            return True
        try:
            import nodes

            target_cls = nodes.NODE_CLASS_MAPPINGS.get("HuggingFaceDownloader")
            if target_cls is not None:
                patch_huggingface_downloader(target_cls)
                _PATCHED = True
                print(
                    "[ComfyUI-Lab SmartDownloader] Enhanced HuggingFaceDownloader with multi-location skip "
                    "(extra_model_paths.yaml + LabCenter libraries)."
                )
                return True
        except Exception as exc:
            logging.warning(f"[ComfyUI-Lab SmartDownloader] Patch check skipped: {exc}")
        return False


# 1. Immediate patch if ComfyUI-Studio-nodes loaded earlier (standard alphabetical order)
if not _try_apply_patch():
    # 2. Load-order-independent fallback: hook ComfyUI's already-loaded PromptServer
    try:
        import sys

        comfy_server = sys.modules.get("server")

        def _on_prompt_hook(json_data):
            _try_apply_patch()
            return json_data

        if comfy_server and hasattr(comfy_server, "PromptServer") and getattr(comfy_server.PromptServer, "instance", None):
            comfy_server.PromptServer.instance.add_on_prompt_handler(_on_prompt_hook)
    except Exception:
        pass
