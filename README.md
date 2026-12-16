# ComfyUI Lab Center (Universal Portable Edition)

A universal, zero-hardcoding Studio Control Center for portable **ComfyUI** installations (`App\ComfyUI`, official `ComfyUI_windows_portable`, or flat `main.py` installs).

## Key Features
- **Workflow Store & Dedicated Showcase (`v4.3+`):** Browse Shubz versioned workflows with 2K WebP covers, filter **By Task** or **By Model** (`FLUX`, `Wan 2.2`, `Qwen`, `LTX Video`, `SDXL`), inspect **What's New**, **Publish Guides**, **Sample Prompts**, **Required Models Readiness**, and install/update with automatic `_backups/` archival.
- **Model Downloader & Workflow `.json` Scanner:** Deduplicated catalog, drag-and-drop workflow `.json` dependency checker, live Hugging Face search, custom URL downloader, and concurrent download queue.
- **Model Folders (`extra_model_paths.yaml`):** Connect unlimited external drives dynamically across all mounted drives without UAC symlinks, auto-discover chained YAMLs, verify live `:8188` paths, and remove duplicate weights.
- **SmartDownloader Companion Hook (`z_ComfyUI_Lab_SmartDownloader`):** Transparently hooks `HuggingFaceDownloader` inside ComfyUI to reuse models already present across any connected drive.
- **Launchpad & Smart Console:** Start (`SageAttention` / `Standard`), Restart, Stop, live `:8188` detection, and scrollable logs.
- **Fast WebP Gallery:** Disk-cached thumbnails for Output/Input folders + Lightbox + Copy to Input.
- **Diagnostics & Clean Runtime State:** All user configs (`locations.json`, `settings.json`, `hf_token.txt`, caches) live cleanly inside `LabCenter\user_data\`, preserved across updates, plus 1-click sanitized Support Bundle `.zip` exports (never includes tokens/keys).

## Quick Install

### Option A — Download Release `.zip` (Recommended)
1. Download the latest `ComfyUI-Lab-Center.zip` from [GitHub Releases](https://github.com/theshubzworld/ComfyUI-Lab-Center/releases/latest).
2. Extract it into your ComfyUI root folder (next to `App\ComfyUI` or `ComfyUI_windows_portable`).
3. Copy `CustomNodes\z_ComfyUI_Lab_SmartDownloader` into `ComfyUI\custom_nodes\`.
4. Launch **`COMFYUI-LAB.bat`**.

### Option B — Clone via Git (Enables 1-click `Git Pull`)
```bat
cd /d "D:\Path\To\Your\ComfyUI_Root"
git clone https://github.com/theshubzworld/ComfyUI-Lab-Center.git
copy ComfyUI-Lab-Center\COMFYUI-LAB.bat .
xcopy /E /I /Y ComfyUI-Lab-Center\CustomNodes\z_ComfyUI_Lab_SmartDownloader App\ComfyUI\custom_nodes\z_ComfyUI_Lab_SmartDownloader
```
*(For official `ComfyUI_windows_portable` or flat installs without `App\`, copy `z_ComfyUI_Lab_SmartDownloader` into `ComfyUI\custom_nodes\` or `custom_nodes\`.)*

## Run Automated Tests
```bat
"D:\Path\To\ComfyUI\python_embeded\python.exe" tests\test_labcenter.py
```

---
Built by **Shubz** · Discord Support: `shubzcafe`
