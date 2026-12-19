# Scene contract: fallen-star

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
