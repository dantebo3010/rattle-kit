import copy
import json
import tempfile
import unittest
from pathlib import Path

from rattle_kit.cli import main
from rattle_kit.scene import (
    DEFAULT_SCENE, apply_overrides, generate_script, png_dimensions,
    run_render, scaffold_scene, validate_scene,
)


class SceneValidationTests(unittest.TestCase):
    def codes(self, spec, base=Path(".")):
        return {f["code"] for f in validate_scene(spec, base)}

    def test_default_scene_is_valid(self):
        self.assertEqual(validate_scene(copy.deepcopy(DEFAULT_SCENE), Path(".")), [])

    def test_missing_seed_and_unknown_keys_flagged(self):
        spec = copy.deepcopy(DEFAULT_SCENE)
        del spec["seed"]
        spec["bogus"] = 1
        spec["render"]["samplez"] = 4
        codes = self.codes(spec)
        self.assertIn("missing-seed", codes)
        self.assertIn("unknown-key", codes)

    def test_out_of_bounds_knobs_flagged(self):
        spec = copy.deepcopy(DEFAULT_SCENE)
        spec["render"]["resolution"] = [8, 99999]
        spec["render"]["samples"] = 0
        spec["render"]["engine"] = "luxcore"
        codes = self.codes(spec)
        self.assertTrue({"resolution-out-of-bounds", "bad-samples", "bad-engine"} <= codes)

    def test_missing_texture_and_material_flagged(self):
        spec = copy.deepcopy(DEFAULT_SCENE)
        spec["materials"]["Snow"]["texture"] = "nope.png"
        spec["objects"][0]["material"] = "Ghost"
        codes = self.codes(spec)
        self.assertTrue({"missing-texture", "unknown-material"} <= codes)


class ScriptGenerationTests(unittest.TestCase):
    def test_deterministic_same_spec_same_script(self):
        a = generate_script(copy.deepcopy(DEFAULT_SCENE), "/tmp/frame.png")
        b = generate_script(copy.deepcopy(DEFAULT_SCENE), "/tmp/frame.png")
        self.assertEqual(a, b)
        self.assertIn("scene.cycles.seed = 42", a)
        self.assertIn("scene.cycles.samples = 32", a)

    def test_overrides_change_script_not_original(self):
        spec = apply_overrides(copy.deepcopy(DEFAULT_SCENE), samples=128,
                               resolution=[320, 180], seed=7,
                               denoising=True, engine="eevee")
        script = generate_script(spec, "/tmp/f.png")
        self.assertIn("BLENDER_EEVEE", script)
        self.assertIn("resolution_x = 320", script)
        self.assertEqual(DEFAULT_SCENE["render"]["samples"], 32)

    def test_png_dimensions_reads_ihdr(self):
        import struct
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.png"
            p.write_bytes(b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13)
                          + b"IHDR" + struct.pack(">II", 640, 360))
            self.assertEqual(png_dimensions(p), (640, 360))
            p.write_bytes(b"not a png")
            self.assertIsNone(png_dimensions(p))


class RenderPathTests(unittest.TestCase):
    def test_missing_blender_writes_script_exit_3(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            scaffold_scene(root)
            report = run_render(copy.deepcopy(DEFAULT_SCENE), root,
                                root / "frame.png", root / "blender_scene.py",
                                blender="")
            self.assertEqual(report["status"], "blender-missing")
            self.assertIn("blender -b -P", report["run_it_yourself"])
            self.assertTrue((root / "blender_scene.py").is_file())

    def test_cli_scene_init_check_render(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "proj"
            self.assertEqual(main(["scene", "init", str(root)]), 0)
            self.assertEqual(main(["scene", "check", str(root / "scene.json")]), 0)
            code = main(["render", str(root / "scene.json"),
                         "--samples", "4", "--resolution", "64x64"])
            self.assertIn(code, (0, 3))  # rendered, or blender absent here
            spec = json.loads((root / "scene.json").read_text())
            spec["seed"] = -1
            (root / "scene.json").write_text(json.dumps(spec))
            self.assertEqual(main(["scene", "check", str(root / "scene.json")]), 1)
            self.assertEqual(main(["render", str(root / "scene.json")]), 1)


if __name__ == "__main__":
    unittest.main()
