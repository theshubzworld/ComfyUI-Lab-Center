# ComfyUI Lab Center (Universal Portable Edition)

A universal, zero-hardcoding Studio Control Center for portable **ComfyUI** installations (`App\ComfyUI`, official `ComfyUI_windows_portable`, or flat `main.py` installs).

## Features
- **Launchpad & Smart Console:** Start (SageAttention / Standard), Restart, Stop, live `:8188` detection, and a resizable smart-scroll terminal.
- **Models & Workflows:** Workflow Packs, deduplicated All Models catalog, installed + drag-and-drop `.json` workflow scanner, live Hugging Face fallback search, custom URL downloader, and concurrent queue.
- **Model Libraries (`extra_model_paths.yaml`):** Connect unlimited external model drives without UAC symlinks, auto-discover chained YAMLs, verify live model counts from `:8188`, and clean on-disk duplicate weights.
- **SmartDownloader Companion Hook (`z_ComfyUI_Lab_SmartDownloader`):** Transparently upgrades ComfyUI-Studio-nodes' `HuggingFaceDownloader` to skip models already on disk across all connected libraries.
- **Fast WebP Gallery:** Disk-cached WebP thumbnails for Output/Input folders + Lightbox + Copy to Input.
- **Updates & Hub + Support Bundle:** Git-clone (`git pull`) & `.zip` self-updates, 1-click Git/ZIP Workflow Packs, Announcements feed, Setup Doctor, and 1-click sanitized Support Bundle `.zip` (strips tokens/keys).

## Quick Install via `git clone`

### Option A — Deploy into any ComfyUI Portable folder
```bat
git clone https://github.com/theshubzworld/ComfyUI-Lab-Center.git
cd ComfyUI-Lab-Center
deploy_to_lab.bat "D:\Path\To\Your\ComfyUI"
```

### Option B — Clone directly into a ComfyUI root (enables 1-click `Git Pull Update` inside Updates & Hub)
```bat
cd /d "D:\Path\To\Your\ComfyUI"
git clone https://github.com/theshubzworld/ComfyUI-Lab-Center.git LabCenter_Repo
copy LabCenter_Repo\COMFYUI-LAB.bat .
```
*(Or run `deploy_to_lab.py` to copy `LabCenter/`, `COMFYUI-LAB.bat`, and `z_ComfyUI_Lab_SmartDownloader` cleanly.)*

## Run Automated Tests
```bat
"D:\Path\To\ComfyUI\App\python_embeded\python.exe" tests\test_labcenter.py
```

---
Built by **Shubz** · Discord Support: `shubzcafe`
