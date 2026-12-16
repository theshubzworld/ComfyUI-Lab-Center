import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

MODEL_EXTS = (".safetensors", ".gguf", ".ckpt", ".pth", ".pt", ".bin", ".onnx", ".sft")
MODEL_REGEX = re.compile(r"([\w\-\./\\]+\.(?:safetensors|gguf|ckpt|pth|pt|bin|onnx))", re.IGNORECASE)


def _guess_folder_for_filename(filename: str) -> str:
    low = filename.lower()
    if "lora" in low:
        return "loras"
    if "vae" in low:
        return "vae"
    if "clip_vision" in low or "sigclip" in low:
        return "clip_vision"
    if any(k in low for k in ("t5xxl", "umt5", "clip_l", "clip_g", "qwen", "llama", "gemma")) and "edit" not in low:
        return "text_encoders"
    if "controlnet" in low:
        return "controlnet"
    if any(k in low for k in ("upscal", "esrgan", "4x", "ultrasharp", "remacri")):
        return "upscale_models"
    if any(k in low for k in ("yolo", "bbox", "face", "insight")):
        return "ultralytics/bbox"
    if any(k in low for k in ("flux", "wan", "ltx", "hunyuan", "qwen", "krea", "klein", "hidream", "z_image", "z-image")):
        return "diffusion_models"
    return "checkpoints"


def search_huggingface_for_file(filename: str, hf_token: str = "", max_results: int = 8) -> Dict[str, Any]:
    """Search Hugging Face Hub for live repositories hosting a specific model filename."""
    clean_name = os.path.basename(filename.strip().replace("\\", "/"))
    if not clean_name:
        return {"success": False, "error": "Filename is required", "results": []}

    stem = os.path.splitext(clean_name)[0]
    target_lower = clean_name.lower()

    # Build progressively broader search queries from the filename stem
    tokens = [t for t in re.split(r"[\-_.\s]+", stem) if len(t) >= 2]
    queries = [stem]
    if len(tokens) >= 2:
        queries.append(" ".join(tokens[:3]))
    if len(tokens) >= 1 and tokens[0] not in queries:
        queries.append(tokens[0])

    headers = {"User-Agent": "Mozilla/5.0 ComfyUILabCenter/3.6"}
    if hf_token:
        headers["Authorization"] = f"Bearer {hf_token.strip()}"

    candidate_repos: List[Dict[str, Any]] = []
    seen_repos = set()

    for q in queries:
        if len(candidate_repos) >= 14:
            break
        try:
            url = f"https://huggingface.co/api/models?search={urllib.parse.quote(q)}&limit=10&sort=downloads&direction=-1"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=6) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            for item in data:
                repo_id = item.get("id") or item.get("modelId")
                if repo_id and repo_id not in seen_repos:
                    seen_repos.add(repo_id)
                    candidate_repos.append({
                        "repo_id": repo_id,
                        "downloads": item.get("downloads", 0),
                        "gated": bool(item.get("gated", False)),
                    })
        except Exception:
            continue

    def _inspect_repo(repo_info: Dict[str, Any]) -> List[Dict[str, Any]]:
        repo_id = repo_info["repo_id"]
        hits = []
        try:
            tree_url = f"https://huggingface.co/api/models/{urllib.parse.quote(repo_id)}?blobs=false"
            req = urllib.request.Request(tree_url, headers=headers)
            with urllib.request.urlopen(req, timeout=5) as resp:
                info = json.loads(resp.read().decode("utf-8", errors="ignore"))
            siblings = info.get("siblings") or []
            for sib in siblings:
                rfn = sib.get("rfilename", "")
                base = os.path.basename(rfn).lower()
                if not base.endswith(MODEL_EXTS):
                    continue
                exact = base == target_lower
                partial = (not exact) and (stem.lower() in base or (len(tokens) >= 2 and all(t.lower() in base for t in tokens[:2])))
                if exact or partial:
                    hits.append({
                        "repo_id": repo_id,
                        "rfilename": rfn,
                        "filename": os.path.basename(rfn),
                        "exact_match": exact,
                        "downloads": repo_info.get("downloads", 0),
                        "gated": repo_info.get("gated", False),
                        "url": f"https://huggingface.co/{repo_id}/resolve/main/{urllib.parse.quote(rfn, safe='/')}",
                        "suggested_folder": _guess_folder_for_filename(os.path.basename(rfn)),
                    })
        except Exception:
            pass
        return hits

    matches: List[Dict[str, Any]] = []
    if candidate_repos:
        with ThreadPoolExecutor(max_workers=8) as ex:
            for repo_hits in ex.map(_inspect_repo, candidate_repos[:14]):
                matches.extend(repo_hits)

    matches.sort(key=lambda x: (0 if x["exact_match"] else 1, -x["downloads"]))
    return {
        "success": True,
        "query": clean_name,
        "results": matches[:max_results],
    }


def find_disk_duplicates(locations: List[Dict[str, Any]], min_size_mb: float = 1.0) -> Dict[str, Any]:
    """Scan all Target Locations for duplicate model files (identical filename + identical byte size)."""
    min_bytes = int(min_size_mb * 1024 * 1024)
    by_sig = defaultdict(list)
    seen_realpaths = set()

    for loc in locations:
        base = loc.get("path", "")
        if not base or not os.path.isdir(base):
            continue
        loc_name = loc.get("name") or os.path.basename(base)
        for root, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for fname in files:
                if not fname.lower().endswith(MODEL_EXTS):
                    continue
                full = os.path.join(root, fname)
                real = os.path.normcase(os.path.realpath(full))
                if real in seen_realpaths:
                    continue
                seen_realpaths.add(real)
                try:
                    sz = os.path.getsize(full)
                except OSError:
                    continue
                if sz < min_bytes:
                    continue
                by_sig[(fname.lower(), sz)].append({
                    "path": full,
                    "location_name": loc_name,
                    "is_primary": bool(loc.get("is_primary", False)),
                    "size_bytes": sz,
                })

    groups = []
    total_wasted = 0
    for (fn_low, sz), entries in by_sig.items():
        if len(entries) < 2:
            continue
        entries.sort(key=lambda e: (0 if e["is_primary"] else 1, len(e["path"])))
        wasted = sz * (len(entries) - 1)
        total_wasted += wasted
        groups.append({
            "filename": os.path.basename(entries[0]["path"]),
            "size_bytes": sz,
            "size_mb": round(sz / (1024 * 1024), 1),
            "count": len(entries),
            "wasted_bytes": wasted,
            "wasted_gb": round(wasted / (1024 ** 3), 2),
            "files": entries,
        })

    groups.sort(key=lambda g: g["wasted_bytes"], reverse=True)
    return {
        "success": True,
        "group_count": len(groups),
        "total_wasted_bytes": total_wasted,
        "total_wasted_gb": round(total_wasted / (1024 ** 3), 2),
        "groups": groups,
    }


def delete_duplicate_file(file_path: str, locations: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Safely delete a duplicate model file only if it resides inside a configured Target Location."""
    target = os.path.abspath(file_path)
    if not os.path.isfile(target) or not target.lower().endswith(MODEL_EXTS):
        return {"success": False, "error": "Invalid or missing model file."}

    allowed = False
    for loc in locations:
        base = loc.get("path", "")
        if not base or not os.path.isdir(base):
            continue
        try:
            if os.path.commonpath([os.path.abspath(base), target]) == os.path.abspath(base):
                allowed = True
                break
        except ValueError:
            continue

    if not allowed:
        return {"success": False, "error": "Refused: file is outside configured Target Locations."}

    sz = os.path.getsize(target)
    os.remove(target)
    return {"success": True, "deleted": target, "freed_mb": round(sz / (1024 * 1024), 1)}


def scan_workflow_json_models(
    json_text: str,
    catalog_models: List[Dict[str, Any]],
    locations_mgr: Any,
) -> Dict[str, Any]:
    """Extract all referenced model files from a ComfyUI workflow JSON and check local readiness."""
    try:
        data = json.loads(json_text)
    except Exception as e:
        return {"success": False, "error": f"Invalid JSON file: {e}"}

    raw_text = json.dumps(data)
    found_names: Dict[str, str] = {}
    for m in MODEL_REGEX.finditer(raw_text):
        fname = os.path.basename(m.group(1).replace("\\", "/"))
        if fname and len(fname) >= 5:
            found_names.setdefault(fname.lower(), fname)

    catalog_by_fn = {m["filename"].lower(): m for m in catalog_models}

    ready = []
    in_catalog = []
    unknown = []

    for fn_low, fname in sorted(found_names.items()):
        cat_m = catalog_by_fn.get(fn_low)
        folder = cat_m["folder"] if cat_m else _guess_folder_for_filename(fname)
        exp_sz = cat_m.get("size_bytes", 0) if cat_m else 0
        scan = locations_mgr.scan_model(folder, fname, exp_sz)

        if scan.get("status") in ("downloaded", "found_secondary"):
            ready.append({
                "filename": fname,
                "folder": folder,
                "location_name": scan.get("location_name", "Local"),
                "key": cat_m["key"] if cat_m else "",
            })
        elif cat_m:
            in_catalog.append({
                "filename": fname,
                "folder": cat_m["folder"],
                "key": cat_m["key"],
                "url": cat_m["url"],
                "size_gb": round(cat_m.get("size_bytes", 0) / (1024 ** 3), 2),
            })
        else:
            unknown.append({
                "filename": fname,
                "suggested_folder": folder,
            })

    return {
        "success": True,
        "total_found": len(found_names),
        "ready": ready,
        "in_catalog": in_catalog,
        "unknown": unknown,
    }


def check_model_links(models: List[Dict[str, Any]], hf_token: str = "") -> Dict[str, Any]:
    """Fast parallel HEAD link check for selected models."""
    headers = {"User-Agent": "Mozilla/5.0 ComfyUILabCenter/3.6"}
    if hf_token:
        headers["Authorization"] = f"Bearer {hf_token.strip()}"

    def _probe(m: Dict[str, Any]):
        url = m.get("url", "")
        key = m.get("key", "")
        h = dict(headers)
        if "huggingface.co" not in url and "hf-mirror.com" not in url:
            h.pop("Authorization", None)
        try:
            req = urllib.request.Request(url, method="HEAD", headers=h)
            with urllib.request.urlopen(req, timeout=6) as resp:
                ct = (resp.headers.get("Content-Type") or "").lower()
                if "text/html" in ct:
                    return key, {"status": "html_error", "code": resp.getcode()}
                return key, {"status": "ok", "code": resp.getcode()}
        except urllib.error.HTTPError as he:
            if he.code in (401, 403):
                return key, {"status": "auth_required", "code": he.code}
            if he.code == 404:
                return key, {"status": "not_found", "code": 404}
            return key, {"status": "error", "code": he.code}
        except Exception as e:
            return key, {"status": "error", "message": str(e)}

    results = {}
    with ThreadPoolExecutor(max_workers=12) as ex:
        for k, res in ex.map(_probe, models[:50]):
            results[k] = res
    return {"success": True, "results": results}
