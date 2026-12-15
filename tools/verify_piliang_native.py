"""Compare the release extension with the reference on local sample files."""
import argparse
import importlib.util
import json
import logging
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tma_app import batch_analysis as batch


def compare(extension, folder):
    reference = batch.original
    assert reference.__file__.endswith(".py")
    spec = importlib.util.spec_from_file_location("piliang_core", extension)
    native = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = native
    spec.loader.exec_module(native)
    assert native.SOURCE_SHA256 == reference.SOURCE_SHA256
    logger = logging.getLogger(__name__)
    for text in ("", "no marker\n0 65 8", "StartOfData\nheader\n0 60 4\nend\n0 80 9",
                 "StartOfData\n0\t60\t1e-2\t0\t1\n0\t61\t2e+1\t0\t1",
                 "startofdata\n+0\t-500.00\t-0.0\t1e+02\t9\n0\t2.000E3\t+7E-12\t0\t1",
                 "StartOfData\n0\t62.\t.25\t0\t1\n0\t63\t4\t0\t1",
                 "StartOfData\n0\t60\t1\t0\t1\n0\t61\t1e309\t0\t1",
                 "StartOfData\n0\t60\t2\t0\t1\n0\t61\t3\t0\t1\t6",
                 "StartOfData\n0\t62\t3\t0\t1\n0\t3000\t4\t0\t1\n0\t70\t8\t0\t1"):
        assert native.extract_batch_xy(text, logger) == reference.extract_xy_from_file(
            reference.parse_lines(text), logger)[:2]
    samples = sorted(p for p in folder.iterdir() if p.suffix in {".001", ".007"})
    if not samples:
        raise ValueError("No test samples found.")
    fields = ("error", "T1", "T2", "H", "H1", "H2", "xs", "ys", "details", "reader")
    expected, timings = {}, {"python": [], "native": []}
    try:
        for turn in range(8):
            order = [("python", reference), ("native", native)]
            for label, module in order[::1 if turn % 2 == 0 else -1]:
                batch.original = module
                batch._CALC_CACHE.clear()
                start = perf_counter()
                rows = [batch.calculate_file(p) for p in samples]
                seconds = perf_counter() - start
                if turn >= 2:
                    timings[label].append(seconds)
                for file, row in zip(samples, rows):
                    values = {k: row.get(k) for k in fields}
                    if values != expected.setdefault(file, values):
                        raise ValueError(f"{file.name}: results differ for {label}")
    finally:
        batch.original = reference
        batch._CALC_CACHE.clear()
    if all(row["error"] for row in expected.values()):
        raise ValueError("No successful calculations to benchmark.")
    print(json.dumps({"samples": len(samples), "errors": sum(bool(r["error"]) for r in expected.values()),
                      "successful_by_suffix": {s: sum(p.suffix == s and not r["error"] for p, r in expected.items())
                                               for s in sorted({p.suffix for p in samples})},
                      "median_seconds": {k: median(v) for k, v in timings.items()},
                      "timings": timings}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("extension", type=Path)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    compare(args.extension.resolve(), args.folder.resolve())
