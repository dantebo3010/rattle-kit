"""Contract-first Blender scene specs and deterministic render scripts.

The pattern, verified Dec 1, 2026 in the rust-blender-proof: an
orchestrator generates a Blender Python script and runs headless
Blender, which renders with Cycles or Eevee. Here the orchestrator is
rattle-kit and the scene is a contract: scene.json states what will be
rendered, scene-contract.md states what the render must guarantee
(resolution, deterministic seed, no missing textures), and
`scene check` validates the spec before any render time is spent.

Honest limits: this validates the spec, not the image. Deterministic
means same spec + same seed generates the identical script; Cycles
itself is seeded but pixel-identical output across Blender versions
or hardware is not guaranteed.
"""

from __future__ import annotations

import json
import math
import shutil
import struct
import subprocess
import time
from pathlib import Path

ENGINES = ("cycles", "eevee")
OBJECT_TYPES = ("sphere", "plane", "cube", "cylinder", "cone", "torus")
LIGHT_TYPES = ("sun", "point", "area", "spot")
VIEW_TRANSFORMS = ("AgX", "Filmic", "Standard", "Raw", "False Color")

_TOP_KEYS = {"name", "seed", "render", "camera", "lights", "materials", "objects"}
_RENDER_KEYS = {"engine", "resolution", "samples", "denoising", "colour_management", "output"}
_CAMERA_KEYS = {"location", "rotation_degrees", "focal_length"}
_LIGHT_KEYS = {"name", "type", "location", "energy", "color"}
_MATERIAL_KEYS = {
    "base_color", "roughness", "metallic",
    "emission_color", "emission_strength", "texture",
}
_OBJECT_KEYS = {
    "name", "type", "location", "rotation_degrees", "scale",
    "radius", "size", "material",
}

DEFAULT_SCENE = {
    "name": "fallen-star",
    "seed": 42,
    "render": {
        "engine": "cycles",
        "resolution": [640, 360],
        "samples": 32,
        "denoising": False,
        "colour_management": "AgX",
        "output": "frame.png",
    },
    "camera": {
        "location": [3.0, -4.0, 2.5],
        "rotation_degrees": [65.0, 0.0, 37.0],
        "focal_length": 50.0,
    },
    "lights": [
        {"name": "Sun", "type": "sun", "location": [5.0, -5.0, 10.0],
         "energy": 3.0, "color": [1.0, 1.0, 1.0]},
    ],
    "materials": {
        "StarGlow": {
            "base_color": [1.0, 0.85, 0.4, 1.0],
            "roughness": 0.4,
            "emission_color": [1.0, 0.75, 0.25, 1.0],
            "emission_strength": 2.0,
        },
        "Snow": {"base_color": [0.95, 0.97, 1.0, 1.0], "roughness": 0.9},
    },
    "objects": [
        {"name": "Star", "type": "sphere", "radius": 0.5,
         "location": [0.0, 0.0, 0.5], "material": "StarGlow"},
        {"name": "Snow", "type": "plane", "size": 10.0,
         "location": [0.0, 0.0, 0.0], "material": "Snow"},
    ],
}

CONTRACT_TEMPLATE = """# Scene contract: {name}

## Requires
- scene.json validates with `rattle-kit scene check` (no errors).
- Every texture path in the spec exists before rendering.
- A deterministic seed is present in the spec.

## Ensures
- Output PNG dimensions equal the spec resolution exactly.
- Same spec + same seed generates the identical Blender script.
- Render settings used are the spec's, plus only the fine-tuning
  overrides named on the command line.

## Assumptions
- Blender is installed for rendering; without it, only the script
  is generated and no image is claimed.
- Cycles is seeded, but pixel-identical output across Blender
  versions or hardware is not guaranteed.
- Denoising needs a Blender build with OpenImageDenoiser; some
  distro builds lack it and the script disables denoising there.

## Failure modes
- Missing texture or unknown key: check fails before render.
- Blender absent: script written, exit code 3, no PNG claimed.
- Output dimensions differ from spec: render reports failure.
"""


class SceneError(Exception):
    pass


def load_scene(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SceneError(f"cannot read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise SceneError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise SceneError(f"{path}: top level must be a JSON object")
    return data


def _finding(findings, code, where, message, severity="error"):
    findings.append(
        {"code": code, "path": where, "message": message, "severity": severity}
    )


def _unknown(findings, obj, allowed, where):
    if isinstance(obj, dict):
        for key in sorted(set(obj) - allowed):
            _finding(findings, "unknown-key", f"{where}.{key}",
                     f"unknown key {key!r} (typo? it would be ignored)")


def _vec(findings, value, where, lengths):
    if (not isinstance(value, list) or len(value) not in lengths
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                       for v in value)):
        _finding(findings, "bad-vector", where,
                 f"must be a list of {sorted(lengths)} numbers")
        return False
    return True


def validate_scene(spec: dict, base_dir: Path) -> list[dict]:
    """Return findings; empty means the spec satisfies the contract."""
    findings: list[dict] = []
    _unknown(findings, spec, _TOP_KEYS, "scene")

    seed = spec.get("seed")
    if seed is None:
        _finding(findings, "missing-seed", "scene.seed",
                 "seed is required: renders must be deterministic")
    elif not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        _finding(findings, "bad-seed", "scene.seed",
                 "seed must be a non-negative integer")

    render = spec.get("render")
    if not isinstance(render, dict):
        _finding(findings, "missing-render", "scene.render",
                 "render settings object is required")
        render = {}
    _unknown(findings, render, _RENDER_KEYS, "scene.render")
    engine = render.get("engine", "cycles")
    if engine not in ENGINES:
        _finding(findings, "bad-engine", "scene.render.engine",
                 f"engine must be one of {ENGINES}, got {engine!r}")
    res = render.get("resolution")
    if (not isinstance(res, list) or len(res) != 2
            or not all(isinstance(v, int) and not isinstance(v, bool) for v in res)):
        _finding(findings, "bad-resolution", "scene.render.resolution",
                 "resolution must be [width, height] integers")
    elif not all(16 <= v <= 16384 for v in res):
        _finding(findings, "resolution-out-of-bounds", "scene.render.resolution",
                 "each dimension must be between 16 and 16384")
    samples = render.get("samples", 32)
    if (not isinstance(samples, int) or isinstance(samples, bool)
            or not 1 <= samples <= 100000):
        _finding(findings, "bad-samples", "scene.render.samples",
                 "samples must be an integer between 1 and 100000")
    if "denoising" in render and not isinstance(render["denoising"], bool):
        _finding(findings, "bad-denoising", "scene.render.denoising",
                 "denoising must be true or false")
    view = render.get("colour_management", "AgX")
    if view not in VIEW_TRANSFORMS:
        _finding(findings, "bad-colour-management",
                 "scene.render.colour_management",
                 f"must be one of {VIEW_TRANSFORMS}, got {view!r}")

    camera = spec.get("camera", {})
    if not isinstance(camera, dict):
        _finding(findings, "bad-camera", "scene.camera", "camera must be an object")
        camera = {}
    _unknown(findings, camera, _CAMERA_KEYS, "scene.camera")
    if "location" in camera:
        _vec(findings, camera["location"], "scene.camera.location", {3})
    if "rotation_degrees" in camera:
        _vec(findings, camera["rotation_degrees"],
             "scene.camera.rotation_degrees", {3})
    focal = camera.get("focal_length", 50.0)
    if not isinstance(focal, (int, float)) or not 1 <= focal <= 1000:
        _finding(findings, "bad-focal-length", "scene.camera.focal_length",
                 "focal_length must be between 1 and 1000 mm")

    materials = spec.get("materials", {})
    if not isinstance(materials, dict):
        _finding(findings, "bad-materials", "scene.materials",
                 "materials must be an object")
        materials = {}
    for name in sorted(materials):
        mat = materials[name]
        where = f"scene.materials.{name}"
        if not isinstance(mat, dict):
            _finding(findings, "bad-material", where, "material must be an object")
            continue
        _unknown(findings, mat, _MATERIAL_KEYS, where)
        if "base_color" in mat and _vec(findings, mat["base_color"],
                                        f"{where}.base_color", {3, 4}):
            if not all(0.0 <= v <= 1.0 for v in mat["base_color"]):
                _finding(findings, "colour-out-of-range", f"{where}.base_color",
                         "colour channels must be between 0 and 1")
        for knob in ("roughness", "metallic"):
            if knob in mat and (not isinstance(mat[knob], (int, float))
                                or not 0.0 <= mat[knob] <= 1.0):
                _finding(findings, f"bad-{knob}", f"{where}.{knob}",
                         f"{knob} must be between 0 and 1")
        texture = mat.get("texture")
        if texture is not None and not (base_dir / str(texture)).is_file():
            _finding(findings, "missing-texture", f"{where}.texture",
                     f"texture file not found: {texture}")

    lights = spec.get("lights", [])
    if not isinstance(lights, list):
        _finding(findings, "bad-lights", "scene.lights", "lights must be a list")
        lights = []
    for i, light in enumerate(lights):
        where = f"scene.lights[{i}]"
        if not isinstance(light, dict):
            _finding(findings, "bad-light", where, "light must be an object")
            continue
        _unknown(findings, light, _LIGHT_KEYS, where)
        if light.get("type", "sun") not in LIGHT_TYPES:
            _finding(findings, "bad-light-type", f"{where}.type",
                     f"type must be one of {LIGHT_TYPES}")
        energy = light.get("energy", 1.0)
        if not isinstance(energy, (int, float)) or energy < 0:
            _finding(findings, "bad-energy", f"{where}.energy",
                     "energy must be a non-negative number")

    objects = spec.get("objects")
    if not isinstance(objects, list) or not objects:
        _finding(findings, "missing-objects", "scene.objects",
                 "at least one object is required")
        objects = objects if isinstance(objects, list) else []
    seen: set[str] = set()
    for i, obj in enumerate(objects):
        where = f"scene.objects[{i}]"
        if not isinstance(obj, dict):
            _finding(findings, "bad-object", where, "object must be an object")
            continue
        _unknown(findings, obj, _OBJECT_KEYS, where)
        name = obj.get("name")
        if not name:
            _finding(findings, "missing-name", f"{where}.name",
                     "every object needs a name")
        elif name in seen:
            _finding(findings, "duplicate-name", f"{where}.name",
                     f"duplicate object name {name!r}")
        else:
            seen.add(name)
        if obj.get("type") not in OBJECT_TYPES:
            _finding(findings, "bad-object-type", f"{where}.type",
                     f"type must be one of {OBJECT_TYPES}, got {obj.get('type')!r}")
        if "location" in obj:
            _vec(findings, obj["location"], f"{where}.location", {3})
        mat = obj.get("material")
        if mat is not None and mat not in materials:
            _finding(findings, "unknown-material", f"{where}.material",
                     f"material {mat!r} is not defined in scene.materials")
    return findings


def apply_overrides(spec: dict, samples=None, resolution=None, seed=None,
                    denoising=None, engine=None) -> dict:
    """Return a copy of spec with fine-tuning overrides applied."""
    spec = json.loads(json.dumps(spec))
    render = spec.setdefault("render", {})
    if samples is not None:
        render["samples"] = samples
    if resolution is not None:
        render["resolution"] = list(resolution)
    if denoising is not None:
        render["denoising"] = denoising
    if engine is not None:
        render["engine"] = engine
    if seed is not None:
        spec["seed"] = seed
    return spec


def _f(value) -> str:
    return repr(float(value))


def _tuple(values, default_last=None) -> str:
    vals = [float(v) for v in values]
    if default_last is not None and len(vals) == 3:
        vals.append(float(default_last))
    return "(" + ", ".join(repr(v) for v in vals) + ")"


_PRIMITIVES = {
    "sphere": "bpy.ops.mesh.primitive_uv_sphere_add(radius={radius}, location={loc})",
    "plane": "bpy.ops.mesh.primitive_plane_add(size={size}, location={loc})",
    "cube": "bpy.ops.mesh.primitive_cube_add(size={size}, location={loc})",
    "cylinder": "bpy.ops.mesh.primitive_cylinder_add(radius={radius}, depth={size}, location={loc})",
    "cone": "bpy.ops.mesh.primitive_cone_add(radius1={radius}, depth={size}, location={loc})",
    "torus": "bpy.ops.mesh.primitive_torus_add(major_radius={radius}, location={loc})",
}


def generate_script(spec: dict, output_path: str) -> str:
    """Deterministic Blender Python for spec. Same spec+seed, same script."""
    render = spec.get("render", {})
    engine = render.get("engine", "cycles")
    width, height = render.get("resolution", [640, 360])
    lines = [
        "# Generated by rattle-kit render. Do not edit; edit scene.json.",
        f"# scene={spec.get('name', 'unnamed')} seed={spec.get('seed')}",
        "import bpy",
        "import math",
        "",
        "bpy.ops.object.select_all(action='SELECT')",
        "bpy.ops.object.delete(use_global=False)",
        "",
    ]
    materials = spec.get("materials", {})
    for name in sorted(materials):
        mat = materials[name]
        lines += [
            f"mat = bpy.data.materials.new(name={name!r})",
            "mat.use_nodes = True",
            "bsdf = mat.node_tree.nodes['Principled BSDF']",
        ]
        if "base_color" in mat:
            lines.append(
                f"bsdf.inputs['Base Color'].default_value = "
                f"{_tuple(mat['base_color'], 1.0)}")
        if "roughness" in mat:
            lines.append(
                f"bsdf.inputs['Roughness'].default_value = {_f(mat['roughness'])}")
        if "metallic" in mat:
            lines.append(
                f"bsdf.inputs['Metallic'].default_value = {_f(mat['metallic'])}")
        if "emission_color" in mat:
            # Blender 4.x name; older builds call it 'Emission'.
            lines += [
                "try:",
                f"    bsdf.inputs['Emission Color'].default_value = "
                f"{_tuple(mat['emission_color'], 1.0)}",
                "except KeyError:",
                f"    bsdf.inputs['Emission'].default_value = "
                f"{_tuple(mat['emission_color'], 1.0)}",
            ]
        if "emission_strength" in mat:
            lines.append(
                f"bsdf.inputs['Emission Strength'].default_value = "
                f"{_f(mat['emission_strength'])}")
        lines.append(f"materials_{name} = mat")
        lines.append("")

    for obj in spec.get("objects", []):
        loc = _tuple(obj.get("location", [0, 0, 0]))
        call = _PRIMITIVES[obj["type"]].format(
            radius=_f(obj.get("radius", 0.5)),
            size=_f(obj.get("size", 1.0)),
            loc=loc,
        )
        lines.append(call)
        lines.append("obj = bpy.context.active_object")
        lines.append(f"obj.name = {obj['name']!r}")
        if "rotation_degrees" in obj:
            rot = ", ".join(
                f"math.radians({_f(v)})" for v in obj["rotation_degrees"])
            lines.append(f"obj.rotation_euler = ({rot})")
        if "scale" in obj:
            lines.append(f"obj.scale = {_tuple(obj['scale'])}")
        if obj.get("material"):
            lines.append(f"obj.data.materials.append(materials_{obj['material']})")
        lines.append("")

    for light in spec.get("lights", []):
        ltype = light.get("type", "sun").upper()
        loc = _tuple(light.get("location", [0, 0, 5]))
        lines.append(f"bpy.ops.object.light_add(type={ltype!r}, location={loc})")
        lines.append("light = bpy.context.active_object")
        if light.get("name"):
            lines.append(f"light.name = {light['name']!r}")
        lines.append(f"light.data.energy = {_f(light.get('energy', 1.0))}")
        if "color" in light:
            lines.append(f"light.data.color = {_tuple(light['color'])}")
        lines.append("")

    camera = spec.get("camera", {})
    loc = _tuple(camera.get("location", [3, -4, 2.5]))
    rot = ", ".join(
        f"math.radians({_f(v)})"
        for v in camera.get("rotation_degrees", [65, 0, 37]))
    lines += [
        f"bpy.ops.object.camera_add(location={loc})",
        "cam = bpy.context.active_object",
        f"cam.rotation_euler = ({rot})",
        f"cam.data.lens = {_f(camera.get('focal_length', 50.0))}",
        "bpy.context.scene.camera = cam",
        "",
        "scene = bpy.context.scene",
    ]
    if engine == "cycles":
        lines += [
            "scene.render.engine = 'CYCLES'",
            f"scene.cycles.samples = {int(render.get('samples', 32))}",
            f"scene.cycles.seed = {int(spec.get('seed', 0))}",
            "try:",
            f"    scene.cycles.use_denoising = {bool(render.get('denoising', False))!r}",
            "except Exception:",
            "    pass  # distro builds may lack OpenImageDenoiser",
        ]
    else:
        lines += [
            "try:",
            "    scene.render.engine = 'BLENDER_EEVEE_NEXT'",
            "except TypeError:",
            "    scene.render.engine = 'BLENDER_EEVEE'",
            f"scene.eevee.taa_render_samples = {int(render.get('samples', 32))}",
        ]
    lines += [
        f"scene.render.resolution_x = {int(width)}",
        f"scene.render.resolution_y = {int(height)}",
        "scene.render.resolution_percentage = 100",
        f"scene.view_settings.view_transform = "
        f"{render.get('colour_management', 'AgX')!r}",
        f"scene.render.filepath = {output_path!r}",
        "scene.render.image_settings.file_format = 'PNG'",
        "bpy.ops.render.render(write_still=True)",
        f"print('RENDER_DONE', {output_path!r})",
        "",
    ]
    return "\n".join(lines)


def png_dimensions(path: Path):
    """(width, height) from the PNG IHDR, or None if not a PNG."""
    try:
        head = path.read_bytes()[:24]
    except OSError:
        return None
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", head[16:24])


def scaffold_scene(target: Path, force: bool = False) -> list[Path]:
    if target.exists() and any(target.iterdir()) and not force:
        raise FileExistsError(
            f"{target} is not empty; pass --force to scaffold anyway")
    target.mkdir(parents=True, exist_ok=True)
    scene_path = target / "scene.json"
    contract_path = target / "scene-contract.md"
    scene_path.write_text(json.dumps(DEFAULT_SCENE, indent=2) + "\n",
                          encoding="utf-8")
    contract_path.write_text(
        CONTRACT_TEMPLATE.format(name=DEFAULT_SCENE["name"]), encoding="utf-8")
    return [scene_path, contract_path]


def run_render(spec: dict, scene_dir: Path, output: Path, script_path: Path,
               blender: str | None = None) -> dict:
    """Generate script; render headless if blender exists.

    Returns report dict. status: rendered | blender-missing | failed.
    """
    script = generate_script(spec, str(output))
    script_path.write_text(script, encoding="utf-8")
    report = {
        "scene": spec.get("name"),
        "seed": spec.get("seed"),
        "engine": spec.get("render", {}).get("engine", "cycles"),
        "resolution": spec.get("render", {}).get("resolution"),
        "samples": spec.get("render", {}).get("samples"),
        "script": str(script_path),
        "output": str(output),
    }
    if blender is None:
        blender = shutil.which("blender")
    if not blender:
        report["status"] = "blender-missing"
        report["run_it_yourself"] = f"blender -b -P {script_path}"
        return report
    start = time.monotonic()
    proc = subprocess.run(
        [blender, "-b", "--factory-startup", "-P", str(script_path)],
        capture_output=True, text=True, cwd=str(scene_dir),
    )
    report["render_seconds"] = round(time.monotonic() - start, 2)
    dims = png_dimensions(output)
    report["png_dimensions"] = list(dims) if dims else None
    expected = tuple(spec.get("render", {}).get("resolution", []))
    if proc.returncode != 0 or dims is None:
        report["status"] = "failed"
        report["blender_tail"] = (proc.stdout + proc.stderr)[-2000:]
    elif dims != expected:
        report["status"] = "failed"
        report["error"] = f"PNG is {dims}, spec resolution is {expected}"
    else:
        report["status"] = "rendered"
    return report
