# ComfyUI Lab Center (Universal Portable Edition)

A lightweight, zero-hardcoding Studio Control Center for portable **ComfyUI** installations (`App\ComfyUI`, official `ComfyUI_windows_portable`, or flat `main.py` installs).

## Key Features
- **1-Click Windows Setup (`~1.9 MB`) & Windowless Launcher:** Auto-detects ComfyUI installs across your drives, extracts `LabCenter/` + `ComfyUI-Lab-Center.exe` safely (never overwrites `user_data/`), auto-syncs `z_ComfyUI_Lab_SmartDownloader`, and adds Desktop & Start Menu shortcuts.
- **Workflow Store & Dedicated Showcase:** Browse versioned workflows with 2K WebP covers, filter **By Task** or **By Model** (`FLUX`, `Wan 2.2`, `Qwen`, `LTX Video`, `SDXL`), inspect **What's New**, **Publish Guides**, **Sample Prompts**, **Required Models Readiness**, and install/update with automatic `_backups/` archival.
- **Model Downloader & Workflow `.json` Scanner:** Deduplicated catalog, drag-and-drop workflow `.json` dependency checker, live Hugging Face search, custom URL downloader, and concurrent queue.
- **Model Folders (`extra_model_paths.yaml`):** Connect unlimited external drives across all mounted drives without UAC symlinks, auto-discover chained YAMLs, verify live `:8188` paths, and remove duplicate weights.
- **SmartDownloader Companion Hook (`z_ComfyUI_Lab_SmartDownloader`):** Transparently hooks `HuggingFaceDownloader` inside ComfyUI to reuse models already present on any connected drive.
- **Launchpad, WebP Gallery & Clean Runtime State:** Start/Stop ComfyUI (`SageAttention` / `Standard`), browse Output/Input renders cleanly, keep all user configs in `LabCenter\user_data\`, and export sanitized Support Bundles.

## Quick Install

### Option A — Windows Setup Installer (Recommended · ~1.9 MB)
1. Download [`ComfyUI-Lab-Center-Setup-4.4.1.exe`](https://github.com/theshubzworld/ComfyUI-Lab-Center/releases/download/v4.4.1/ComfyUI-Lab-Center-Setup-4.4.1.exe) from [GitHub Releases](https://github.com/theshubzworld/ComfyUI-Lab-Center/releases/latest).
   - **SHA256:** `7D287495CFB389DC09E35AA03050C256A41F6E860D7182A96FF788637825DD13`
2. Pick your ComfyUI folder (auto-detected or via **Browse Folder…**) and click **Install Lab Center**.
3. Open **ComfyUI Lab Center** from your Desktop shortcut (or run `ComfyUI-Lab-Center.exe` inside your ComfyUI root — zero CMD console window).

### Option B — Portable `.zip` (Manual Extract)
1. Download [`ComfyUI-Lab-Center.zip`](https://github.com/theshubzworld/ComfyUI-Lab-Center/releases/latest/download/ComfyUI-Lab-Center.zip) (`SHA256: 1AFF5F072D3FB0361E83DDD7A310CEB4927FEC070547BCFDA03BF718F333D652`).
2. Extract it into your ComfyUI root folder (next to `App\ComfyUI` or `ComfyUI_windows_portable`).
3. Double-click **`ComfyUI-Lab-Center.exe`** or **`COMFYUI-LAB.bat`** (`z_ComfyUI_Lab_SmartDownloader` is synced automatically on launch).

### Option C — Clone via Git (Enables 1-click `Git Pull`)
```bat
cd /d "D:\Path\To\Your\ComfyUI_Root"
git clone https://github.com/theshubzworld/ComfyUI-Lab-Center.git
ComfyUI-Lab-Center\COMFYUI-LAB.bat
```

## Build Installer & Run Automated Tests
```bat
"D:\Path\To\ComfyUI\python_embeded\python.exe" Installer\build_installer.py
"D:\Path\To\ComfyUI\python_embeded\python.exe" tests\test_labcenter.py
```

---
Built by **Shubz** · Discord Support: `shubzcafe`
