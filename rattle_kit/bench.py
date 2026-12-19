"""Benchmark harness: same spec, several implementations, one winner.

The correctness gate comes first. Every implementation runs on every
input size and its output is compared against the first entry; if any
output differs, the run fails and no speedup is claimed. Speed numbers
for code that computes the wrong thing are worse than useless, which
is the whole point of contract-first development.

Config is JSON (or TOML on Python 3.11+):

    {
      "name": "checksum",
      "sizes": [1000, 100000],
      "repeats": 5,
      "warmup": 1,
      "implementations": [
        {"name": "naive", "python": "checksum:naive"},
        {"name": "fast",  "python": "checksum:fast"},
        {"name": "cli",   "command": ["./parser", "--size", "{size}"]}
      ]
    }

A ``python`` entry names ``module:function``; the function is called
with the size (an int) and must return a JSON-serializable value (or
anything with a stable repr). The config file's directory is added to
sys.path so sibling modules import cleanly.

A ``command`` entry is an argv list (or a shell string); ``{size}``
is substituted in each argument and stdout, stripped, is the output.
Only run configs you trust: commands execute with your privileges.

Timing uses time.perf_counter, repeats each implementation, and
reports median and min. Throughput is size / median seconds, in
whatever unit your size means (bytes, records, tokens). Speedup is
versus the first implementation. No network, no dependencies.
"""

from __future__ import annotations

import importlib
import json
import shlex
import statistics
import subprocess
import sys
import time
from pathlib import Path


class BenchError(Exception):
    """Config or implementation problem; message is user-facing."""


def load_config(path: Path) -> dict:
    if not path.exists():
        raise BenchError(f"config {path} does not exist")
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".toml":
        try:
            import tomllib
        except ModuleNotFoundError:
            raise BenchError("TOML configs need Python 3.11+; use JSON instead")
        try:
            config = tomllib.loads(text)
        except Exception as exc:
            raise BenchError(f"invalid TOML in {path}: {exc}")
    else:
        try:
            config = json.loads(text)
        except json.JSONDecodeError as exc:
            raise BenchError(f"invalid JSON in {path}: {exc}")
    _validate(config, path)
    return config


def _validate(config: dict, path: Path) -> None:
    if not isinstance(config, dict):
        raise BenchError(f"{path}: top level must be an object")
    impls = config.get("implementations")
    if not isinstance(impls, list) or len(impls) < 2:
        raise BenchError(
            f"{path}: 'implementations' must list at least two entries to compare"
        )
    for i, impl in enumerate(impls):
        if not isinstance(impl, dict) or "name" not in impl:
            raise BenchError(f"{path}: implementations[{i}] needs a 'name'")
        if ("python" in impl) == ("command" in impl):
            raise BenchError(
                f"{path}: implementations[{i}] ({impl['name']}) needs exactly "
                "one of 'python' or 'command'"
            )
    sizes = config.get("sizes", [1000])
    if not isinstance(sizes, list) or not sizes or not all(
        isinstance(s, int) and s > 0 for s in sizes
    ):
        raise BenchError(f"{path}: 'sizes' must be a non-empty list of positive ints")
    for key in ("repeats", "warmup"):
        value = config.get(key, 5 if key == "repeats" else 1)
        if not isinstance(value, int) or value < 0 or (key == "repeats" and value < 1):
            raise BenchError(f"{path}: '{key}' must be a positive int")


def _load_python(spec: str, config_dir: Path):
    if ":" not in spec:
        raise BenchError(f"python entry {spec!r} must look like 'module:function'")
    module_name, func_name = spec.rsplit(":", 1)
    # Prefer the file next to the config, loaded fresh under a unique
    # name, so two configs shipping same-named modules never collide
    # in sys.modules and stale code is never benchmarked.
    local_file = config_dir / (module_name.replace(".", "/") + ".py")
    if local_file.exists():
        import importlib.util

        unique = f"_rattle_bench_{abs(hash(str(local_file)))}_{module_name}"
        module_spec = importlib.util.spec_from_file_location(unique, local_file)
        module = importlib.util.module_from_spec(module_spec)
        try:
            module_spec.loader.exec_module(module)
        except Exception as exc:
            raise BenchError(f"cannot import {module_name!r}: {exc!r}")
    else:
        if str(config_dir) not in sys.path:
            sys.path.insert(0, str(config_dir))
        try:
            module = importlib.import_module(module_name)
        except ImportError as exc:
            raise BenchError(f"cannot import {module_name!r}: {exc}")
    func = getattr(module, func_name, None)
    if not callable(func):
        raise BenchError(f"{spec!r} is not callable")
    return func


def _make_runner(impl: dict, config_dir: Path):
    """Return a callable size -> output (JSON-serializable or str)."""
    if "python" in impl:
        func = _load_python(impl["python"], config_dir)

        def run_python(size: int):
            return func(size)

        return run_python

    command = impl["command"]

    def run_command(size: int):
        if isinstance(command, str):
            argv = shlex.split(command.replace("{size}", str(size)))
            shell = False
        else:
            argv = [str(part).replace("{size}", str(size)) for part in command]
            shell = False
        try:
            proc = subprocess.run(
                argv, shell=shell, capture_output=True, text=True, timeout=600
            )
        except OSError as exc:
            raise BenchError(f"{impl['name']}: cannot run {argv[0]!r}: {exc}")
        if proc.returncode != 0:
            raise BenchError(
                f"{impl['name']}: command exited {proc.returncode}: "
                f"{proc.stderr.strip()[:200]}"
            )
        return proc.stdout.strip()

    return run_command


def _comparable(output):
    """Normalize an output for equality checks across implementations."""
    if isinstance(output, (str, int, float, bool)) or output is None:
        return output
    try:
        return json.dumps(output, sort_keys=True)
    except (TypeError, ValueError):
        return repr(output)


def run_bench(config: dict, config_dir: Path, repeats_override: int | None = None) -> dict:
    """Run the benchmark; returns a JSON-serializable report dict."""
    sizes = config.get("sizes", [1000])
    repeats = repeats_override or config.get("repeats", 5)
    warmup = config.get("warmup", 1)
    runners = [
        (impl["name"], _make_runner(impl, config_dir))
        for impl in config["implementations"]
    ]

    report = {
        "name": config.get("name", "bench"),
        "repeats": repeats,
        "warmup": warmup,
        "correct": True,
        "sizes": [],
    }

    for size in sizes:
        # Correctness gate first: one untimed run each, outputs must match.
        outputs = {}
        for name, run in runners:
            try:
                outputs[name] = _comparable(run(size))
            except BenchError:
                raise
            except Exception as exc:
                raise BenchError(f"{name} raised on size {size}: {exc!r}")
        reference_name = runners[0][0]
        reference = outputs[reference_name]
        mismatches = [
            {"implementation": name, "output": outputs[name], "expected": reference}
            for name, _ in runners[1:]
            if outputs[name] != reference
        ]
        size_report = {"size": size, "correct": not mismatches, "results": []}
        if mismatches:
            report["correct"] = False
            size_report["mismatches"] = mismatches
            # No timing, no speedup: wrong answers do not get speed claims.
            report["sizes"].append(size_report)
            continue

        medians = {}
        for name, run in runners:
            for _ in range(warmup):
                run(size)
            times = []
            for _ in range(repeats):
                start = time.perf_counter()
                run(size)
                times.append(time.perf_counter() - start)
            medians[name] = statistics.median(times)
            size_report["results"].append(
                {
                    "implementation": name,
                    "median_seconds": medians[name],
                    "min_seconds": min(times),
                    "throughput_per_second": size / medians[name] if medians[name] else None,
                    "speedup_vs_first": None,  # filled below
                    "output": outputs[name],
                }
            )
        first_median = medians[reference_name]
        for result in size_report["results"]:
            result["speedup_vs_first"] = (
                first_median / result["median_seconds"]
                if result["median_seconds"]
                else None
            )
        report["sizes"].append(size_report)

    return report


def format_report(report: dict) -> str:
    lines = [
        f"rattle-kit bench: {report['name']} "
        f"(repeats={report['repeats']}, warmup={report['warmup']})"
    ]
    for size_report in report["sizes"]:
        lines.append(f"  size {size_report['size']}:")
        if not size_report["correct"]:
            lines.append("    CORRECTNESS GATE FAILED, no speed claimed:")
            for m in size_report["mismatches"]:
                lines.append(
                    f"      {m['implementation']} returned {m['output']!r}, "
                    f"expected {m['expected']!r}"
                )
            continue
        for r in size_report["results"]:
            lines.append(
                f"    {r['implementation']:<20} median {r['median_seconds'] * 1000:9.3f} ms"
                f"  min {r['min_seconds'] * 1000:9.3f} ms"
                f"  {r['throughput_per_second']:,.0f}/s"
                f"  speedup {r['speedup_vs_first']:.2f}x"
            )
    lines.append(
        "  outputs match across implementations"
        if report["correct"]
        else "  FAIL: outputs differ; fix correctness before quoting speed"
    )
    return "\n".join(lines)
