"""
Builds the tiny native Windows Launcher (ComfyUI-Lab-Center.exe),
clean portable release archive (ComfyUI-Lab-Center-v<ver>.zip), and
self-contained Setup Installer (ComfyUI-Lab-Center-Setup-<ver>.exe).
Uses Windows' built-in .NET C# compiler (csc.exe) — zero external dependencies.
"""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile

INSTALLER_DIR = os.path.dirname(os.path.abspath(__file__))
KIT_ROOT = os.path.dirname(INSTALLER_DIR)
LABCENTER_DIR = os.path.join(KIT_ROOT, "LabCenter")
DIST_DIR = os.path.join(KIT_ROOT, "dist")
ICON_PATH = os.path.join(LABCENTER_DIR, "static", "icon.ico")

SKIP_DIRS = {
    ".git",
    "__pycache__",
    ".thumb_cache",
    "user_data",
    "dist",
    "AdminPublisher",
    "Installer",
    "App",
    "models",
    "ComfyUI-Lab-Workflows",
}
SKIP_FILES = {
    "locations.json",
    "settings.json",
    "hf_token.txt",
    "catalog.json",
    "installed_packs.json",
    "installed_workflows.json",
    ".updates_cache.json",
    ".workflows_catalog_cache.json",
}


def find_csc_exe() -> str:
    candidates = [
        r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe",
        r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe",
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    found = shutil.which("csc")
    if found:
        return found
    raise FileNotFoundError(".NET csc.exe compiler not found on this machine.")


def detect_version() -> str:
    um_py = os.path.join(LABCENTER_DIR, "updates_manager.py")
    with open(um_py, "r", encoding="utf-8") as f:
        m = re.search(r'LABCENTER_VERSION\s*=\s*"([^"]+)"', f.read())
    return m.group(1) if m else "4.4.0"


def check_clean_kit():
    for name in ("user_data", "locations.json", "settings.json", "catalog.json", ".thumb_cache"):
        p = os.path.join(LABCENTER_DIR, name)
        if os.path.exists(p):
            raise RuntimeError(f"Master kit contains runtime artifact {name} — clean it before packaging!")
    tok = os.path.join(LABCENTER_DIR, "hf_token.txt")
    if os.path.isfile(tok):
        raise RuntimeError("hf_token.txt present in LabCenter/ — remove before packaging!")


def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def build_all(version: str = "") -> dict:
    check_clean_kit()
    ver = (version or detect_version()).strip().lstrip("vV")
    csc = find_csc_exe()
    os.makedirs(DIST_DIR, exist_ok=True)

    # Sync APP_VERSION in SetupWizard.cs
    setup_cs = os.path.join(INSTALLER_DIR, "SetupWizard.cs")
    txt = open(setup_cs, "r", encoding="utf-8").read()
    txt_new = re.sub(r'public const string APP_VERSION = "[^"]+";', f'public const string APP_VERSION = "{ver}";', txt)
    if txt_new != txt:
        with open(setup_cs, "w", encoding="utf-8") as f:
            f.write(txt_new)

    # 1. Build ComfyUI-Lab-Center.exe windowless launcher
    launcher_cs = os.path.join(INSTALLER_DIR, "LabCenterLauncher.cs")
    launcher_exe = os.path.join(DIST_DIR, "ComfyUI-Lab-Center.exe")
    cmd_launcher = [
        csc,
        "/nologo",
        "/target:winexe",
        "/platform:anycpu",
        "/optimize+",
        f"/win32icon:{ICON_PATH}",
        f"/out:{launcher_exe}",
        launcher_cs,
    ]
    r1 = subprocess.run(cmd_launcher, capture_output=True, text=True)
    if r1.returncode != 0:
        raise RuntimeError(f"Launcher compile failed:\n{r1.stdout}\n{r1.stderr}")

    # 2. Build clean payload zip (used both as standalone release zip and embedded inside Setup.exe)
    zip_v_path = os.path.join(DIST_DIR, f"ComfyUI-Lab-Center-v{ver}.zip")
    zip_latest_path = os.path.join(DIST_DIR, "ComfyUI-Lab-Center.zip")
    packed_files = 0
    with zipfile.ZipFile(zip_v_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for folder in ("LabCenter", "CustomNodes"):
            base_sub = os.path.join(KIT_ROOT, folder)
            for root, dirs, files in os.walk(base_sub):
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
                for fn in files:
                    if fn in SKIP_FILES or fn.endswith((".pyc", ".pyo")):
                        continue
                    full = os.path.join(root, fn)
                    rel = os.path.relpath(full, KIT_ROOT).replace("\\", "/")
                    zf.write(full, arcname=rel)
                    packed_files += 1
        for root_file in ("COMFYUI-LAB.bat",):
            full = os.path.join(KIT_ROOT, root_file)
            if os.path.isfile(full):
                zf.write(full, arcname=root_file)
                packed_files += 1
        zf.write(launcher_exe, arcname="ComfyUI-Lab-Center.exe")
        packed_files += 1

    shutil.copy2(zip_v_path, zip_latest_path)

    # 3. Build self-contained SetupWizard (.exe) with embedded payload resource
    setup_exe = os.path.join(DIST_DIR, f"ComfyUI-Lab-Center-Setup-{ver}.exe")
    cmd_setup = [
        csc,
        "/nologo",
        "/target:winexe",
        "/platform:anycpu",
        "/optimize+",
        f"/win32icon:{ICON_PATH}",
        "/reference:System.IO.Compression.dll",
        "/reference:System.IO.Compression.FileSystem.dll",
        f"/resource:{zip_v_path},ComfyUILabCenterPayload.zip",
        f"/out:{setup_exe}",
        setup_cs,
    ]
    r2 = subprocess.run(cmd_setup, capture_output=True, text=True)
    if r2.returncode != 0:
        raise RuntimeError(f"SetupWizard compile failed:\n{r2.stdout}\n{r2.stderr}")

    return {
        "version": ver,
        "launcher_exe": launcher_exe,
        "launcher_kb": round(os.path.getsize(launcher_exe) / 1024, 1),
        "zip_path": zip_v_path,
        "zip_latest": zip_latest_path,
        "zip_kb": round(os.path.getsize(zip_v_path) / 1024, 1),
        "files_packed": packed_files,
        "setup_exe": setup_exe,
        "setup_kb": round(os.path.getsize(setup_exe) / 1024, 1),
        "setup_sha256": sha256_of(setup_exe),
        "zip_sha256": sha256_of(zip_v_path),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build ComfyUI Lab Center Windows Launcher & Setup Installer")
    parser.add_argument("--version", default="", help="Override version string (defaults to updates_manager.LABCENTER_VERSION)")
    res = build_all(parser.parse_args().version)
    for k, v in res.items():
        print(f"{k}: {v}")
