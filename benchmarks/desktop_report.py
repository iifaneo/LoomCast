"""Condense a completed Windows desktop suite into a path-free comparison.

Use medians of complete, independent runs. Do not discard a slow run, sum
per-process peaks or substitute off-screen samples for normal launch results.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import median

SIDES = ("reference", "current")


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def comparison(rows, value, count):
    samples = {}
    for key in SIDES:
        values = [value(row) for row in rows[key]]
        if len(values) != count or not all(math.isfinite(x) and x > 0 for x in values):
            raise ValueError(f"Expected {count} positive measurements for {key}")
        samples[key] = [round(x, 5) for x in values]
    a, b = (median(samples[key]) for key in SIDES)
    return dict(samples=samples, reference=a, current=b, ratio=round(b/a, 6), factor=round(a/b, 4))


def summary(folder):
    status = json.loads((folder / "status.json").read_bytes())

    def read(name):
        if status[name]["status"] != "pass" or status[name]["exit_code"]:
            raise ValueError(f"{name} did not pass")
        return json.loads((folder / (name + ".json")).read_bytes())

    results = {}
    for name, count in (("normal", 5), ("large", 3)):
        rows = read(name)
        first = rows["reference"][0]
        if len(rows["verified"]) != count:
            raise ValueError("Missing output comparison")
        for key in SIDES:
            for row in rows[key]:
                if (row["client_px"], row["dpi"]) != (first["client_px"], first["dpi"]):
                    raise ValueError("Window or DPI mismatch")
                if any(phase["processes"] != 1 for phase in row["phases_mib"].values()):
                    raise ValueError("Use process tree samples for multi-process workflows")
        results[name] = {"client_px": first["client_px"], "dpi": first["dpi"],
                         "verified": rows["verified"]}
        for label, group, field in (
            ("idle_mib", "idle_mib", "rss"), ("peak_mib", "final_mib", "peak"),
            ("after_mib", "final_mib", "rss"), ("idle_private_mib", "idle_mib", "private"),
            ("peak_commit_mib", "final_mib", "peak_commit"),
            ("ready_ms", None, "ready_ms"), ("orbit_48_ms", None, "orbit_48_ms"),
            ("export_ms", None, "export_ms"),
        ):
            results[name][label] = comparison(
                rows, lambda r: (r[group] if group else r)[field], count)
        for phase in ("orbit", "export"):
            results[name][phase + "_sampled_mib"] = comparison(
                rows, lambda r: r["phases_mib"][phase]["rss"], count)

    drag = read("gestures")
    if drag["matched"] != 640:
        raise ValueError("Missing pointer traces")
    results["gestures"] = {"matched": drag["matched"]}
    for name in ("orbit", "pan"):
        results["gestures"][name] = {
            key: comparison(drag, lambda r: r[name][key], 5) for key in ("median_ms", "p95_ms")
        }
        results["gestures"][name]["peak_mib"] = comparison(
            drag, lambda r: r[name]["memory_mib"]["peak"], 5)

    big = read("wexp")
    cards = read("gallery")
    results["offscreen"] = {
        "transparent_bundle_sampled_mib": comparison(big, lambda r: r["phases"]["export"]["rss"], 3),
        "transparent_bundle_ms": comparison(big, lambda r: r["ms"], 3),
        "cards_500_sampled_mib": comparison(cards, lambda r: r["phases"]["cards"]["rss"], 3),
        "hud_sampled_mib": comparison(read("ses")["hud"], lambda r: r["phases_mib"]["hud"]["rss"], 5),
    }
    for name in ("ses", "transparent-620", "transparent-1280", "transparent-1920"):
        rows = read(name)["session"]
        results["offscreen"][name] = {
            "logical_size": rows["current"][0]["size"],
            **{key + "_sampled_mib": comparison(rows, lambda r: r["phases_mib"][key]["rss"],
                                                 5 if name == "ses" else 3)
               for key in ("orbit", "expression", "export")},
        }
    for name in ("stress", "stress-long"):
        data = read(name)
        results[name] = {k: data[k] for k in ("adjustments", "exports", "frames", "growth")}
        results[name]["peak_mib"] = max(row["peak"] for row in data["samples"])
        results[name]["last"] = data["samples"][-1]
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("measurements", type=Path, help="verify_windows.py --suite desktop output")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    data = summary(args.measurements)
    result = {"report_sha256": digest(Path(__file__)), "results": data}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    passed = True
    for case in ("normal", "large"):
        for metric in ("idle_mib", "peak_mib", "after_mib", "ready_ms", "export_ms"):
            row = data[case][metric]
            print(case, metric, row["reference"], row["current"], row["factor"])
            if metric.endswith("_mib") and row["current"] > row["reference"] / 10:
                passed = False
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
