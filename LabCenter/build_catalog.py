import json
import os
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from lab_ops import detect_lab_version, find_comfy_dir, find_lab_root, find_models_manifest_dirs, resolve_user_data_file

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_CATALOG = resolve_user_data_file("catalog.json", BASE_DIR)
LOCAL_MODELS_TXT = os.path.join(BASE_DIR, "models.txt")


def load_hf_token() -> str:
    token = os.environ.get("HF_TOKEN", "").strip()
    if token:
        return token
    token_file = resolve_user_data_file("hf_token.txt", BASE_DIR)
    if os.path.exists(token_file):
        try:
            with open(token_file, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        return line
        except Exception:
            pass
    return ""


def clean_url(url: str) -> str:
    url = url.strip()
    if "huggingface.co" in url and "/blob/" in url:
        url = url.replace("/blob/", "/resolve/")
    if url.startswith("Image_ComfyUI/"):
        url = "https://huggingface.co/Comfy-Org/Qwen-" + url
    if not url.startswith("http://") and not url.startswith("https://"):
        url = "https://" + url.lstrip("/")
    return url


def clean_entry(line: str):
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    parts = line.split()
    if len(parts) < 2:
        return None
    url = clean_url(parts[0])
    if not (url.startswith("http://") or url.startswith("https://")):
        return None
    folder = parts[1]
    fname = parts[2] if len(parts) > 2 else ""

    if folder == "models/vae/wan_2.1_vae.safetensors":
        folder = "vae"
        fname = "wan_2.1_vae.safetensors"

    if not fname:
        fname = os.path.basename(url.split("?")[0])

    return url, folder, fname


def categorize_folder(folder: str) -> str:
    f = folder.lower().strip()
    if f == "checkpoints":
        return "Checkpoints"
    if f in ["diffusion_models", "unet"]:
        return "Diffusion & UNet"
    if f.startswith("loras") or f == "lora":
        return "LoRAs"
    if "vae" in f:
        return "VAEs"
    if f in ["clip", "clip_vision", "text_encoders"] or f.startswith("text_encoders"):
        return "Text Encoders & CLIP"
    if f == "controlnet":
        return "ControlNets"
    if f in ["ipadapter", "pulid"]:
        return "IP-Adapters & FaceID"
    if f in ["upscale_models", "latent_upscale_models"]:
        return "Upscalers"
    if f in ["detection", "insightface", "ultralytics/bbox"] or f.startswith("insightface"):
        return "Face & Detection"
    if f in ["animatediff_models", "animatediff_motion_lora"]:
        return "AnimateDiff"
    if f in ["mmaudio"]:
        return "Audio"
    if f in ["wan"]:
        return "Wan Video"
    return "Other Models"


def get_remote_size(url: str, hf_token: str = "") -> Optional[int]:
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ComfyUILabCenter/1.0"}
    if hf_token and ("huggingface.co" in url or "hf-mirror.com" in url):
        headers["Authorization"] = f"Bearer {hf_token}"
    try:
        req = urllib.request.Request(url, method="HEAD", headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            cl = resp.headers.get("Content-Length")
            if cl:
                return int(cl)
    except Exception:
        pass
    try:
        h = headers.copy()
        h["Range"] = "bytes=0-0"
        req = urllib.request.Request(url, headers=h)
        with urllib.request.urlopen(req, timeout=5) as resp:
            cr = resp.headers.get("Content-Range")
            if cr and "/" in cr:
                return int(cr.split("/")[-1])
    except Exception:
        pass
    return None


def get_latest_manifest_mtime(lab_root: str) -> float:
    latest = 0.0
    m_info = find_models_manifest_dirs(lab_root)
    all_models = m_info["all_models_txt"]
    if all_models and os.path.isfile(all_models):
        latest = max(latest, os.path.getmtime(all_models))
    wf_dir = m_info["by_workflow_dir"]
    if wf_dir and os.path.isdir(wf_dir):
        latest = max(latest, os.path.getmtime(wf_dir))
        for entry in os.scandir(wf_dir):
            if entry.is_dir():
                m_txt = os.path.join(entry.path, "models.txt")
                if os.path.isfile(m_txt):
                    latest = max(latest, os.path.getmtime(m_txt))
    return latest


def needs_rebuild(lab_root: str) -> bool:
    if not os.path.isfile(OUTPUT_CATALOG):
        return True
    try:
        with open(OUTPUT_CATALOG, "r", encoding="utf-8") as f:
            cat = json.load(f)
        if os.path.abspath(cat.get("lab_root", "")) != os.path.abspath(lab_root):
            return True
        cat_mtime = os.path.getmtime(OUTPUT_CATALOG)
        if get_latest_manifest_mtime(lab_root) > cat_mtime + 1.0:
            return True
    except Exception:
        return True
    return False


def _folder_cleanliness_score(folder: str):
    """Lower score = cleaner canonical folder path (avoids duplicated segments like loras/FLUX/FLUX)."""
    parts = [p.lower() for p in folder.replace("\\", "/").strip("/").split("/") if p]
    has_dup_segment = len(parts) != len(set(parts))
    return (1 if has_dup_segment else 0, len(parts), len(folder))


def build(lab_root: Optional[str] = None, probe_remote: bool = False):
    lab_root = os.path.abspath(lab_root or find_lab_root(BASE_DIR))
    m_info = find_models_manifest_dirs(lab_root)
    all_models_path = m_info["all_models_txt"] or ""
    wf_dir_path = m_info["by_workflow_dir"] or ""
    hf_token = load_hf_token()

    workflows = {}
    # Deduplicate by filename.lower() so identical models listed in loras/ vs loras/FLUX/ vs loras/FLUX/FLUX/
    # only appear once in All Models while still linked to every workflow that uses them.
    by_filename = {}
    model_to_workflows = defaultdict(set)

    def _register_entry(url: str, folder: str, fname: str, wf_name: Optional[str] = None):
        fn_key = fname.lower()
        clean_folder = folder.replace("\\", "/").strip("/")
        if wf_name:
            model_to_workflows[fn_key].add(wf_name)
        existing = by_filename.get(fn_key)
        if existing is None:
            by_filename[fn_key] = {
                "url": url,
                "folder": clean_folder,
                "filename": fname,
            }
        else:
            if _folder_cleanliness_score(clean_folder) < _folder_cleanliness_score(existing["folder"]):
                existing["folder"] = clean_folder
                if url:
                    existing["url"] = url

    if wf_dir_path and os.path.isdir(wf_dir_path):
        for wf_name in sorted(os.listdir(wf_dir_path)):
            wf_path = os.path.join(wf_dir_path, wf_name)
            if not os.path.isdir(wf_path):
                continue
            manifest_file = os.path.join(wf_path, "models.txt")
            if not os.path.isfile(manifest_file):
                continue

            wf_fn_keys = []
            seen_in_wf = set()
            with open(manifest_file, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    entry = clean_entry(line)
                    if entry:
                        url, folder, fname = entry
                        _register_entry(url, folder, fname, wf_name=wf_name)
                        fn_key = fname.lower()
                        if fn_key not in seen_in_wf:
                            seen_in_wf.add(fn_key)
                            wf_fn_keys.append(fn_key)

            json_files = [f for f in os.listdir(wf_path) if f.lower().endswith(".json")]
            workflows[wf_name] = {
                "name": wf_name,
                "json_file": json_files[0] if json_files else "",
                "fn_keys": wf_fn_keys,
                "model_keys": [],
            }

    # Also scan any models.txt shipped inside cloud-installed workflow packs (user/default/workflows/Shubz-Lab/)
    managed_wf_root = os.path.join(find_comfy_dir(lab_root), "user", "default", "workflows", "Shubz-Lab")
    if os.path.isdir(managed_wf_root):
        for root, dirs, files in os.walk(managed_wf_root):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d != "_backups"]
            if "models.txt" not in files:
                continue
            pack_name = os.path.relpath(root, managed_wf_root).replace("\\", "/")
            if pack_name == ".":
                pack_name = "Shubz-Lab Pack"
            manifest_file = os.path.join(root, "models.txt")
            wf_fn_keys = []
            seen_in_wf = set()
            with open(manifest_file, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    entry = clean_entry(line)
                    if entry:
                        url, folder, fname = entry
                        _register_entry(url, folder, fname, wf_name=pack_name)
                        fn_key = fname.lower()
                        if fn_key not in seen_in_wf:
                            seen_in_wf.add(fn_key)
                            wf_fn_keys.append(fn_key)
            if wf_fn_keys and pack_name not in workflows:
                json_files = [f for f in files if f.lower().endswith(".json")]
                workflows[pack_name] = {
                    "name": pack_name,
                    "json_file": json_files[0] if json_files else "",
                    "fn_keys": wf_fn_keys,
                    "model_keys": [],
                }

    for manifest_path in (LOCAL_MODELS_TXT, all_models_path):
        if manifest_path and os.path.isfile(manifest_path):
            with open(manifest_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    entry = clean_entry(line)
                    if entry:
                        url, folder, fname = entry
                        _register_entry(url, folder, fname, wf_name=None)

    models_dict = {}
    fn_to_canonical_key = {}
    for fn_key, info in by_filename.items():
        canonical_key = f"{info['folder']}/{info['filename']}".lower()
        fn_to_canonical_key[fn_key] = canonical_key
        models_dict[canonical_key] = {
            "key": canonical_key,
            "url": info["url"],
            "folder": info["folder"],
            "filename": info["filename"],
            "category": categorize_folder(info["folder"]),
            "workflows": sorted(list(model_to_workflows.get(fn_key, []))),
            "size_bytes": 0,
        }

    for wf in workflows.values():
        wf["model_keys"] = [fn_to_canonical_key[fk] for fk in wf.pop("fn_keys") if fk in fn_to_canonical_key]

    # Index sizes from local ComfyUI models directory
    disk_sizes = {}
    local_models_dir = os.path.join(find_comfy_dir(lab_root), "models")
    if os.path.isdir(local_models_dir):
        for root, _, files in os.walk(local_models_dir):
            for fname in files:
                try:
                    sz = os.path.getsize(os.path.join(root, fname))
                    if sz > 1024 * 1024:
                        disk_sizes[fname.lower()] = sz
                except Exception:
                    pass

    for item in models_dict.values():
        fn = item["filename"].lower()
        if fn in disk_sizes:
            item["size_bytes"] = disk_sizes[fn]

    # Reuse cached sizes if available
    if os.path.isfile(OUTPUT_CATALOG):
        try:
            with open(OUTPUT_CATALOG, "r", encoding="utf-8") as f:
                old_cat = json.load(f)
            for old_m in old_cat.get("models", []):
                k = old_m.get("key")
                if k in models_dict and models_dict[k]["size_bytes"] == 0 and old_m.get("size_bytes", 0) > 0:
                    if not old_m.get("is_estimated"):
                        models_dict[k]["size_bytes"] = old_m["size_bytes"]
        except Exception:
            pass

    if probe_remote:
        missing = [(k, m["url"]) for k, m in models_dict.items() if m["size_bytes"] == 0]
        if missing:
            with ThreadPoolExecutor(max_workers=20) as executor:
                for k, sz in executor.map(lambda it: (it[0], get_remote_size(it[1], hf_token)), missing):
                    if sz:
                        models_dict[k]["size_bytes"] = sz

    default_estimates = {
        "Checkpoints": 4 * 1024 ** 3,
        "Diffusion & UNet": 12 * 1024 ** 3,
        "LoRAs": 250 * 1024 ** 2,
        "VAEs": 335 * 1024 ** 2,
        "Text Encoders & CLIP": 4 * 1024 ** 3,
        "ControlNets": 1400 * 1024 ** 2,
        "IP-Adapters & FaceID": 800 * 1024 ** 2,
        "Upscalers": 65 * 1024 ** 2,
        "Face & Detection": 200 * 1024 ** 2,
        "AnimateDiff": 1800 * 1024 ** 2,
        "Audio": 1200 * 1024 ** 2,
        "Wan Video": 14 * 1024 ** 3,
        "Other Models": 500 * 1024 ** 2,
    }

    probed_count = 0
    estimated_count = 0
    total_catalog_bytes = 0
    for item in models_dict.values():
        if item["size_bytes"] > 0:
            probed_count += 1
        else:
            item["size_bytes"] = default_estimates.get(item["category"], 1024 ** 3)
            item["is_estimated"] = True
            estimated_count += 1
        total_catalog_bytes += item["size_bytes"]

    for wf in workflows.values():
        wf["size_bytes"] = sum(models_dict[mk]["size_bytes"] for mk in wf["model_keys"] if mk in models_dict)
        wf["model_count"] = len(wf["model_keys"])

    categories_summary = defaultdict(lambda: {"count": 0, "size_bytes": 0})
    for m in models_dict.values():
        categories_summary[m["category"]]["count"] += 1
        categories_summary[m["category"]]["size_bytes"] += m["size_bytes"]

    catalog = {
        "lab_root": lab_root,
        "version": detect_lab_version(lab_root),
        "total_models": len(models_dict),
        "total_workflows": len(workflows),
        "total_size_bytes": total_catalog_bytes,
        "total_size_gb": round(total_catalog_bytes / (1024 ** 3), 2),
        "probed_count": probed_count,
        "estimated_count": estimated_count,
        "categories": dict(categories_summary),
        "workflows": list(workflows.values()),
        "models": list(models_dict.values()),
    }

    tmp_catalog = f"{OUTPUT_CATALOG}.tmp.{os.getpid()}"
    with open(tmp_catalog, "w", encoding="utf-8") as f:
        json.dump(catalog, f, indent=2)
    os.replace(tmp_catalog, OUTPUT_CATALOG)

    return catalog


if __name__ == "__main__":
    build(probe_remote=True)
