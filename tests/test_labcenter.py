"""
Automated Regression Test Suite for ComfyUI Lab Control Center (LAB_UNIVERSAL_KIT).
Run using ComfyUI's embedded Python:
  python.exe tests/test_labcenter.py
"""
import io
import json
import os
import sys
import tempfile
import unittest

KIT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LABCENTER_DIR = os.path.join(KIT_ROOT, "LabCenter")
sys.path.insert(0, LABCENTER_DIR)

import build_catalog  # noqa: E402
import lab_ops  # noqa: E402
import locations_manager as lm  # noqa: E402
import model_tools  # noqa: E402
import updates_manager  # noqa: E402


class TestLabCenterCore(unittest.TestCase):
    def test_01_clean_master_kit_gate(self):
        """Master LAB_UNIVERSAL_KIT must NEVER contain personal tokens, runtime JSONs, or caches."""
        forbidden = ["user_data", "locations.json", "settings.json", "catalog.json", ".thumb_cache"]
        for name in forbidden:
            self.assertFalse(
                os.path.exists(os.path.join(LABCENTER_DIR, name)),
                f"Runtime file leaked into master kit: {name}",
            )
        for token_file in (
            os.path.join(LABCENTER_DIR, "hf_token.txt"),
            os.path.join(LABCENTER_DIR, "user_data", "hf_token.txt"),
        ):
            if os.path.isfile(token_file):
                with open(token_file, "r", encoding="utf-8") as f:
                    lines = [ln.strip() for ln in f if ln.strip() and not ln.strip().startswith("#")]
                self.assertEqual(lines, [], "Personal HF token leaked into master kit hf_token.txt!")

    def test_02_atomic_write_leaves_no_temp_files(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "state.json")
            lab_ops.atomic_write_json(p, {"workers": 4, "mirror": True})
            with open(p, "r", encoding="utf-8") as f:
                self.assertEqual(json.load(f), {"workers": 4, "mirror": True})
            self.assertEqual(os.listdir(td), ["state.json"])

    def test_03_universal_folder_discovery(self):
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, "App", "ComfyUI", "models"))
            os.makedirs(os.path.join(td, "My Custom Workflows"))
            os.makedirs(os.path.join(td, "Studio Prompts"))
            os.makedirs(os.path.join(td, "Model Manifests"))
            self.assertTrue(lab_ops.find_comfy_dir(td).endswith(os.path.join("App", "ComfyUI")))
            self.assertEqual(os.path.basename(lab_ops.find_root_subdir(td, "workflow")), "My Custom Workflows")
            self.assertEqual(os.path.basename(lab_ops.find_root_subdir(td, "prompt")), "Studio Prompts")
            self.assertEqual(os.path.basename(lab_ops.find_root_subdir(td, "model")), "Model Manifests")

    def test_04_yaml_generation_resolves_root_and_blocks_custom_nodes(self):
        with tempfile.TemporaryDirectory() as td:
            lab_root = os.path.join(td, "LabV999")
            comfy_dir = os.path.join(lab_root, "App", "ComfyUI")
            os.makedirs(os.path.join(comfy_dir, "models", "checkpoints"))

            ext_root = os.path.join(td, "OldComfy")
            os.makedirs(os.path.join(ext_root, "models", "checkpoints"))
            os.makedirs(os.path.join(ext_root, "models", "loras"))
            os.makedirs(os.path.join(ext_root, "models", "ultralytics", "bbox"))
            os.makedirs(os.path.join(ext_root, "custom_nodes", "rgthree"))

            # Intentionally pass ComfyUI ROOT instead of models/ to verify auto-resolution
            locs = [
                {"id": "loc-default", "name": "Primary", "path": os.path.join(comfy_dir, "models"), "is_primary": True, "scan_enabled": True},
                {"id": "loc-2", "name": "OldComfy", "path": ext_root, "is_primary": False, "scan_enabled": True},
            ]
            res = lab_ops.sync_extra_model_paths(lab_root, locs)
            self.assertTrue(res["success"])
            self.assertEqual(res["linked_count"], 1)
            with open(res["yaml_path"], "r", encoding="utf-8") as f:
                content = f.read()
            self.assertIn("models/checkpoints/", content)
            self.assertIn("ultralytics_bbox: models/ultralytics/bbox/", content)
            self.assertNotIn("custom_nodes:", content)

            import yaml  # type: ignore
            parsed = yaml.safe_load(content)
            self.assertEqual(len(parsed), 1)
            sec = next(iter(parsed.values()))
            self.assertTrue(os.path.isdir(sec["base_path"]))

    def test_05_smart_location_names(self):
        self.assertEqual(lm._smart_location_name(r"D:\AI\ComfyUI v362\App\ComfyUI\models"), "ComfyUI v362")
        self.assertEqual(lm._smart_location_name(r"D:\AI\LAB\v364\App\ComfyUI\models"), "v364")
        self.assertEqual(lm._smart_location_name(r"D:\AI\ComfyUIEXE\models"), "ComfyUIEXE")

    def test_06_yaml_chain_discovery(self):
        with tempfile.TemporaryDirectory() as td:
            ext_big = os.path.join(td, "BigModels", "models")
            os.makedirs(os.path.join(ext_big, "loras"))
            v362_comfy = os.path.join(td, "ComfyUI v362", "App", "ComfyUI")
            os.makedirs(os.path.join(v362_comfy, "models"))
            with open(os.path.join(v362_comfy, "extra_model_paths.yaml"), "w", encoding="utf-8") as f:
                f.write(f"other_ui:\n    base_path: {os.path.join(td, 'BigModels').replace(os.sep, '/')}/\n    loras: models/loras/\n")

            mgr = lm.LocationsManager.__new__(lm.LocationsManager)
            mgr.locations = [
                {"id": "loc-default", "name": "Primary", "path": os.path.join(td, "V366", "models")},
                {"id": "loc-2", "name": "ComfyUI v362", "path": os.path.join(v362_comfy, "models")},
            ]
            imports = mgr.discover_yaml_chain_locations()
            self.assertEqual(len(imports), 1)
            self.assertEqual(imports[0]["name"], "BigModels")
            self.assertEqual(os.path.normcase(imports[0]["path"]), os.path.normcase(ext_big))

    def test_07_gallery_path_traversal_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            out_dir = os.path.join(td, "App", "ComfyUI", "output")
            os.makedirs(out_dir)
            secret = os.path.join(td, "secret.txt")
            with open(secret, "w", encoding="utf-8") as f:
                f.write("topsecret")
            self.assertIsNone(lab_ops.resolve_gallery_file(td, "output", "../../../secret.txt"))

    def test_08_workflow_json_scanner_and_dedup(self):
        sample_wf = json.dumps({
            "nodes": [
                {"type": "CheckpointLoaderSimple", "widgets_values": ["flux1-dev.safetensors"]},
                {"type": "VAELoader", "widgets_values": ["ae.safetensors"]},
            ]
        })
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, "vae"))
            with open(os.path.join(td, "vae", "ae.safetensors"), "wb") as f:
                f.write(b"0" * 1024)
            mgr = lm.LocationsManager.__new__(lm.LocationsManager)
            mgr.locations = [{"id": "loc-default", "name": "Primary", "path": td, "is_primary": True, "scan_enabled": True}]
            mgr.search_all_locations = True
            mgr._indexes = {}
            mgr._stats = {}
            mgr.rebuild_all_indexes()

            cat_models = [
                {"key": "checkpoints/flux1-dev.safetensors", "filename": "flux1-dev.safetensors", "folder": "checkpoints", "size_bytes": 1000, "url": "https://huggingface.co/example/flux1-dev.safetensors"},
                {"key": "vae/ae.safetensors", "filename": "ae.safetensors", "folder": "vae", "size_bytes": 1024, "url": "https://huggingface.co/example/ae.safetensors"},
            ]
            res = model_tools.scan_workflow_json_models(sample_wf, cat_models, mgr)
            self.assertTrue(res["success"])
            self.assertEqual(len(res["ready"]), 1)
            self.assertEqual(len(res["in_catalog"]), 1)

    def test_09_frontend_modules_present(self):
        static_dir = os.path.join(LABCENTER_DIR, "static")
        for rel in (
            "index.html",
            "style.css",
            "logo.png",
            "favicon.ico",
            "icon.ico",
            "icon-sage.ico",
            os.path.join("js", "main.js"),
            os.path.join("js", "store.js"),
            os.path.join("js", "launchpad.js"),
            os.path.join("js", "models.js"),
            os.path.join("js", "libraries.js"),
            os.path.join("js", "gallery.js"),
            os.path.join("js", "updates.js"),
            os.path.join("js", "maintenance.js"),
        ):
            self.assertTrue(os.path.isfile(os.path.join(static_dir, rel)), f"Missing static asset: {rel}")

    def test_10_smart_hf_downloader_companion_node(self):
        """SmartDownloader companion hook skips models present in external locations & respects mirror/blob URLs."""
        node_init = os.path.join(KIT_ROOT, "CustomNodes", "z_ComfyUI_Lab_SmartDownloader", "__init__.py")
        self.assertTrue(os.path.isfile(node_init), "Missing z_ComfyUI_Lab_SmartDownloader/__init__.py")

        import importlib.util
        import types

        with tempfile.TemporaryDirectory() as td:
            local_models = os.path.join(td, "V999", "App", "ComfyUI", "models")
            ext_models = os.path.join(td, "ExternalDrive", "models")
            os.makedirs(os.path.join(local_models, "vae"))
            os.makedirs(os.path.join(ext_models, "loras", "FLUX"))
            os.makedirs(os.path.join(td, "V999", "LabCenter"))

            # Put a valid 40KB dummy weight inside external nested subfolder loras/FLUX/
            ext_lora = os.path.join(ext_models, "loras", "FLUX", "already_have_me.safetensors")
            with open(ext_lora, "wb") as f:
                f.write(b"0" * 40960)

            with open(os.path.join(td, "V999", "LabCenter", "locations.json"), "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "locations": [
                            {"id": "loc-default", "name": "Primary", "path": local_models, "is_primary": True, "scan_enabled": True},
                            {"id": "loc-2", "name": "ExternalDrive", "path": ext_models, "is_primary": False, "scan_enabled": True},
                        ]
                    },
                    f,
                )

            # Stub ComfyUI's folder_paths module cleanly for unit testing
            fake_fp = types.ModuleType("folder_paths")
            fake_fp.base_path = os.path.join(td, "V999", "App", "ComfyUI")
            fake_fp.models_dir = local_models
            fake_fp.get_folder_paths = lambda k: [os.path.join(local_models, k)] if os.path.isdir(os.path.join(local_models, k)) else []
            prev_fp = sys.modules.get("folder_paths")
            sys.modules["folder_paths"] = fake_fp
            try:
                spec = importlib.util.spec_from_file_location("smart_dl_test", node_init)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)

                found = mod.find_existing_model_anywhere("loras", "already_have_me.safetensors")
                self.assertIsNotNone(found, "Expected SmartDownloader to find model in ExternalDrive/models/loras/FLUX!")
                self.assertEqual(os.path.normcase(found[0]), os.path.normcase(ext_lora))
                self.assertEqual(found[2], "ExternalDrive")

                # Verify /blob/ -> /resolve/ and mirror rewrite
                self.assertEqual(
                    mod._clean_hf_url("https://huggingface.co/a/b/blob/main/x.safetensors", use_mirror=True),
                    "https://hf-mirror.com/a/b/resolve/main/x.safetensors",
                )
            finally:
                if prev_fp is not None:
                    sys.modules["folder_paths"] = prev_fp
                else:
                    sys.modules.pop("folder_paths", None)

    def test_11_no_app_portable_and_flat_layouts(self):
        """Verify universal ComfyUI & Python discovery for No-App Portable and Flat root installs."""
        with tempfile.TemporaryDirectory() as td:
            # Layout A: Official ComfyUI Portable (no App/ folder)
            port = os.path.join(td, "ComfyUI_Portable")
            os.makedirs(os.path.join(port, "ComfyUI"))
            os.makedirs(os.path.join(port, "python_embeded"))
            open(os.path.join(port, "ComfyUI", "main.py"), "w").close()
            open(os.path.join(port, "python_embeded", "python.exe"), "w").close()

            self.assertEqual(os.path.normcase(lab_ops.find_comfy_dir(port)), os.path.normcase(os.path.join(port, "ComfyUI")))
            py_a, emb_a = lab_ops.find_python_exe(port)
            self.assertTrue(emb_a)
            self.assertTrue(py_a.lower().endswith(os.path.join("python_embeded", "python.exe")))

            # Layout B: Flat ComfyUI root with .venv
            flat = os.path.join(td, "ComfyUI_Flat")
            os.makedirs(os.path.join(flat, ".venv", "Scripts"))
            open(os.path.join(flat, "main.py"), "w").close()
            open(os.path.join(flat, ".venv", "Scripts", "python.exe"), "w").close()

            self.assertEqual(os.path.normcase(lab_ops.find_comfy_dir(flat)), os.path.normcase(flat))
            py_b, emb_b = lab_ops.find_python_exe(flat)
            self.assertFalse(emb_b)
            self.assertTrue(py_b.lower().endswith(os.path.join(".venv", "scripts", "python.exe")))

    def test_12_updates_hub_and_sanitized_support_bundle(self):
        """Verify updates manifest parsing and ensure Support Bundle .zip never leaks HF tokens."""
        import io
        import zipfile

        tpl = os.path.join(KIT_ROOT, "manifest.json")
        self.assertTrue(os.path.isfile(tpl))

        # Test manifest parsing against local template (cleanup cache files after)
        prev_cache = updates_manager.UPDATES_CACHE_PATH
        prev_wf_cache = updates_manager.WORKFLOWS_CATALOG_CACHE_PATH
        with tempfile.TemporaryDirectory() as td:
            updates_manager.UPDATES_CACHE_PATH = os.path.join(td, ".updates_cache.json")
            updates_manager.WORKFLOWS_CATALOG_CACHE_PATH = os.path.join(td, ".workflows_catalog_cache.json")
            try:
                feed = updates_manager.fetch_updates_feed(manifest_url=tpl)
                self.assertTrue(feed["success"])
                self.assertGreaterEqual(len(feed["announcements"]), 1)
                self.assertGreaterEqual(len(feed["workflow_packs"]), 2)
            finally:
                updates_manager.UPDATES_CACHE_PATH = prev_cache
                updates_manager.WORKFLOWS_CATALOG_CACHE_PATH = prev_wf_cache

            # Test sanitized Support Bundle .zip
            os.makedirs(os.path.join(td, "ComfyUI", "models"))
            open(os.path.join(td, "ComfyUI", "main.py"), "w").close()
            zip_bytes = updates_manager.build_support_bundle_zip(
                td,
                [{"id": "loc-default", "name": "Primary", "path": os.path.join(td, "ComfyUI", "models"), "is_primary": True, "scan_enabled": True}],
                has_hf_token=True,
            )
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                names = set(zf.namelist())
                self.assertIn("setup_doctor.json", names)
                self.assertIn("system_info.json", names)
                self.assertIn("comfyui_log_tail.txt", names)
                self.assertNotIn("hf_token.txt", names)

    def test_13_git_clone_support_and_gitignore(self):
        """Verify .gitignore blocks runtime/token leaks and git-backed workflow pack clone/pull works."""
        gi = os.path.join(KIT_ROOT, ".gitignore")
        self.assertTrue(os.path.isfile(gi))
        with open(gi, "r", encoding="utf-8") as f:
            gi_text = f.read()
        for pattern in ("LabCenter/user_data/", "LabCenter/locations.json", "LabCenter/settings.json", "LabCenter/hf_token.txt", "LabCenter/.thumb_cache/"):
            self.assertIn(pattern, gi_text)

        git_exe = lab_ops.find_git_exe(KIT_ROOT)
        if not git_exe:
            self.skipTest("git.exe not available in test environment")

        prev_inst = updates_manager.INSTALLED_PACKS_PATH
        with tempfile.TemporaryDirectory() as td:
            updates_manager.INSTALLED_PACKS_PATH = os.path.join(td, "installed_packs.json")
            try:
                # Create a local source git repo containing a workflow .json
                src_repo = os.path.join(td, "wf_pack_src")
                os.makedirs(src_repo)
                with open(os.path.join(src_repo, "demo_workflow.json"), "w", encoding="utf-8") as f:
                    f.write('{"nodes": []}')
                updates_manager._run_git(git_exe, ["init"], src_repo)
                updates_manager._run_git(git_exe, ["config", "user.email", "test@shubz.local"], src_repo)
                updates_manager._run_git(git_exe, ["config", "user.name", "ShubzTest"], src_repo)
                updates_manager._run_git(git_exe, ["add", "."], src_repo)
                updates_manager._run_git(git_exe, ["commit", "-m", "initial"], src_repo)

                lab_root = os.path.join(td, "MockLab")
                os.makedirs(os.path.join(lab_root, "ComfyUI", "models"))
                open(os.path.join(lab_root, "ComfyUI", "main.py"), "w").close()

                pack = {
                    "id": "demo-git-pack",
                    "name": "Demo Git Pack",
                    "version": "1.0.0",
                    "folder_name": "DemoGitPack",
                    "git_url": src_repo,
                }
                res = updates_manager.install_workflow_pack(lab_root, pack)
                self.assertTrue(res["success"], f"Git pack install failed: {res}")
                self.assertEqual(res["mode"], "git")
                self.assertIn("Shubz-Lab", res["target_dir"])
                self.assertIn("demo_workflow.json", res["json_workflows"])
            finally:
                updates_manager.INSTALLED_PACKS_PATH = prev_inst

    def test_14_versioned_workflow_store_diff_ai_and_install(self):
        """Verify Category/Sub-Category store publishing, JSON diff, AI Smart-Diff, and backup-safe client install."""
        admin_dir = os.path.join(KIT_ROOT, "AdminPublisher")
        if not os.path.isdir(admin_dir):
            self.skipTest("AdminPublisher is local-only")
        if admin_dir not in sys.path:
            sys.path.insert(0, admin_dir)
        import ai_writer  # type: ignore
        import store_manager  # type: ignore

        wf_v1 = json.dumps({
            "nodes": [
                {"type": "CheckpointLoaderSimple", "widgets_values": ["flux1-dev.safetensors"]},
                {"type": "VAELoader", "widgets_values": ["ae.safetensors"]},
            ]
        })
        wf_v2 = json.dumps({
            "nodes": [
                {"type": "CheckpointLoaderSimple", "widgets_values": ["flux1-dev.safetensors"]},
                {"type": "VAELoader", "widgets_values": ["ae.safetensors"]},
                {"type": "LoraLoader", "widgets_values": ["qwen21_turbo_v1.safetensors"]},
            ]
        })

        prev_inst_wf = updates_manager.INSTALLED_WORKFLOWS_PATH
        with tempfile.TemporaryDirectory() as td:
            store_dir = os.path.join(td, "WorkflowStore")
            lab_root = os.path.join(td, "ClientComfy")
            os.makedirs(os.path.join(lab_root, "ComfyUI", "models"))
            open(os.path.join(lab_root, "ComfyUI", "main.py"), "w").close()
            updates_manager.INSTALLED_WORKFLOWS_PATH = os.path.join(td, "installed_workflows.json")
            try:
                # 1. Publish v1.0
                r1 = store_manager.publish_workflow(
                    store_dir=store_dir,
                    workflow_id="",
                    name="Qwen 2.1 Face Swap",
                    category_name="Face Swap",
                    subcategory_name="Qwen 2.1",
                    version="v1.0",
                    json_content=wf_v1,
                    changelog="Initial release.",
                    description="Base face swap",
                    guide_md="Run on 8GB+ VRAM.",
                    show_guide=True,
                    min_vram_gb=8,
                )
                self.assertTrue(r1["success"])
                self.assertEqual(r1["next_minor"], "v1.1")
                wf_id = r1["workflow"]["id"]

                # Install v1.0 on client
                cat = store_manager.load_store_catalog(store_dir)
                wf_obj = dict(cat["workflows"][0])
                wf_obj["base_url"] = store_dir
                wf_obj["latest_file"] = wf_obj["versions"][-1]["file"]
                inst1 = updates_manager.install_single_workflow(lab_root, wf_obj)
                self.assertTrue(inst1["success"])
                self.assertTrue(os.path.isfile(inst1["target_file"]))
                self.assertTrue(inst1["target_file"].endswith("Qwen 2.1 Face Swap v1.0.json"))

                # 2. Diff + AI release notes for v1.1
                _, prev_v, prev_json = store_manager.read_previous_workflow_json(store_dir, cat, wf_id)
                ai_res = ai_writer.generate_release_notes(
                    "smart_diff", "", "",
                    {
                        "name": "Qwen 2.1 Face Swap",
                        "category_name": "Face Swap",
                        "subcategory_name": "Qwen 2.1",
                        "version": "v1.1",
                        "previous_version": prev_v["version"],
                        "previous_changelog": prev_v["changelog"],
                        "hint": "added turbo lora for faster renders",
                        "min_vram_gb": 8,
                    },
                    prev_json, wf_v2,
                )
                self.assertTrue(ai_res["success"])
                self.assertIn("qwen21_turbo_v1.safetensors", ai_res["diff"]["added_models"])
                self.assertIn("LoraLoader", ai_res["diff"]["added_nodes"])

                # 3. Publish v1.1 & update client -> verifies v1.0 moves to _backups/
                r2 = store_manager.publish_workflow(
                    store_dir=store_dir,
                    workflow_id=wf_id,
                    name="Qwen 2.1 Face Swap",
                    category_name="Face Swap",
                    subcategory_name="Qwen 2.1",
                    version="v1.1",
                    json_content=wf_v2,
                    changelog=ai_res["changelog"],
                    description=ai_res["description"],
                    guide_md=ai_res["guide_md"],
                    show_guide=True,
                    min_vram_gb=8,
                )
                self.assertTrue(r2["success"])
                self.assertEqual(r2["workflow"]["current_version"], "v1.1")

                wf_obj2 = dict(r2["workflow"])
                wf_obj2["base_url"] = store_dir
                wf_obj2["latest_file"] = wf_obj2["versions"][-1]["file"]
                inst2 = updates_manager.install_single_workflow(lab_root, wf_obj2)
                self.assertTrue(inst2["success"])
                self.assertIn("Qwen 2.1 Face Swap v1.0.json", inst2["backed_up"])
                self.assertFalse(os.path.exists(inst1["target_file"]), "Old v1.0 should be archived to _backups/")
                self.assertTrue(os.path.isfile(inst2["target_file"]))
            finally:
                updates_manager.INSTALLED_WORKFLOWS_PATH = prev_inst_wf

    def test_15_json_stamping_uuid_matching_and_folder_sync(self):
        admin_dir = os.path.join(KIT_ROOT, "AdminPublisher")
        if not os.path.isdir(admin_dir):
            self.skipTest("AdminPublisher is local-only")
        if admin_dir not in sys.path:
            sys.path.insert(0, admin_dir)
        import store_manager  # type: ignore

        ui_json_v1 = json.dumps({
            "id": "11111111-2222-3333-4444-555555555555",
            "revision": 0,
            "nodes": [
                {"id": 1, "type": "UNETLoader", "widgets_values": ["flux2_dev.safetensors"]},
                {"id": 2, "type": "KSampler", "widgets_values": [123, "fixed", 20, 4.0]},
            ],
            "links": [],
            "extra": {"ds": {"scale": 1.0, "offset": [0, 0]}},
            "version": 0.4,
        })
        # Same graph, only camera viewport panned/zoomed -> must detect identical!
        ui_json_pan_only = json.dumps({
            "id": "11111111-2222-3333-4444-555555555555",
            "revision": 0,
            "nodes": [
                {"id": 1, "type": "UNETLoader", "widgets_values": ["flux2_dev.safetensors"]},
                {"id": 2, "type": "KSampler", "widgets_values": [123, "fixed", 20, 4.0]},
            ],
            "links": [],
            "extra": {"ds": {"scale": 1.45, "offset": [220, -180]}},
            "version": 0.4,
        })
        # Renamed file with modified steps/LoRA -> must match via ComfyUI UUID or Stamp
        ui_json_v2 = json.dumps({
            "id": "11111111-2222-3333-4444-555555555555",
            "revision": 1,
            "nodes": [
                {"id": 1, "type": "UNETLoader", "widgets_values": ["flux2_dev.safetensors"]},
                {"id": 2, "type": "KSampler", "widgets_values": [123, "fixed", 12, 3.5]},
                {"id": 3, "type": "LoraLoader", "widgets_values": ["flux2_turbo.safetensors"]},
            ],
            "links": [],
            "extra": {"ds": {"scale": 0.9, "offset": [10, 20]}},
            "version": 0.4,
        })
        api_prompt_json = json.dumps({"1": {"class_type": "UNETLoader", "inputs": {"unet_name": "flux2_dev.safetensors"}}})

        with tempfile.TemporaryDirectory() as td:
            store_dir = os.path.join(td, "Store")
            r1 = store_manager.publish_workflow(
                store_dir=store_dir,
                workflow_id="",
                name="Flux Studio Base",
                category_name="Image Generation",
                subcategory_name="FLUX",
                version="v1.0",
                json_content=ui_json_v1,
                changelog="Baseline v1.0",
                description="Flux studio baseline",
                guide_md="",
                show_guide=False,
                min_vram_gb=12,
                tier="vip",
            )
            self.assertTrue(r1["success"])
            wf_id = r1["workflow"]["id"]

            # Fake existing cover & prompt showcase to verify preservation on sync/update
            cat_pre = store_manager.load_store_catalog(store_dir)
            cat_pre["workflows"][0]["cover_image"] = "assets/covers/flux-studio-base.webp"
            cat_pre["workflows"][0]["sample_prompt"] = "studio fashion portrait"
            store_manager.save_store_catalog(store_dir, cat_pre)

            # (a) Verify extra.shubz_lab stamp injected without touching ComfyUI's "version": 0.4
            stored_v1_path = os.path.join(store_dir, r1["workflow"]["versions"][0]["file"].replace("/", os.sep))
            with open(stored_v1_path, "r", encoding="utf-8") as f:
                stored_v1 = json.load(f)
            self.assertEqual(stored_v1["version"], 0.4)
            self.assertEqual(stored_v1["extra"]["shubz_lab"]["workflow_id"], wf_id)
            self.assertEqual(stored_v1["extra"]["shubz_lab"]["version"], "v1.0")

            # API-format JSON must not be altered with UI "extra" wrapper
            self.assertEqual(store_manager.stamp_workflow_json(api_prompt_json, "api-test", "v1.0"), api_prompt_json)

            # (b) Camera-only pan/zoom must detect is_identical=True cleanly
            cat_loaded = store_manager.load_store_catalog(store_dir)
            m_same = store_manager.match_incoming_workflow(
                cat_loaded, ui_json_pan_only, file_name="Totally Renamed File.json", store_dir=store_dir
            )
            self.assertTrue(m_same["matched"])
            self.assertEqual(m_same["match_reason"], "comfy_uuid")
            self.assertTrue(m_same["is_identical"])

            # (c) Modified JSON renamed on disk still matches original via ComfyUI UUID -> is_identical=False
            m_mod = store_manager.match_incoming_workflow(
                cat_loaded, ui_json_v2, file_name="Flux_Renamed_Experimental.json", store_dir=store_dir
            )
            self.assertTrue(m_mod["matched"])
            self.assertEqual(m_mod["workflow"]["id"], wf_id)
            self.assertFalse(m_mod["is_identical"])

            # (d) Save-As split with force_new=True creates separate v1.0 without overwriting original
            r_split = store_manager.publish_workflow(
                store_dir=store_dir,
                workflow_id="flux-studio-base",
                name="Flux Studio Experimental",
                category_name="Image Generation",
                subcategory_name="FLUX",
                version="v1.0",
                json_content=ui_json_v2,
                changelog="Split variant",
                description="Experimental turbo variant",
                guide_md="",
                show_guide=False,
                min_vram_gb=12,
                force_new=True,
            )
            self.assertTrue(r_split["success"])
            self.assertNotEqual(r_split["workflow"]["id"], wf_id)
            self.assertEqual(r_split["workflow"]["current_version"], "v1.0")

            # (e) Folder Sync scan detects unchanged vs modified vs brand new, and preserves cover_image + v1.0
            src_root = os.path.join(td, "1-WORKFLOWS")
            os.makedirs(os.path.join(src_root, "0-IMAGE", "FLUX"), exist_ok=True)
            with open(os.path.join(src_root, "0-IMAGE", "FLUX", "Flux Studio Base.json"), "w", encoding="utf-8") as f:
                f.write(ui_json_v2)  # Modified!
            with open(os.path.join(src_root, "0-IMAGE", "FLUX", "Brand New LTX.json"), "w", encoding="utf-8") as f:
                f.write(api_prompt_json)  # New!

            scan = store_manager.scan_folder_changes(store_dir, src_root)
            self.assertTrue(scan["success"])
            self.assertEqual(scan["summary"]["modified"], 1)
            self.assertEqual(scan["summary"]["new"], 1)
            self.assertEqual(scan["modified"][0]["workflow_id"], wf_id)
            self.assertEqual(scan["modified"][0]["suggested_version"], "v1.1")
            self.assertEqual(len(scan["missing_on_disk"]), 1)  # The split workflow is kept safe!

            sync_res = store_manager.apply_folder_sync(store_dir, src_root, [
                {"action": "update", "rel_path": scan["modified"][0]["rel_path"], "target_workflow_id": wf_id, "version": "v1.1", "changelog": "Turbo LoRA sync"},
                {"action": "new", "rel_path": scan["new"][0]["rel_path"], "suggested_id": scan["new"][0]["suggested_id"], "name": "Brand New LTX", "category_name": "Video Generation", "subcategory_name": "LTX Video"},
            ])
            self.assertTrue(sync_res["success"])
            self.assertEqual(sync_res["updated"], 1)
            self.assertEqual(sync_res["created"], 1)

            final_cat = store_manager.load_store_catalog(store_dir)
            orig_wf = next(w for w in final_cat["workflows"] if w["id"] == wf_id)
            self.assertEqual(orig_wf["current_version"], "v1.1")
            self.assertEqual(len(orig_wf["versions"]), 2)
            self.assertEqual(orig_wf["cover_image"], "assets/covers/flux-studio-base.webp")
            self.assertEqual(orig_wf["sample_prompt"], "studio fashion portrait")

    def test_16_unet_only_model_family_ignores_qwen_encoders(self):
        admin_dir = os.path.join(KIT_ROOT, "AdminPublisher")
        if not os.path.isdir(admin_dir):
            self.skipTest("AdminPublisher is local-only")
        if admin_dir not in sys.path:
            sys.path.insert(0, admin_dir)
        import ai_writer  # type: ignore
        import store_manager  # type: ignore

        boogu_with_qwen_clip = json.dumps({
            "nodes": [
                {"id": 1, "type": "UNETLoader", "widgets_values": ["boogu_image_turbo_fp8_scaled.safetensors"]},
                {"id": 2, "type": "CLIPLoader", "widgets_values": ["qwen3vl_8b_fp8_scaled.safetensors", "lumina2"]},
                {"id": 3, "type": "VAELoader", "widgets_values": ["ae.safetensors"]},
            ],
            "version": 0.4,
        })
        meta = ai_writer.extract_workflow_metadata(boogu_with_qwen_clip)
        self.assertEqual(meta["base_models"], ["boogu_image_turbo_fp8_scaled.safetensors"])
        self.assertIn("qwen3vl_8b_fp8_scaled.safetensors", meta["models"])

        cls = store_manager.classify_workflow(["0-IMAGE"], "Custom Studio Render", meta["models"], base_models=meta["base_models"])
        self.assertNotEqual(cls["model_family"], "Qwen")
        self.assertEqual(cls["model_subfamily"], "Boogu Image")
        self.assertNotIn("Qwen", cls["tags"])

        # True Qwen Diffusion UNET must still classify cleanly under Qwen
        qwen_img = json.dumps({
            "nodes": [
                {"id": 1, "type": "UNETLoader", "widgets_values": ["qwen_image_2.1_bf16.safetensors"]},
                {"id": 2, "type": "CLIPLoader", "widgets_values": ["qwen3vl_8b_int8_convrot.safetensors"]},
            ],
            "version": 0.4,
        })
        qmeta = ai_writer.extract_workflow_metadata(qwen_img)
        self.assertEqual(qmeta["base_models"], ["qwen_image_2.1_bf16.safetensors"])
        qcls = store_manager.classify_workflow(["4-FACESWAP"], "Portrait Swap", qmeta["models"], base_models=qmeta["base_models"])
        self.assertEqual(qcls["model_family"], "Qwen")
        self.assertIn("Qwen", qcls["tags"])

    def test_17_user_center_store_feed_covers_and_tiers(self):
        """Verify User Center Store feed (tiers, model families, VIP gate, temp cover caching) stays clean."""
        from PIL import Image  # type: ignore

        admin_dir = os.path.join(KIT_ROOT, "AdminPublisher")
        if not os.path.isdir(admin_dir):
            self.skipTest("AdminPublisher is local-only")
        if admin_dir not in sys.path:
            sys.path.insert(0, admin_dir)
        import store_manager  # type: ignore

        prev_upd_cache = updates_manager.UPDATES_CACHE_PATH
        prev_wf_cache = updates_manager.WORKFLOWS_CATALOG_CACHE_PATH
        prev_inst_wf = updates_manager.INSTALLED_WORKFLOWS_PATH
        prev_thumb_dir = updates_manager.STORE_THUMBS_CACHE_DIR

        with tempfile.TemporaryDirectory() as td:
            store_dir = os.path.join(td, "WorkflowStore")
            lab_root = os.path.join(td, "ClientComfy")
            os.makedirs(os.path.join(lab_root, "ComfyUI", "models"), exist_ok=True)
            open(os.path.join(lab_root, "ComfyUI", "main.py"), "w").close()

            updates_manager.UPDATES_CACHE_PATH = os.path.join(td, ".updates_cache.json")
            updates_manager.WORKFLOWS_CATALOG_CACHE_PATH = os.path.join(td, ".workflows_catalog_cache.json")
            updates_manager.INSTALLED_WORKFLOWS_PATH = os.path.join(td, "installed_workflows.json")
            updates_manager.STORE_THUMBS_CACHE_DIR = os.path.join(td, "thumbs")

            try:
                wf_flux = json.dumps({"nodes": [{"type": "UNETLoader", "widgets_values": ["flux1-dev.safetensors"]}]})
                wf_wan = json.dumps({"nodes": [{"type": "UNETLoader", "widgets_values": ["wan2.2_t2v_14b_fp8.safetensors"]}]})
                r_std = store_manager.publish_workflow(
                    store_dir=store_dir, workflow_id="flux-pro", name="Flux Pro",
                    category_name="Image Generation", subcategory_name="FLUX",
                    version="v1.0", json_content=wf_flux,
                    changelog="Initial FLUX pro", description="Editorial FLUX workflow",
                    guide_md="# Guide\nRun 28 steps.", show_guide=True, min_vram_gb=8,
                    tier="standard",
                )
                r_vip = store_manager.publish_workflow(
                    store_dir=store_dir, workflow_id="vip-wan", name="VIP Wan Motion",
                    category_name="Video Generation", subcategory_name="Wan 2.2",
                    version="v1.0", json_content=wf_wan,
                    changelog="VIP motion workflow", description="Wan motion engine",
                    guide_md="", show_guide=False, min_vram_gb=12,
                    tier="vip", requires_key=True,
                )
                r_xxx = store_manager.publish_workflow(
                    store_dir=store_dir, workflow_id="adult-clip", name="Adult Clip",
                    category_name="VIP / Adult (XXX)", subcategory_name="XXX Video",
                    version="v1.0", json_content=wf_wan,
                    changelog="Adult tier workflow", description="Adult video clip",
                    guide_md="", show_guide=False, min_vram_gb=12,
                    tier="xxx",
                )
                self.assertTrue(r_std["success"] and r_vip["success"] and r_xxx["success"])

                # Save a 1600x900 sample cover image via store_manager.save_workflow_cover
                buf = io.BytesIO()
                Image.new("RGB", (1600, 900), color=(40, 24, 90)).save(buf, format="WEBP")
                cov_res = store_manager.save_workflow_cover(store_dir, "flux-pro", buf.getvalue())
                self.assertTrue(cov_res["success"])

                cat_path = os.path.join(store_dir, "workflows_catalog.json")
                feed_locked = updates_manager.fetch_updates_feed(manifest_url=cat_path, access_key="", include_xxx=False)
                self.assertTrue(feed_locked["success"])
                self.assertFalse(feed_locked["has_access_key"])
                self.assertFalse(feed_locked["include_xxx"])
                wmap = {w["id"]: w for w in feed_locked["store_workflows"]}
                self.assertFalse(wmap["flux-pro"]["vip_locked"])
                self.assertEqual(wmap["flux-pro"]["model_family"], "FLUX")
                self.assertTrue(wmap["vip-wan"]["vip_locked"])
                self.assertEqual(wmap["adult-clip"]["tier"], "xxx")

                # Blocked install without VIP key
                blocked = updates_manager.install_single_workflow(lab_root, wmap["vip-wan"], access_key="")
                self.assertFalse(blocked["success"])

                # Unlocked feed + install with VIP key
                feed_vip = updates_manager.fetch_updates_feed(manifest_url=cat_path, access_key="vip-secret-123", include_xxx=True)
                self.assertTrue(feed_vip["has_access_key"])
                self.assertTrue(feed_vip["include_xxx"])
                vip_wf = next(w for w in feed_vip["store_workflows"] if w["id"] == "vip-wan")
                self.assertFalse(vip_wf["vip_locked"])
                ok_inst = updates_manager.install_single_workflow(lab_root, vip_wf, access_key="vip-secret-123")
                self.assertTrue(ok_inst["success"])

                # Cached thumbnail resizing stays out of master LabCenter directory
                thumb_bytes, thumb_mime = updates_manager.get_cached_cover(store_dir, "assets/covers/flux-pro.webp", width=420)
                self.assertEqual(thumb_mime, "image/webp")
                with Image.open(io.BytesIO(thumb_bytes)) as tim:
                    self.assertEqual(tim.width, 420)
                self.assertFalse(os.path.exists(os.path.join(LABCENTER_DIR, ".thumb_cache")))
            finally:
                updates_manager.UPDATES_CACHE_PATH = prev_upd_cache
                updates_manager.WORKFLOWS_CATALOG_CACHE_PATH = prev_wf_cache
                updates_manager.INSTALLED_WORKFLOWS_PATH = prev_inst_wf
                updates_manager.STORE_THUMBS_CACHE_DIR = prev_thumb_dir

    def test_18_user_data_isolation_folder_index_and_drives(self):
        """Verify user_data auto-migration, subfolder collision safety, async indexing & mounted drive enumeration."""
        import time

        with tempfile.TemporaryDirectory() as td:
            # 1. Auto-migration of legacy root file into user_data/
            legacy_root = os.path.join(td, "LabCenter")
            os.makedirs(legacy_root, exist_ok=True)
            legacy_file = os.path.join(legacy_root, "locations.json")
            with open(legacy_file, "w", encoding="utf-8") as f:
                json.dump({"locations": [{"id": "loc-default", "path": td}]}, f)
            migrated = lab_ops.resolve_user_data_file("locations.json", legacy_root)
            self.assertEqual(os.path.normcase(migrated), os.path.normcase(os.path.join(legacy_root, "user_data", "locations.json")))
            self.assertTrue(os.path.isfile(migrated))
            self.assertFalse(os.path.exists(legacy_file))

            # 2. Subfolder-aware index prevents filename collision overwrites + async startup indexing works
            prev_loc = lm.LOCATIONS_FILE
            models_dir = os.path.join(td, "ComfyModels")
            os.makedirs(os.path.join(models_dir, "checkpoints"), exist_ok=True)
            os.makedirs(os.path.join(models_dir, "loras"), exist_ok=True)
            with open(os.path.join(models_dir, "checkpoints", "shared.safetensors"), "wb") as f:
                f.write(b"A" * 1024)
            with open(os.path.join(models_dir, "loras", "shared.safetensors"), "wb") as f:
                f.write(b"B" * 2048)

            try:
                lm.LOCATIONS_FILE = os.path.join(td, "user_data", "locations.json")
                mgr = lm.LocationsManager(models_dir, async_index=True)
                for _ in range(40):
                    if mgr._indexes.get("loc-default"):
                        break
                    time.sleep(0.05)

                hit_ckpt = mgr.scan_model("checkpoints", "shared.safetensors")
                hit_lora = mgr.scan_model("loras", "shared.safetensors")
                self.assertEqual(hit_ckpt["bytes"], 1024)
                self.assertEqual(hit_lora["bytes"], 2048)
                self.assertIn("checkpoints", hit_ckpt["path"].lower())
                self.assertIn("loras", hit_lora["path"].lower())

                # Verify mounted drives detection is non-empty
                drives = lm._list_mounted_drives()
                self.assertTrue(len(drives) >= 1)
            finally:
                lm.LOCATIONS_FILE = prev_loc

    def test_19_windows_installer_and_launcher_e2e(self):
        """Verify silent Windows Setup.exe installs into a mock ComfyUI, preserves user_data, syncs node & passes launcher check."""
        import subprocess

        dist_dir = os.path.join(KIT_ROOT, "dist")
        setup_exe = None
        if os.path.isdir(dist_dir):
            exes = sorted(fn for fn in os.listdir(dist_dir) if fn.startswith("ComfyUI-Lab-Center-Setup-") and fn.endswith(".exe"))
            if exes:
                setup_exe = os.path.join(dist_dir, exes[-1])
        if not setup_exe or not os.path.isfile(setup_exe):
            self.skipTest("Built Setup.exe not present in dist/")

        with tempfile.TemporaryDirectory() as td:
            mock_comfy = os.path.join(td, "MockComfy")
            os.makedirs(os.path.join(mock_comfy, "App", "ComfyUI", "custom_nodes"), exist_ok=True)
            os.makedirs(os.path.join(mock_comfy, "App", "python_embeded"), exist_ok=True)
            open(os.path.join(mock_comfy, "App", "ComfyUI", "main.py"), "w").close()
            open(os.path.join(mock_comfy, "App", "python_embeded", "python.exe"), "w").close()

            # Pre-seed user_data\hf_token.txt to prove installer preserves user state on upgrade
            ud_dir = os.path.join(mock_comfy, "LabCenter", "user_data")
            os.makedirs(ud_dir, exist_ok=True)
            tok_path = os.path.join(ud_dir, "hf_token.txt")
            with open(tok_path, "w", encoding="utf-8") as f:
                f.write("hf_preserve_me\n")

            proc = subprocess.run(
                [setup_exe, "/S", "--no-shortcuts", f"/D={mock_comfy}"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, f"Silent setup failed: {proc.stdout} {proc.stderr}")
            self.assertTrue(os.path.isfile(os.path.join(mock_comfy, "COMFYUI-LAB.bat")))
            self.assertTrue(os.path.isfile(os.path.join(mock_comfy, "ComfyUI-Lab-Center.exe")))
            self.assertTrue(os.path.isfile(os.path.join(mock_comfy, "LabCenter", "server.py")))
            self.assertTrue(
                os.path.isfile(os.path.join(mock_comfy, "App", "ComfyUI", "custom_nodes", "z_ComfyUI_Lab_SmartDownloader", "__init__.py"))
            )
            with open(tok_path, "r", encoding="utf-8") as f:
                self.assertEqual(f.read().strip(), "hf_preserve_me")

            chk = subprocess.run(
                [os.path.join(mock_comfy, "ComfyUI-Lab-Center.exe"), "--check-only"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(chk.returncode, 0, f"Launcher check failed: {chk.stdout} {chk.stderr}")


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestLabCenterCore)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
