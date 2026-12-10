"""Build all-product seasonal series catalogue from pinned HarvestStat v1.2.

Run from any directory:
  python research/basin-data-audit/scripts/build_all_crop_season_catalog_v1.py \
    --harveststat /path/hvstat_africa_data_v1.2.csv \
    --b-zip /path/B_final_handoff.zip

The upstream CSV is deliberately not committed. Outputs go to results/crop_season_catalog_v1.
No regression, physical-season matching, irrigation assignment or crop choice is performed.
"""

import argparse
import csv
import hashlib
import io
import json
import statistics
import zipfile
from collections import Counter, defaultdict
from pathlib import Path


BASE = Path(__file__).resolve().parents[1]
INPUT = BASE / "results/harveststat"
OUTPUT = BASE / "results/crop_season_catalog_v1"
KEY = ("dominant_bcu", "product", "season_name", "crop_production_system")
PIN = {
    "upstream_commit": "5b62fb5",
    "repository_base_commit": "b54ce7a9c3a2e27724c4411fcb423838fd257b1f",
    "harveststat": "f659e121e315b9d8656699e4b16421ed3b313e4c8d09d15199452000836dbef9",
    "crosswalk": "355686d9a14444636abb8d37df8cc23e6941da1423f1b33393d960122956b902",
    "dominant": "17d826cdb17fac09387c6bb7313e1e3828f12b3b9d264495147b399e9212e077",
    "existing_catalog": "fb7223d2665936ee20159d0fd75640c5e5fa7b61840bdfe35e074b61343d53ec",
    "coverage": "2431adaca7936b1de279b6e2ac8243f2e46a6fab495ffb30df2aae0b3ecb8454",
    "pilot_103_member": "b451d7c058b5e7821674162e4c95140eb404e94354ebf31b5cc2a970fea8ab6e",
    "b_handoff_zip": "276f714cb15a7c3e95999c5247900067a350075d00ff40c004cc571f55710659",
}
PERIOD = (1981, 2024)  # common B and CHIRPS comparison window; full source metrics remain separate


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def as_year(value):
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def positive(value):
    try:
        return float(value) > 0
    except (ValueError, TypeError):
        return False


def longest(years):
    run = maximum = 0
    previous = None
    for year in sorted(set(years)):
        run = run + 1 if previous == year - 1 else 1
        maximum = max(maximum, run)
        previous = year
    return maximum


def span(years, prefix):
    ys = sorted(set(years))
    if not ys:
        return {f"{prefix}_first": "", f"{prefix}_last": "", f"{prefix}_years": 0,
                f"{prefix}_longest": 0, f"{prefix}_internal_missing": "",
                f"{prefix}_gap_fraction": ""}
    width = ys[-1] - ys[0] + 1
    return {f"{prefix}_first": ys[0], f"{prefix}_last": ys[-1],
            f"{prefix}_years": len(ys), f"{prefix}_longest": longest(ys),
            f"{prefix}_internal_missing": width - len(ys),
            f"{prefix}_gap_fraction": round((width - len(ys)) / width, 6)}


def write(path, rows, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--harveststat", type=Path, required=True)
    a.add_argument("--b-zip", type=Path, required=True)
    args = a.parse_args()
    source_paths = {
        "harveststat": args.harveststat,
        "crosswalk": INPUT / "admin_bcu_fraction_crosswalk.csv",
        "dominant": INPUT / "dominant_bcu_assignment.csv",
        "existing_catalog": INPUT / "bcu_crop_observed_years.csv",
        "coverage": INPUT / "country_crop_year_coverage.csv",
    }
    for name, path in source_paths.items():
        assert sha(path) == PIN[name], f"Wrong version for {name}: {path}"
    assert sha(args.b_zip) == PIN["b_handoff_zip"], "Wrong B archive version"
    with zipfile.ZipFile(args.b_zip) as archive:
        assert archive.testzip() is None
        original = archive.read("B10_output/B10_strata_103.csv")
        assert hashlib.sha256(original).hexdigest() == PIN["pilot_103_member"]
        pilot = list(csv.DictReader(io.StringIO(original.decode("utf-8-sig"))))
    pilot_keys = {tuple(r[k] for k in KEY) for r in pilot}
    assert len(pilot_keys) == 103

    old_catalog = read(source_paths["existing_catalog"])
    scope = {(r["dominant_bcu"], r["product"]) for r in old_catalog}
    assert len(old_catalog) == len(scope) == 1124
    assert len({r["product"] for r in old_catalog}) == 91
    scope_bcu = {r["dominant_bcu"] for r in old_catalog}
    assert len(scope_bcu) == 63
    pilot_bcu = {r["dominant_bcu"] for r in pilot}
    pilot_basins = {r["BCODE"] for r in pilot}

    geometry = defaultdict(list)
    for r in read(source_paths["crosswalk"]):
        geometry[r["fnid"]].append(r)
    assigned = {}
    for fnid, choices in geometry.items():
        best = sorted(choices, key=lambda x: float(x["admin_area_fraction"]), reverse=True)
        if len(best) > 1:
            assert float(best[0]["admin_area_fraction"]) > float(best[1]["admin_area_fraction"]), f"BCU tie: {fnid}"
        if float(best[0]["admin_area_fraction"]) >= .8:
            assigned[fnid] = best[0]
    old_assignment = {r["fnid"]: r for r in read(source_paths["dominant"])}
    assert set(assigned) == {fnid for fnid, r in old_assignment.items() if r["dominant_ge_80pct"] == "True"}
    for fnid, r in assigned.items():
        assert r["BCCODE"] == old_assignment[fnid]["dominant_bcu"]
        assert abs(float(r["admin_area_fraction"]) - float(old_assignment[fnid]["dominant_share"])) < 1e-10

    records = defaultdict(list)
    source_count = 0
    spatial_count = 0
    full_valid = 0
    source_products = set()
    raw_keys = set()
    country_crop_year_valid = Counter()
    with args.harveststat.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            source_count += 1
            source_products.add(r["product"])
            unique = tuple(r[k] for k in ("fnid", "product", "season_name", "crop_production_system", "harvest_year"))
            assert unique not in raw_keys, f"Duplicate source key: {unique}"
            raw_keys.add(unique)
            geo = assigned.get(r["fnid"])
            if not geo or (geo["BCCODE"], r["product"]) not in scope:
                continue
            assert r["country_code"] == geo["country_code"]
            r["dominant_bcu"] = geo["BCCODE"]
            r["BCODE"] = geo["BCODE"]
            r["Basin_Name"] = geo["Basin_Name"]
            r["spatial_share"] = float(geo["admin_area_fraction"])
            r["year"] = as_year(r["harvest_year"])
            r["positive_area"] = positive(r["area"])
            r["positive_production"] = positive(r["production"])
            r["positive_yield"] = positive(r["yield"])
            r["valid"] = (r["qc_flag"] == "0" and r["year"] is not None
                          and r["positive_area"] and r["positive_production"] and r["positive_yield"])
            if r["valid"]:
                full_valid += 1
                country_crop_year_valid[r["country_code"], r["product"], str(r["year"])] += 1
            records[tuple(r[k] for k in KEY)].append(r)
            spatial_count += 1

    assert source_count == 217487 and len(source_products) == 92
    assert spatial_count == 145670 and full_valid == 134300
    assert len(records) == 1674
    assert pilot_keys <= set(records)
    prior_coverage = {(r["country_code"], r["product"], r["harvest_year"]): int(r["valid_units"])
                      for r in read(source_paths["coverage"])}
    assert all(n <= prior_coverage.get(key, -1) for key, n in country_crop_year_valid.items()), \
        "Spatially assigned valid rows exceed existing national coverage"

    # A matched district-year with another season/system is an overlap warning,
    # not proof that its numeric quantities are equal or should be summed.
    by_fnid_crop_year = defaultdict(list)
    for key, rr in records.items():
        for r in rr:
            if r["valid"] and PERIOD[0] <= r["year"] <= PERIOD[1]:
                by_fnid_crop_year[r["fnid"], r["product"], r["year"]].append(r)
    assert all(len({(r["season_name"], r["crop_production_system"]) for r in rr}) == len(rr)
               for rr in by_fnid_crop_year.values())

    rows = []
    for key in sorted(records):
        rr = records[key]
        valid = [r for r in rr if r["valid"]]
        period_rows = [r for r in valid if PERIOD[0] <= r["year"] <= PERIOD[1]]
        district_years = defaultdict(set)
        years_districts = defaultdict(set)
        for r in period_rows:
            district_years[r["fnid"]].add(r["year"])
            years_districts[r["year"]].add(r["fnid"])
        qualified = {fn for fn, ys in district_years.items() if len(ys) >= 8 and longest(ys) >= 5}
        two_years = {year for year, fns in years_districts.items() if len(fns) >= 2}
        pair_stats = span(two_years, "two_district")
        common10 = len(two_years) >= 10 and pair_stats["two_district_longest"] >= 6
        a_pass = len(qualified) >= 2 and common10
        b_pass = a_pass and pair_stats["two_district_gap_fraction"] <= .30
        if key in pilot_keys:
            status, reason = "EXISTING_PILOT_B103", "Already in B10; no new selection"
        elif b_pass:
            status, reason = "PROVISIONAL_NEW_NUMERIC", "B-like numeric benchmark only; crop/season comparability and water unknown"
        elif a_pass:
            status, reason = "PROVISIONAL_GAPPY", "B-like district/continuity thresholds, but >30% internal gaps"
        elif len(qualified) >= 1 and len(years_districts) >= 10 and longest(years_districts) >= 6:
            status, reason = "DESCRIPTIVE_ONLY", "Long local record; fewer than two qualified districts or insufficient paired-year continuity"
        else:
            status, reason = "EXCLUDED_NUMERIC", "Insufficient qualified districts, paired years or continuous years in 1981–2024"

        overlap_system = overlap_season = all_specific = 0
        related_systems = set()
        related_seasons = set()
        for r in period_rows:
            others = [x for x in by_fnid_crop_year[r["fnid"], r["product"], r["year"]] if x is not r]
            other_system = [x for x in others if x["season_name"] == r["season_name"] and x["crop_production_system"] != r["crop_production_system"]]
            other_season = [x for x in others if x["season_name"] != r["season_name"]]
            overlap_system += bool(other_system)
            overlap_season += bool(other_season)
            related_systems.update(x["crop_production_system"] for x in other_system)
            related_seasons.update(x["season_name"] for x in other_season)
            all_specific += any((x["crop_production_system"] == "All (PS)") != (r["crop_production_system"] == "All (PS)")
                                for x in other_system)
        # All overlap counts above count distinct rows, equivalent to FNID-years in one stratum.
        distinct_shares = [assigned[fn]["admin_area_fraction"] for fn in district_years]
        raw_shares = [assigned[fn]["admin_area_fraction"] for fn in {r["fnid"] for r in rr}]
        ratio_mismatch = sum(
            abs(float(r["yield"]) - float(r["production"]) / float(r["area"]))
            > .20 * (float(r["production"]) / float(r["area"]))
            for r in rr if r["positive_area"] and r["positive_production"] and r["positive_yield"]
        )
        first = rr[0]
        out = {
            "BCODE": first["BCODE"], "Basin_Name": first["Basin_Name"], "dominant_bcu": key[0],
            "country_code": first["country_code"], "product": key[1], "season_name": key[2],
            "crop_production_system": key[3], "raw_rows_spatial80_all_years": len(rr),
            "raw_districts_spatial80_all_years": len(raw_shares),
            "qc0_rows": sum(r["qc_flag"] == "0" for r in rr),
            "positive_area_rows": sum(r["positive_area"] for r in rr),
            "positive_production_rows": sum(r["positive_production"] for r in rr),
            "positive_yield_rows": sum(r["positive_yield"] for r in rr),
            "yield_ratio_mismatch_gt20pct_rows": ratio_mismatch,
            "joint_qc0_positive_rows_all_years": len(valid),
            "joint_qc0_positive_rows_1981_2024": len(period_rows),
            "valid_district_years_1981_2024": len(period_rows),
            "valid_districts_1981_2024": len(district_years),
            "qualified_districts_8years_run5": len(qualified),
            "qualified_district_years_1981_2024": sum(len(district_years[fn]) for fn in qualified),
            "spatial_share_min_valid_district": round(min(map(float, distinct_shares)), 6) if distinct_shares else "",
            "spatial_share_median_valid_district": round(statistics.median(map(float, distinct_shares)), 6) if distinct_shares else "",
            "spatial_share_max_valid_district": round(max(map(float, distinct_shares)), 6) if distinct_shares else "",
            "spatial_share_min_all_districts": round(min(map(float, raw_shares)), 6),
            "spatial_share_median_all_districts": round(statistics.median(map(float, raw_shares)), 6),
            "spatial_share_max_all_districts": round(max(map(float, raw_shares)), 6),
            "spatial_rule": "unique maximum admin polygon overlap in BCU; share>=0.80; one BCU per FNID",
            "same_season_other_system_fnid_years": overlap_system,
            "other_season_same_product_fnid_years": overlap_season,
            "all_vs_other_system_fnid_years": all_specific,
            "other_system_labels_same_season": "; ".join(sorted(related_systems)),
            "other_season_labels_same_fnid_year": "; ".join(sorted(related_seasons)),
            "pilot_103_existing": key in pilot_keys,
            "pilot_B_like_numeric_diagnostic": b_pass,
            "new_bcu_vs_pilot40": key[0] not in pilot_bcu,
            "new_basin_vs_pilot17": first["BCODE"] not in pilot_basins,
            "decision_status": status, "decision_reason": reason,
            "water_source_status": "NOT_VERIFIED_BY_PRODUCTION_SYSTEM_LABEL",
        }
        out.update(span([r["year"] for r in valid], "valid_full"))
        out.update(span(years_districts, "valid_1981_2024"))
        out.update(pair_stats)
        out["two_district_years_list_1981_2024"] = ";".join(map(str, sorted(two_years)))
        rows.append(out)

    assert len(rows) == len({tuple(r[k] for k in KEY) for r in rows}) == 1674
    assert {(r["dominant_bcu"], r["product"]) for r in rows} == scope
    assert len({r["BCODE"] for r in rows}) == 22
    assert sum(r["yield_ratio_mismatch_gt20pct_rows"] for r in rows) == 0
    assert {tuple(r[k] for k in KEY) for r in rows if r["pilot_103_existing"]} == pilot_keys
    assert {tuple(r[k] for k in KEY) for r in rows if r["pilot_B_like_numeric_diagnostic"] and r["product"] in {"Rice", "Maize", "Sorghum"}} == pilot_keys
    # Reconcile the independent raw calculation with every existing pilot metric.
    by_key = {tuple(r[k] for k in KEY): r for r in rows}
    for baseline in pilot:
        r = by_key[tuple(baseline[k] for k in KEY)]
        for old, new in (("n_qualified_districts", "qualified_districts_8years_run5"),
                         ("n_years_two_districts", "two_district_years"),
                         ("longest_two_districts", "two_district_longest")):
            assert int(baseline[old]) == r[new], f"Pilot mismatch {old}: {baseline}"

    full_path = OUTPUT / "seasonal_series_all_products.csv"
    fields = list(rows[0])
    write(full_path, rows, fields)
    # Short, transparent sample of new products, prioritizing genuinely new BCU.
    candidates = [r for r in rows if r["decision_status"] == "PROVISIONAL_NEW_NUMERIC"
                  and r["product"] not in {"Rice", "Maize", "Sorghum"}]
    candidates.sort(key=lambda r: (not r["new_basin_vs_pilot17"], not r["new_bcu_vs_pilot40"],
                                   -r["two_district_longest"], -r["two_district_years"], r["product"], r["dominant_bcu"]))
    shortlisted = []
    seen_bcu_product = set()
    for r in candidates:
        pair = (r["dominant_bcu"], r["product"])
        if pair in seen_bcu_product:
            continue
        shortlisted.append(r)
        seen_bcu_product.add(pair)
        if len(shortlisted) == 20:
            break
    short_fields = ["BCODE", "dominant_bcu", "country_code", "product", "season_name", "crop_production_system",
                    "qualified_districts_8years_run5", "valid_district_years_1981_2024", "two_district_years",
                    "two_district_longest", "two_district_internal_missing", "two_district_gap_fraction",
                    "new_bcu_vs_pilot40", "new_basin_vs_pilot17", "decision_status"]
    write(OUTPUT / "new_candidate_examples.csv", shortlisted, short_fields)

    qa = {
        "input_sha256": {name: sha(path) for name, path in source_paths.items()},
        "pilot_103_member_sha256": PIN["pilot_103_member"], "upstream_commit": PIN["upstream_commit"],
        "b_handoff_zip_sha256": PIN["b_handoff_zip"],
        "repo_base_commit": PIN["repository_base_commit"],
        "source_rows": source_count, "source_products": len(source_products),
        "old_catalog_bcu_product_keys": len(scope), "old_catalog_products": 91,
        "old_catalog_bcu": len(scope_bcu), "spatial80_raw_rows": spatial_count,
        "output_bcu_product_coverage_exact": True, "output_bcu": len({r["dominant_bcu"] for r in rows}),
        "output_basins": len({r["BCODE"] for r in rows}),
        "spatial80_valid_full_rows": full_valid, "seasonal_strata": len(rows),
        "unique_source_keys": len(raw_keys), "unique_catalog_keys": len(rows),
        "country_crop_year_coverage_upper_bound_pass": True,
        "pilot_exact_reconciliation": True, "pilot_existing_keys": len(pilot_keys),
        "diagnostic_pass_total": sum(r["pilot_B_like_numeric_diagnostic"] for r in rows),
        "new_nonpilot_product_candidate_strata": len(candidates),
        "new_nonpilot_product_candidate_products": len({r["product"] for r in candidates}),
        "new_nonpilot_product_candidate_bcu": len({r["dominant_bcu"] for r in candidates}),
        "new_candidate_bcu_outside_pilot40": len({r["dominant_bcu"] for r in candidates if r["new_bcu_vs_pilot40"]}),
        "new_candidate_basins_outside_pilot17": len({r["BCODE"] for r in candidates if r["new_basin_vs_pilot17"]}),
        "status_counts": dict(Counter(r["decision_status"] for r in rows)),
        "period_and_rules": {"benchmark_window": "1981–2024", "district": "at least 8 valid years and longest run >=5",
                             "A_comparison": ">=2 qualified districts, >=10 years with >=2 valid districts, longest two-district run >=6",
                             "B_comparison": "A plus gap fraction <=0.30 between first/last two-district years; diagnostic only for new crops",
                             "full_source_years": "1960–2026 retained separately", "spatial": "maximum BCU polygon area fraction >=0.80"},
        "output_sha256": {"seasonal_series_all_products.csv": sha(full_path),
                          "new_candidate_examples.csv": sha(OUTPUT / "new_candidate_examples.csv")},
    }
    (OUTPUT / "catalog_qa.json").write_text(json.dumps(qa, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: qa[k] for k in ("seasonal_strata", "diagnostic_pass_total", "new_nonpilot_product_candidate_strata", "status_counts")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
