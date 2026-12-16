import contextlib
import ctypes
import os
import json
import re
import shutil
import string
import threading
import time
from typing import List, Dict, Any, Optional, Tuple

import lab_ops

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOCATIONS_FILE = lab_ops.resolve_user_data_file("locations.json", BASE_DIR)

MODEL_EXTENSIONS = (
    ".safetensors", ".bin", ".pth", ".pt", ".onnx", ".sft", ".engine", ".ckpt", ".gguf"
)


def _list_mounted_drives() -> List[str]:
    """Enumerate all mounted drive roots cleanly (Windows logical drives + Unix fallback)."""
    try:
        if os.name == "nt":
            bitmask = ctypes.windll.kernel32.GetLogicalDrives()
            drives = [f"{ch}:\\" for idx, ch in enumerate(string.ascii_uppercase) if bitmask & (1 << idx)]
            if drives:
                return drives
    except Exception:
        pass
    return [d for d in ("C:\\", "D:\\", "E:\\", "/") if os.path.exists(d)]

def get_drive_space(path: str) -> Dict[str, Any]:
    try:
        drive = os.path.splitdrive(os.path.abspath(path))[0]
        if not drive:
            drive = "C:"
        drive_path = drive + "\\"
        total, used, free = shutil.disk_usage(drive_path)
        return {
            "drive": drive,
            "total_gb": round(total / (1024**3), 1),
            "used_gb": round(used / (1024**3), 1),
            "free_gb": round(free / (1024**3), 1),
            "free_bytes": free
        }
    except Exception:
        return {
            "drive": "Unknown",
            "total_gb": 0,
            "used_gb": 0,
            "free_gb": 0,
            "free_bytes": 0
        }

GENERIC_PATH_PARTS = {"models", "comfyui", "app", "comfyui_windows_portable"}


def _smart_location_name(path: str) -> str:
    """Derive a clean, human-readable label like 'ComfyUI v362' or 'ComfyUIEXE'."""
    parts = [p for p in os.path.abspath(path).replace("\\", "/").split("/") if p and not p.endswith(":")]
    for part in reversed(parts):
        if part.lower() not in GENERIC_PATH_PARTS:
            return part
    return parts[-1] if parts else "Custom Models"


class LocationsManager:
    def __init__(self, default_path: str, async_index: bool = False):
        self.default_path = os.path.abspath(default_path)
        self.locations: List[Dict[str, Any]] = []
        self.search_all_locations = True
        self._file_mtime: float = 0.0
        self._lock = threading.RLock()

        # Folder-aware filename index: { loc_id: { filename_lower: [(rel_folder_lower, full_path, size_bytes), ...] } }
        self._indexes: Dict[str, Dict[str, Any]] = {}
        self._stats: Dict[str, Dict[str, Any]] = {}

        self.load()
        if async_index:
            threading.Thread(target=self.rebuild_all_indexes, daemon=True).start()
        else:
            self.rebuild_all_indexes()

    def _get_lock(self):
        return getattr(self, "_lock", None) or contextlib.nullcontext()

    def _sync_from_disk_if_changed(self):
        try:
            if os.path.exists(LOCATIONS_FILE):
                mtime = os.path.getmtime(LOCATIONS_FILE)
                if mtime > self._file_mtime + 0.01:
                    self.load()
                    self.rebuild_all_indexes()
        except Exception:
            pass

    def load(self):
        if os.path.exists(LOCATIONS_FILE):
            try:
                with open(LOCATIONS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.locations = data.get("locations", [])
                    self.search_all_locations = data.get("search_all_locations", True)
            except Exception:
                self.locations = []

        # Client PC Portability Filter:
        # 1. Update or create 'loc-default' to point to self.default_path (the current machine's ComfyUI installation)
        default_loc = next((l for l in self.locations if l.get("id") == "loc-default"), None)
        if default_loc is None:
            default_loc = {
                "id": "loc-default",
                "name": "ComfyUI Models (Primary Target)",
                "path": self.default_path,
                "is_primary": True,
                "scan_enabled": True
            }
            self.locations.insert(0, default_loc)
        else:
            # loc-default always tracks the local installation's ComfyUI models folder
            default_loc["path"] = self.default_path

        # 2. Filter secondary locations: keep only those that exist on this PC
        valid_locations = []
        for loc in self.locations:
            if loc.get("id") == "loc-default":
                valid_locations.append(loc)
            elif os.path.exists(loc.get("path", "")):
                valid_locations.append(loc)

        self.locations = valid_locations

        # Ensure primary exists and defaults are set
        has_primary = False
        for loc in self.locations:
            if "scan_enabled" not in loc:
                loc["scan_enabled"] = True
            if loc.get("is_primary"):
                if not has_primary:
                    has_primary = True
                else:
                    loc["is_primary"] = False
        if not has_primary and self.locations:
            self.locations[0]["is_primary"] = True
        self.save()

    def save(self):
        data = {
            "search_all_locations": self.search_all_locations,
            "locations": self.locations
        }
        try:
            os.makedirs(os.path.dirname(os.path.abspath(LOCATIONS_FILE)), exist_ok=True)
            tmp_path = f"{LOCATIONS_FILE}.tmp.{os.getpid()}.{threading.get_ident()}"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp_path, LOCATIONS_FILE)
            self._file_mtime = os.path.getmtime(LOCATIONS_FILE)
        except Exception as e:
            print(f"[WARN] Failed to save locations: {e}")

    def build_location_index(self, loc_id: str) -> Dict[str, Any]:
        """Scans a location directory and indexes all model files with subfolder awareness."""
        loc = next((l for l in self.locations if l.get("id") == loc_id), None)
        if not loc:
            return {}

        base_path = loc.get("path")
        if not base_path or not os.path.exists(base_path):
            with self._get_lock():
                self._indexes[loc_id] = {}
            return {}

        index: Dict[str, List[Tuple[str, str, int]]] = {}

        # If the path points to ComfyUI root and has models/ subfolder, search models/ cleanly too
        search_paths = [base_path]
        models_sub = os.path.join(base_path, "models")
        if os.path.isdir(models_sub) and os.path.normcase(models_sub) != os.path.normcase(base_path):
            search_paths = [models_sub]

        for sp in search_paths:
            try:
                for root, _dirs, files in os.walk(sp):
                    rel = os.path.relpath(root, sp).replace("\\", "/").lower()
                    rel = "" if rel == "." else rel
                    for file in files:
                        lower_name = file.lower()
                        if lower_name.endswith(MODEL_EXTENSIONS):
                            full_path = os.path.join(root, file)
                            try:
                                sz = os.path.getsize(full_path)
                                index.setdefault(lower_name, []).append((rel, full_path, sz))
                            except OSError:
                                pass
            except Exception as e:
                print(f"[WARN] Error scanning location {base_path}: {e}")

        with self._get_lock():
            self._indexes[loc_id] = index
        return index

    @staticmethod
    def _pick_indexed_match(entry: Any, expected_folder: str) -> Optional[Tuple[str, int]]:
        if not entry:
            return None
        if isinstance(entry, tuple) and len(entry) == 2:
            return entry
        if isinstance(entry, list):
            fld = (expected_folder or "").strip().replace("\\", "/").strip("/").lower()
            if fld:
                for rel, full_path, sz in entry:
                    if rel == fld or rel.startswith(fld + "/") or ("/" + fld + "/") in ("/" + rel + "/"):
                        return full_path, sz
            _rel, full_path, sz = entry[0]
            return full_path, sz
        return None

    def rebuild_all_indexes(self):
        """Rebuilds file indexes for all target locations."""
        for loc in self.locations:
            loc_id = loc.get("id", loc.get("path"))
            self.build_location_index(loc_id)

    def get_locations(self) -> List[Dict[str, Any]]:
        result = []
        for loc in self.locations:
            loc_id = loc.get("id", loc.get("path"))
            space = get_drive_space(loc["path"])
            exists = os.path.exists(loc["path"])
            stats = self._stats.get(loc_id, {"models_found": 0, "bytes_found": 0, "gb_found": 0.0})
            
            result.append({
                "id": loc_id,
                "name": loc.get("name", os.path.basename(loc["path"]) or loc["path"]),
                "path": loc["path"],
                "is_primary": loc.get("is_primary", False),
                "scan_enabled": loc.get("scan_enabled", True),
                "exists": exists,
                "disk": space,
                "models_found": stats.get("models_found", 0),
                "bytes_found": stats.get("bytes_found", 0),
                "gb_found": stats.get("gb_found", 0.0),
                "total_files_indexed": len(self._indexes.get(loc_id, {}))
            })
        return result

    def get_primary(self) -> Dict[str, Any]:
        for loc in self.locations:
            if loc.get("is_primary"):
                return loc
        return self.locations[0] if self.locations else {
            "id": "loc-default",
            "name": "ComfyUI Models (Primary Target)",
            "path": self.default_path,
            "is_primary": True,
            "scan_enabled": True
        }

    def set_primary(self, loc_id_or_path: str) -> bool:
        self._sync_from_disk_if_changed()
        found = False
        for loc in self.locations:
            if loc.get("id") == loc_id_or_path or os.path.normpath(loc.get("path")) == os.path.normpath(loc_id_or_path):
                loc["is_primary"] = True
                found = True
            else:
                loc["is_primary"] = False
        if found:
            self.save()
        return found

    def toggle_scan(self, loc_id_or_path: str, enabled: bool) -> bool:
        self._sync_from_disk_if_changed()
        found = False
        for loc in self.locations:
            if loc.get("id") == loc_id_or_path or os.path.normpath(loc.get("path")) == os.path.normpath(loc_id_or_path):
                loc["scan_enabled"] = enabled
                found = True
                break
        if found:
            self.save()
        return found

    def add_location(self, path: str, name: Optional[str] = None, is_primary: bool = False, scan_enabled: bool = True) -> Dict[str, Any]:
        self._sync_from_disk_if_changed()
        norm_path = os.path.abspath(path.strip())

        # If user picked a ComfyUI/Lab root folder instead of its models/ folder, auto-resolve to models/
        if os.path.basename(norm_path).lower() != "models":
            for candidate in (
                os.path.join(norm_path, "models"),
                os.path.join(norm_path, "App", "ComfyUI", "models"),
                os.path.join(norm_path, "ComfyUI", "models"),
            ):
                if os.path.isdir(candidate):
                    norm_path = os.path.abspath(candidate)
                    break

        # Check if already exists
        for loc in self.locations:
            if os.path.normcase(os.path.normpath(loc["path"])) == os.path.normcase(os.path.normpath(norm_path)):
                if name:
                    loc["name"] = name
                loc["scan_enabled"] = scan_enabled
                if is_primary:
                    self.set_primary(loc["path"])
                else:
                    self.save()
                self.build_location_index(loc["id"])
                return loc

        loc_name = name.strip() if name and name.strip() else _smart_location_name(norm_path)
        new_id = f"loc-{len(self.locations) + 1}-{int(time.time())}"

        new_loc = {
            "id": new_id,
            "name": loc_name,
            "path": norm_path,
            "is_primary": is_primary,
            "scan_enabled": scan_enabled
        }

        if is_primary:
            for l in self.locations:
                l["is_primary"] = False

        self.locations.append(new_loc)
        self.save()
        
        # Build index for the newly added location
        self.build_location_index(new_id)
        return new_loc

    def remove_location(self, loc_id_or_path: str) -> bool:
        self._sync_from_disk_if_changed()
        if len(self.locations) <= 1:
            return False  # Do not allow removing the only location

        new_list = []
        removed = False
        was_primary = False
        removed_id = None

        for loc in self.locations:
            if loc.get("id") == loc_id_or_path or os.path.normpath(loc.get("path")) == os.path.normpath(loc_id_or_path):
                removed = True
                removed_id = loc.get("id")
                if loc.get("is_primary"):
                    was_primary = True
            else:
                new_list.append(loc)

        if removed:
            self.locations = new_list
            if was_primary and self.locations:
                self.locations[0]["is_primary"] = True
            self.save()
            if removed_id and removed_id in self._indexes:
                del self._indexes[removed_id]

        return removed

    def scan_model(self, folder: str, filename: str, expected_size: int = 0) -> Dict[str, Any]:
        """
        Scans primary location first, then any secondary locations where scan_enabled is True.
        Returns status, bytes, location_name, is_primary, and is_skipped.
        """
        primary = self.get_primary()
        primary_id = primary.get("id", "loc-default")
        primary_path = os.path.join(primary["path"], folder, filename)
        temp_path = primary_path + ".tmp"

        # 1. Check Primary direct file path
        if os.path.exists(primary_path):
            sz = os.path.getsize(primary_path)
            if expected_size == 0 or sz >= (expected_size * 0.95):
                return {
                    "status": "downloaded",
                    "bytes": sz,
                    "location_name": primary.get("name", "Primary Target"),
                    "location_id": primary_id,
                    "is_primary": True,
                    "is_skipped": True,
                    "path": primary_path
                }
            else:
                return {
                    "status": "partial",
                    "bytes": sz,
                    "location_name": primary.get("name", "Primary Target"),
                    "location_id": primary_id,
                    "is_primary": True,
                    "is_skipped": False,
                    "path": primary_path
                }

        # Check Primary .tmp file
        if os.path.exists(temp_path):
            sz = os.path.getsize(temp_path)
            return {
                "status": "partial",
                "bytes": sz,
                "location_name": primary.get("name", "Primary Target"),
                "location_id": primary_id,
                "is_primary": True,
                "is_skipped": False,
                "path": temp_path
            }

        # Check Primary filename index (folder-aware match first)
        with self._get_lock():
            prim_entry = self._indexes.get(primary_id, {}).get(filename.lower())
        fname_lower = filename.lower()
        prim_hit = self._pick_indexed_match(prim_entry, folder)
        if prim_hit:
            indexed_path, sz = prim_hit
            if expected_size == 0 or sz >= (expected_size * 0.95):
                return {
                    "status": "downloaded",
                    "bytes": sz,
                    "location_name": primary.get("name", "Primary Target"),
                    "location_id": primary_id,
                    "is_primary": True,
                    "is_skipped": True,
                    "path": indexed_path
                }

        # 2. Check Secondary Locations (if search_all_locations is True)
        if self.search_all_locations:
            for loc in self.locations:
                if loc.get("is_primary") or not loc.get("scan_enabled", True):
                    continue

                loc_id = loc.get("id", loc.get("path"))
                loc_path = loc.get("path")
                loc_name = loc.get("name", "Secondary")

                # Try direct {loc}/{folder}/{filename}
                cand1 = os.path.join(loc_path, folder, filename)
                cand2 = os.path.join(loc_path, "models", folder, filename)
                cand3 = os.path.join(loc_path, "App", "ComfyUI", "models", folder, filename)

                for check_p in [cand1, cand2, cand3]:
                    if os.path.exists(check_p):
                        sz = os.path.getsize(check_p)
                        if expected_size == 0 or sz >= (expected_size * 0.95):
                            return {
                                "status": "found_secondary",
                                "bytes": sz,
                                "location_name": loc_name,
                                "location_id": loc_id,
                                "is_primary": False,
                                "is_skipped": True,
                                "path": check_p
                            }

                # Try secondary index lookup (folder-aware match first)
                with self._get_lock():
                    loc_entry = self._indexes.get(loc_id, {}).get(fname_lower)
                sec_hit = self._pick_indexed_match(loc_entry, folder)
                if sec_hit:
                    indexed_path, sz = sec_hit
                    if expected_size == 0 or sz >= (expected_size * 0.95):
                        return {
                            "status": "found_secondary",
                            "bytes": sz,
                            "location_name": loc_name,
                            "location_id": loc_id,
                            "is_primary": False,
                            "is_skipped": True,
                            "path": indexed_path
                        }

        # Not found anywhere
        return {
            "status": "missing",
            "bytes": 0,
            "location_name": "",
            "location_id": "",
            "is_primary": True,
            "is_skipped": False,
            "path": primary_path
        }

    def update_location_stats(self, models_catalog: List[Dict[str, Any]]):
        """Computes how many catalog models are present in each configured location."""
        stats = {loc.get("id", loc.get("path")): {"models_found": 0, "bytes_found": 0} for loc in self.locations}

        for m in models_catalog:
            folder = m.get("folder", "")
            fname = m.get("filename", "")
            exp_sz = m.get("size_bytes", 0)

            scan = self.scan_model(folder, fname, exp_sz)
            loc_id = scan.get("location_id")
            if loc_id and loc_id in stats and scan.get("is_skipped"):
                stats[loc_id]["models_found"] += 1
                stats[loc_id]["bytes_found"] += scan.get("bytes", exp_sz)

        for loc_id, s in stats.items():
            s["gb_found"] = round(s["bytes_found"] / (1024**3), 1)

        self._stats = stats

    def find_suggested_locations(self) -> List[Dict[str, Any]]:
        """
        Discovers other ComfyUI installs on the computer (siblings, parent drives)
        that are not yet added to self.locations.
        """
        existing_paths = {os.path.normpath(loc["path"]).lower() for loc in self.locations}
        suggestions = []

        candidate_dirs = set()

        # Check sibling directories of default_path or BASE_DIR (up to 6 levels up)
        for anchor in [self.default_path, BASE_DIR]:
            p = anchor
            for _ in range(6):
                parent = os.path.dirname(p)
                if parent == p:
                    break
                p = parent
                try:
                    for entry in os.listdir(p):
                        full_entry = os.path.join(p, entry)
                        if os.path.isdir(full_entry):
                            candidate_dirs.add(full_entry)
                except Exception:
                    pass

        # Check all mounted drives dynamically (C:, D:, F:, NAS mapped drives, etc.)
        for drive in _list_mounted_drives():
            if os.path.exists(drive):
                try:
                    for entry in os.listdir(drive):
                        if any(k in entry.lower() for k in ["comfy", "ai", "lab", "stable"]):
                            candidate_dirs.add(os.path.join(drive, entry))
                except Exception:
                    pass

        # Look inside candidates for models directories
        for cand in candidate_dirs:
            norm_cand = os.path.normpath(cand).lower()
            if norm_cand in existing_paths:
                continue

            # Check potential models folders inside this candidate
            targets = [
                os.path.join(cand, "App", "ComfyUI", "models"),
                os.path.join(cand, "ComfyUI", "models"),
                os.path.join(cand, "models"),
                cand
            ]

            # Skip candidate if any of its model folders is already configured
            if any(os.path.normpath(t).lower() in existing_paths for t in targets):
                continue

            for t in targets:
                if os.path.isdir(t):
                    norm_t = os.path.normpath(t).lower()
                    if norm_t in existing_paths:
                        continue

                    # Check if it looks like a models folder (has checkpoints or vae, or model files)
                    has_sub = any(os.path.isdir(os.path.join(t, sub)) for sub in ["checkpoints", "vae", "loras", "clip", "unet"])
                    if has_sub:
                        suggestions.append({
                            "name": _smart_location_name(t),
                            "path": os.path.abspath(t),
                            "drive": os.path.splitdrive(t)[0]
                        })
                        existing_paths.add(norm_t)
                        break

        return suggestions[:6]

    def discover_yaml_chain_locations(self) -> List[Dict[str, Any]]:
        """
        Inspect configured external installs (e.g. ComfyUI v362) for their own
        extra_model_paths.yaml and surface any referenced external model libraries
        (e.g. D:/AI GENRATION/ComfyUIEXE/models) as 1-click import suggestions.
        """
        existing_paths = {os.path.normcase(os.path.normpath(loc["path"])) for loc in self.locations}
        imports: List[Dict[str, Any]] = []
        seen: set = set()

        for loc in self.locations:
            if loc.get("id") == "loc-default":
                continue
            loc_path = loc.get("path", "")
            if not loc_path:
                continue
            comfy_parent = os.path.dirname(loc_path) if os.path.basename(loc_path).lower() == "models" else loc_path
            yaml_path = os.path.join(comfy_parent, "extra_model_paths.yaml")
            if not os.path.isfile(yaml_path):
                continue

            base_paths: List[str] = []
            try:
                import yaml  # type: ignore

                with open(yaml_path, "r", encoding="utf-8", errors="replace") as f:
                    parsed = yaml.safe_load(f)
                if isinstance(parsed, dict):
                    for cfg in parsed.values():
                        if isinstance(cfg, dict) and isinstance(cfg.get("base_path"), str):
                            base_paths.append(cfg["base_path"].strip())
            except Exception:
                try:
                    with open(yaml_path, "r", encoding="utf-8", errors="replace") as f:
                        for line in f:
                            stripped = line.strip()
                            if stripped.startswith("#"):
                                continue
                            m = re.match(r"^base_path\s*:\s*['\"]?(.+?)['\"]?\s*$", stripped)
                            if m:
                                base_paths.append(m.group(1).strip())
                except Exception:
                    pass

            for bp in base_paths:
                if not bp:
                    continue
                resolved = os.path.abspath(bp)
                if os.path.basename(resolved).lower() != "models":
                    cand = os.path.join(resolved, "models")
                    if os.path.isdir(cand):
                        resolved = os.path.abspath(cand)
                if not os.path.isdir(resolved):
                    continue
                norm = os.path.normcase(os.path.normpath(resolved))
                if norm in existing_paths or norm in seen:
                    continue
                seen.add(norm)
                imports.append({
                    "name": _smart_location_name(resolved),
                    "path": resolved,
                    "source_name": loc.get("name") or _smart_location_name(loc_path),
                    "drive": os.path.splitdrive(resolved)[0],
                })

        return imports
