"""District-level validation of AgriSense crop identification against official statistics.

There are no field-level ground-truth labels for Punjab yet, so this checks the system the other
way round:
  1. pick N random cropland spots per district (cropland = ESA WorldCereal 2021 "temporary crops"),
  2. run AgriSense's own crop decision on each spot (season rules + district prior + fusion),
  3. compare the predicted crop percentages per district with the official DES/UPAg area shares
     (2022-23 to 2024-25 mean, data/punjab_crop_priors.json).

This measures whether the crop *mix* per district is right. It does not prove that any single
field is right. Spot sampling also adds noise: with 10 spots per district, one district's share
can be off by about +/-13 percentage points by chance alone.

Usage (from backend/, needs Earth Engine):
    python scripts/validate_crop_rules.py --per-district 10 --seed 11 \
        --start 2026-05-01 --end 2026-11-20 --cache /tmp/series.json --out data/validation
Re-running with an existing --cache file skips the satellite download.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import io
import json
import math
import pathlib
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

LABELS = ["Paddy", "Cotton", "Maize", "Sugarcane", "Other Crop"]


def fetch(per_district: int, seed: int, start: str, end: str) -> dict:
    import ee
    from app.services.gee.gee_service import initialize_gee
    from app.services.gee.sentinel1_service import get_s1_time_series_with_metadata
    from app.services.gee.sentinel2_service import get_s2_time_series_with_metadata

    initialize_gee()
    districts = {f["properties"]["district"]: f["geometry"]
                 for f in json.loads((BACKEND / "data" / "punjab_districts.geojson").read_text())["features"]}
    crop_mask = (ee.ImageCollection("ESA/WorldCereal/2021/MODELS/v100")
                 .filter(ee.Filter.eq("product", "temporarycrops"))
                 .select("classification").mosaic().eq(100).selfMask())
    fields = []
    for name in sorted(districts):
        pts = crop_mask.sample(region=ee.Geometry(districts[name]), scale=10, numPixels=4000,
                               geometries=True, seed=seed).limit(per_district).getInfo()
        for feat in pts["features"]:
            x, y = feat["geometry"]["coordinates"]
            h = 0.0002   # ~40 m square around the sampled cropland pixel
            fields.append({"district": name, "lon": x, "lat": y, "geometry": {
                "type": "Polygon", "coordinates": [[[x - h, y - h], [x + h, y - h], [x + h, y + h], [x - h, y + h], [x - h, y - h]]]}})

    def run(field):
        try:
            field["s2"] = get_s2_time_series_with_metadata(field["geometry"], start, end)["observations"]
            field["s1"] = get_s1_time_series_with_metadata(field["geometry"], start, end)["observations"]
            for obs in field["s2"]:
                obs.pop("bands", None)
        except Exception as exc:  # noqa: BLE001
            field["error"] = str(exc)[:200]
        return field

    with ThreadPoolExecutor(8) as pool:
        fields = list(pool.map(run, fields))
    return {"start": start, "end": end, "seed": seed, "fields": fields}


def evaluate_legacy(data: dict) -> list[str]:
    """Labels from the previous version: 120-day window and peak-month rules, plus the prior."""
    from datetime import timedelta
    from app.services.analysis.crop_analysis_service import _evaluate_phenological_crop_signal, _fuse_crop_signals
    from app.services.analysis.district_crop_prior_service import DistrictCropPriorService, infer_season
    from app.services.crop.crop_features import extract_features

    end = date.fromisoformat(data["end"])
    cut = (end - timedelta(days=120)).isoformat()
    labels = []
    for f in data["fields"]:
        if "error" in f or len(f.get("s2", [])) < 2:
            continue
        s2 = [o for o in f["s2"] if o["date"] >= cut]
        s1 = [o for o in f["s1"] if o["date"] >= cut]
        if len(s2) < 2:
            labels.append(None)
            continue
        feats = extract_features(s2, s1)
        with contextlib.redirect_stdout(io.StringIO()):
            phen = _evaluate_phenological_crop_signal(feats, s2, s1)
            season, basis = infer_season(feats.get("ndvi_peak_date"), cut, data["end"])
            prior = DistrictCropPriorService.predict(f["geometry"], season=season, season_basis=basis)
        labels.append(_fuse_crop_signals(phen, None, prior)[0])
    return labels


def evaluate(data: dict) -> tuple[list[dict], dict, str]:
    from app.services.analysis.crop_analysis_service import _evaluate_phenological_crop_signal, _fuse_crop_signals
    from app.services.analysis.district_crop_prior_service import DistrictCropPriorService, infer_season
    from app.services.crop.crop_features import extract_features

    start, end = data["start"], data["end"]
    season, basis = infer_season(None, start, end)
    rows = []
    for f in data["fields"]:
        if "error" in f or len(f.get("s2", [])) < 2:
            continue
        feats = extract_features(f["s2"], f["s1"])
        with contextlib.redirect_stdout(io.StringIO()):
            phen = _evaluate_phenological_crop_signal(feats, f["s2"], f["s1"], season=season, end_date=end)
            prior = DistrictCropPriorService.predict(f["geometry"], season=season, season_basis=basis)
        label, conf, _ = _fuse_crop_signals(phen, None, prior)
        rows.append({"district": f["district"], "lon": round(f["lon"], 5), "lat": round(f["lat"], 5),
                     "predicted_crop": label, "confidence": conf,
                     "satellite_rule": (phen or {}).get("label") or "none",
                     "flood_vh_min_db": ((phen or {}).get("evidence") or {}).get("flood_vh_min_db"),
                     "s2_observations": len(f["s2"]), "s1_observations": len(f["s1"])})
    return rows, {"season": season, "start": start, "end": end}, basis


def _agreement(rows: list[dict], key: str, priors: dict, season: str):
    by = defaultdict(Counter)
    for r in rows:
        if r.get(key):
            by["Sangrur" if r["district"] == "Malerkotla" else r["district"]][r[key]] += 1
    abs_err, pairs = defaultdict(list), defaultdict(list)
    for d in by:
        n = sum(by[d].values())
        for lab in LABELS:
            p = by[d][lab] / n
            o = (priors[d][season]["labels"].get(lab) or {}).get("share_recent_3yr") or 0.0
            abs_err[lab].append(abs(p - o)); pairs[lab].append((p, o))
    return by, abs_err, pairs


def report(rows: list[dict], meta: dict, out_dir: pathlib.Path, seed: int) -> str:
    priors = json.loads((BACKEND / "data" / "punjab_crop_priors.json").read_text())["districts"]
    season = meta["season"]
    by, _, _ = _agreement(rows, "predicted_crop", priors, season)
    lines, abs_err = [], defaultdict(list)
    pairs = defaultdict(list)
    for d in sorted(by):
        n = sum(by[d].values())
        official = priors[d][season]["labels"]
        cells = []
        for lab in LABELS:
            p = by[d][lab] / n
            o = (official.get(lab) or {}).get("share_recent_3yr") or 0.0
            abs_err[lab].append(abs(p - o))
            pairs[lab].append((p, o))
            cells.append(f"{p * 100:.0f} / {o * 100:.1f}")
        lines.append(f"| {d} | {n} | " + " | ".join(cells) + " |")

    def corr(xy):
        xs, ys = [a for a, _ in xy], [b for _, b in xy]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        sx = math.sqrt(sum((x - mx) ** 2 for x in xs)); sy = math.sqrt(sum((y - my) ** 2 for y in ys))
        return sum((x - mx) * (y - my) for x, y in xy) / (sx * sy) if sx and sy else float("nan")

    total = Counter(r["predicted_crop"] for r in rows)
    n_all = len(rows)
    state = priors["Punjab"][season]["labels"]
    md = [
        f"# Crop identification check against official district statistics ({season} {meta['start'][:4]})",
        "",
        f"Generated {date.today().isoformat()} by `backend/scripts/validate_crop_rules.py` (random seed {seed}).",
        "",
        "## What was done",
        "",
        f"- **Spots:** {n_all} random cropland spots, about {round(n_all / max(len(by), 1))} per district.",
        "  - Cropland comes from ESA WorldCereal 2021.",
        "  - Each spot is a ~40 m square.",
        f"- **Satellite window:** {meta['start']} to {meta['end']}, Sentinel-2 and Sentinel-1.",
        "- **Decision:** each spot went through AgriSense's own crop decision:",
        "  - season rules",
        "  - the district crop prior",
        "  - fusion",
        "- **Comparison:** predicted % per district against the official % of reported crop area.",
        "  - Official % is the DES/UPAg mean for 2022-23 to 2024-25.",
        "",
        "**What this check is and is not**",
        "",
        "- It checks whether each district's crop mix is right. It does not prove that any single field is right.",
        "- The official shares cover only crops in the statistics. Fodder, vegetables and orchards are missing from them.",
        "- With about 10 spots per district, one district's % can be off by roughly ±13 points by chance alone.",
        "",
        "## State total",
        "",
        "| Crop | Predicted % | Official % (Punjab) |",
        "|---|---|---|",
    ]
    for lab in LABELS:
        o = (state.get(lab) or {}).get("share_recent_3yr") or 0.0
        md.append(f"| {lab} | {100 * total[lab] / n_all:.1f} | {100 * o:.1f} |")
    md += ["", "## Per district (predicted % / official %)", "",
           "| District | Spots | " + " | ".join(LABELS) + " |", "|---|---|" + "---|" * len(LABELS)] + lines
    md += ["", "## Agreement with official shares", "",
           "Before = previous version (last 120 days, peak-month rules) on the same spots.", "",
           "| Crop | Error before (pp) | Error now (pp) | Correlation before | Correlation now |",
           "|---|---|---|---|---|"]
    _, err_old, pairs_old = _agreement(rows, "legacy_crop", priors, season)
    fmt = lambda v: "n/a (never predicted)" if v != v else f"{v:.2f}"
    for lab in LABELS:
        md.append(f"| {lab} | {100 * sum(err_old[lab]) / len(err_old[lab]):.1f} | "
                  f"{100 * sum(abs_err[lab]) / len(abs_err[lab]):.1f} | {fmt(corr(pairs_old[lab]))} | {fmt(corr(pairs[lab]))} |")
    old_total = Counter(r.get("legacy_crop") for r in rows if r.get("legacy_crop"))
    md += ["", "Previous version, state total: " + ", ".join(
        f"{lab} {100 * old_total[lab] / max(sum(old_total.values()), 1):.1f}%" for lab in LABELS)]
    other = {k: v for k, v in total.items() if k not in LABELS}
    if other:
        md += ["", f"Other predicted labels: {dict(other)}"]
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"{season.lower()}_{meta['start'][:4]}_district_validation"
    (out_dir / f"{name}.md").write_text("\n".join(md) + "\n")
    with (out_dir / f"{name}_spots.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return "\n".join(md)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-district", type=int, default=10)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--start", default="2026-05-01")
    ap.add_argument("--end", default="2026-11-20")
    ap.add_argument("--cache", required=True, help="JSON file with downloaded series (created if missing)")
    ap.add_argument("--out", default=str(BACKEND / "data" / "validation"))
    args = ap.parse_args()
    cache = pathlib.Path(args.cache)
    if cache.exists():
        data = json.loads(cache.read_text())
    else:
        data = fetch(args.per_district, args.seed, args.start, args.end)
        cache.write_text(json.dumps(data))
    rows, meta, _ = evaluate(data)
    for row, legacy in zip(rows, evaluate_legacy(data)):
        row["legacy_crop"] = legacy
    print(report(rows, meta, pathlib.Path(args.out), data.get("seed", args.seed)))


if __name__ == "__main__":
    main()
