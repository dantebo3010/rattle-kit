# Fallen star example

The Dec 1, 2026 rust-blender-proof scene, as a contract-first spec:
a glowing sphere on a snow plane, sun light, Cycles, 640x360,
32 samples, seed 42.

```sh
rattle-kit scene check examples/scene/scene.json
rattle-kit render examples/scene/scene.json
rattle-kit render examples/scene/scene.json --samples 128 --denoise
```

Without Blender on PATH, render writes `blender_scene.py` and exits 3
with the exact command to run. Fine-tuning knobs live in
`scene.json` under `render` (resolution, samples, denoising, engine,
colour management) and every one can be overridden per render.
