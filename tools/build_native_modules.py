"""Compile Windows release modules, keeping development and diagnostics in Python."""
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "tma_app"
CACHE = ROOT / "build/native-modules"
sys.path.insert(0, str(ROOT / "build/native-tools"))


def compile_module(name):
    from Cython.Compiler.Main import compile as cython_compile
    import ziglang

    source = APP / (name + ".py")
    include = APP / "piliang_batch_xy.pxi" if name == "piliang_core" else None
    key = hashlib.sha256()
    for path in (Path(__file__), source, *([include] if include else [])):
        key.update(path.read_bytes())
    key.update(repr((sys.version, sysconfig.get_platform(), version("Cython"), version("ziglang"))).encode())
    folder = CACHE / key.hexdigest()
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / (name + sysconfig.get_config_var("EXT_SUFFIX"))
    if output.is_file():
        return output

    library = Path(sys.base_prefix) / "libs" / f"python{sys.version_info.major}{sys.version_info.minor}.lib"
    compiler = Path(ziglang.__file__).with_name("zig.exe")
    with TemporaryDirectory(dir=folder) as stage:
        work = Path(stage)
        if include:
            source = work / (name + ".pyx")
            source.write_text((APP / (name + ".py")).read_text(encoding="utf-8")
                              + f'\ninclude "{include.name}"\n', encoding="utf-8")
        generated = work / (name + ".c")
        result = cython_compile(str(source), full_module_name="tma_app." + name,
                                include_path=[str(APP)], output_file=str(generated), language_level=3,
                                compiler_directives={"annotation_typing": False, "infer_types": False,
                                                     "binding": True, "always_allow_keywords": True})
        if result.num_errors:
            raise RuntimeError(f"Cython could not compile {name}")
        env = {**os.environ, "ZIG_GLOBAL_CACHE_DIR": str(ROOT / "build/native-core/zig-cache"),
               "TMPDIR": str(work), "TMP": str(work), "TEMP": str(work)}
        pending = work / output.name
        # app.py contains the large Qt/CLI dispatcher. Avoid whole-function
        # inlining there; the numerical and rendering modules use full optimization.
        optimize = ["-O1", "-fno-inline-functions"] if name == "app" else ["-O2"]
        subprocess.run([str(compiler), "cc", "-target", "x86_64-windows-gnu", *optimize, "-shared", "-s",
                        "-I", sysconfig.get_path("include"), str(generated), str(library), "-o", str(pending)],
                       cwd=work, env=env, check=True)
        # Let the shipped file inherit the normal build directory's permissions.
        complete = folder / (str(os.getpid()) + ".pending")
        shutil.copyfile(pending, complete)
        complete.replace(output)
    return output


def build():
    if sysconfig.get_platform() != "win-amd64":
        raise RuntimeError("The release requires 64-bit Windows Python.")
    sources = [p for p in APP.glob("*.py") if not p.stem.startswith("_") and not p.stem.endswith("_qa")]
    sources.sort(key=lambda p: p.stat().st_size, reverse=True)
    results = {}
    failures = []
    with ProcessPoolExecutor(max_workers=min(6, os.cpu_count() or 1)) as workers:
        jobs = {workers.submit(compile_module, p.stem): p.stem for p in sources}
        for job in as_completed(jobs):
            name = jobs[job]
            try:
                results[name] = str(job.result())
            except Exception as exc:
                failures.append(name)
                print(f"{name}: {exc}", file=sys.stderr, flush=True)
    if failures:
        raise RuntimeError("Native compilation failed: " + ", ".join(sorted(failures)))
    return results


if __name__ == "__main__":
    print(json.dumps(build(), sort_keys=True))
