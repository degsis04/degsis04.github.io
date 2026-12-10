#!/usr/bin/env python3
"""Reproduce the Burkina Faso -> Ghana Upper East feasibility audit; requires GDAL/OGR.

Run with /usr/bin/python3 and explicit paths to pinned HarvestStat v1.2 CSV,
boundary GPKG, HydroBASINS Africa level 6 GeoJSON, existing BCU crosswalk and
CHIRPS monthly panel. The HydroBASINS input must preserve NEXT_DOWN/ENDO.
No regression, caloric conversion, discharge or field delivery is inferred.
"""
import argparse
import collections
import csv
import hashlib
import json
from pathlib import Path
from osgeo import ogr, osr

ogr.UseExceptions()


def rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        yield from csv.DictReader(f)


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    for key in ("harvest", "boundaries", "hydro", "crosswalk", "chirps", "output"):
        ap.add_argument("--" + key, required=True, type=Path)
    a = ap.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    inputs = {k: str(getattr(a, k)) for k in ("harvest", "boundaries", "hydro", "crosswalk", "chirps")}
    hashes = {k: sha(getattr(a, k)) for k in inputs}
    assert hashes["harvest"] == "f659e121e315b9d8656699e4b16421ed3b313e4c8d09d15199452000836dbef9"
    assert hashes["boundaries"] == "259e152dcae5b8629b2b76f789abb114219e07347a1dc1efaf8185281f7d028e"
    assert hashes["hydro"] == "7351b5f5bb38c2012a9293cdd68d11bcd72360187daea1215f59f09c5bae5a33"
    assert hashes["crosswalk"] == "355686d9a14444636abb8d37df8cc23e6941da1423f1b33393d960122956b902"
    assert hashes["chirps"] == "16a9cdfadea360e552e24bf3f566d8835770c622dd339b1cf603269026e80170"

    cross = {r["fnid"]: r for r in rows(a.crosswalk)
             if r["BCCODE"] in {"VOLT_BEN", "VOLT_GHA", "VOLT_BFA"}
             and float(r["admin_area_fraction"]) >= .8}
    shapes = ogr.Open(str(a.boundaries))
    geom = {f["fnid"]: f.GetGeometryRef().Clone() for f in shapes.GetLayer()
            if f["fnid"] in cross}
    hyd = ogr.Open(str(a.hydro))
    network = {str(f["HYBAS_ID"]): (str(f["NEXT_DOWN"]), int(f["ENDO"]), f.GetGeometryRef().Clone())
               for f in hyd.GetLayer()}

    def containing(pt):
        found = [k for k, (_, _, shape) in network.items() if shape.Contains(pt)]
        assert len(found) == 1, (pt.ExportToWkt(), found)
        return found[0]

    def path(source, dest):
        seen, ordered, curr = set(), [], source
        while curr in network and curr not in seen:
            if curr == dest:
                return ordered + [curr]
            seen.add(curr)
            ordered.append(curr)
            if network[curr][1] == 2:
                break
            curr = network[curr][0]
        return None

    source_id = {f: containing(g.Centroid()) for f, g in geom.items()}
    gh = "GH2018A110"  # Upper East; one and the same outcome territory
    target_id = source_id[gh]
    s = osr.SpatialReference(); s.ImportFromEPSG(4326)
    t = osr.SpatialReference(); t.ImportFromEPSG(6933)
    transform = osr.CoordinateTransformation(s, t)

    def area(g):
        p = g.Clone(); p.Transform(transform); return p.GetArea()

    def majority_upstream(f, destination_id):
        g = geom[f]; whole = area(g)
        major, share = max(((k, area(g.Intersection(hg)) / whole)
                            for k, (_, _, hg) in network.items() if hg.Intersects(g)),
                           key=lambda kv: kv[1])
        return major, share, bool(path(major, destination_id))

    src = sorted(f for f in geom if cross[f]["BCCODE"] == "VOLT_BFA"
                 and source_id[f] != target_id and path(source_id[f], target_id)
                 and majority_upstream(f, target_id)[1] >= .6
                 and majority_upstream(f, target_id)[2])
    assert len(src) == 4
    source_checks = []
    for f in src:
        p = geom[f]; whole = area(p)
        fractions = sorted(((k, area(p.Intersection(hg)) / whole)
                            for k, (_, _, hg) in network.items() if hg.Intersects(p)),
                           key=lambda x: -x[1])
        major, share = fractions[0]
        assert share >= .6 and path(major, target_id), (f, major, share)
        source_checks.append({"fnid": f, "BCU_share": float(cross[f]["admin_area_fraction"]),
                              "majority_hybas_id": major, "majority_share": round(share, 5),
                              "centroid_hybas_id": source_id[f]})
    tg = geom[gh]; whole = area(tg)
    destination = []
    source_to_target_routes = [path(x["majority_hybas_id"], target_id)[1:]
                               for x in source_checks]
    for k, (_, endo, shape) in network.items():
        if not shape.Intersects(tg):
            continue
        fr = area(shape.Intersection(tg)) / whole
        if fr > .0001:
            on_path = bool(path(target_id, k)) or any(k in route for route in source_to_target_routes)
            destination.append({"hybas_id": k, "territory_share": round(fr, 5),
                                "on_source_to_outlet_route": on_path, "endo": endo})
    destination.sort(key=lambda x: -x["territory_share"])

    weather = collections.Counter()
    for r in rows(a.chirps):
        if r["fnid"] in src + [gh, "GH2018A116"] and r["rainfall_mm_month"] and r["grid_status"] == "VALID":
            weather[r["fnid"]] += 1
    assert all(weather[f] == 528 for f in src + [gh])

    years = collections.defaultdict(set)
    keys = set()
    for r in rows(a.harvest):
        f = r["fnid"]
        if f not in src + [gh]:
            continue
        key = tuple(r[k] for k in ("fnid", "product", "season_name", "crop_production_system", "harvest_year"))
        assert key not in keys, ("duplicate raw key", key)
        keys.add(key)
        if r["qc_flag"] != "0" or not all(float(r[k] or 0) > 0 for k in ("area", "production", "yield")):
            continue
        y = int(r["harvest_year"])
        if 1981 <= y <= 2024:
            years[key[:4]].add(y)

    results = []
    for (f, crop, season, system), gy in sorted(years.items()):
        if f != gh:
            continue
        by_year = collections.defaultdict(set)
        by_exact = collections.defaultdict(set)
        upstream_strata = set()
        for (u, c, us, up), uy in years.items():
            if u not in src or c != crop:
                continue
            upstream_strata.add((us, up))
            for y in uy:
                by_year[y].add(u)
                if (us, up) == (season, system):
                    by_exact[y].add(u)
        common = sorted(y for y in gy if len(by_year[y]) >= 2)
        if not common:
            continue
        exact = sorted(y for y in gy if len(by_exact[y]) >= 2)
        results.append({"downstream_fnid": gh, "downstream_BCU": "VOLT_GHA",
                        "upstream_BCU": "VOLT_BFA", "upstream_fnids": ";".join(src),
                        "product": crop, "downstream_season": season, "downstream_system": system,
                        "upstream_season_systems": ";".join(s + "/" + p for s, p in sorted(upstream_strata)),
                        "downstream_valid_years": len(gy), "common_years_at_least_2_upstream": len(common),
                        "common_years_list": ";".join(map(str, common)),
                        "exact_original_stratum_years": len(exact),
                        "exact_original_stratum_years_list": ";".join(map(str, exact)),
                        "local_CHIRPS_valid_months": weather[gh],
                        "upstream_CHIRPS_valid_months_each": 528,
                        "upstream_deficit_status": "joinable_monthly_district_not_catchment_aligned",
                        "observed_discharge_on_route": "not_obtained",
                        "field_water_link": "not_verified"})
    assert len({(r["downstream_fnid"], r["product"], r["downstream_season"], r["downstream_system"])
                for r in results}) == len(results)

    # A compact, reproducible comparison with the other strong Volta pair.
    screen_years = collections.defaultdict(set, years)
    for r in rows(a.harvest):
        if r["fnid"] not in {"GH2018A116"} | {u for u in geom if cross[u]["BCCODE"] == "VOLT_BEN"}:
            continue
        if r["qc_flag"] != "0" or not all(float(r[k] or 0) > 0 for k in ("area", "production", "yield")):
            continue
        y = int(r["harvest_year"])
        if 1981 <= y <= 2024:
            key = tuple(r[k] for k in ("fnid", "product", "season_name", "crop_production_system"))
            screen_years[key].add(y)
    screens = []
    for label, upstream_bcu, dest, chosen_crops in (
        ("Benin_to_Ghana_Oti", "VOLT_BEN", "GH2018A116", ("Cassava", "Yams", "Maize", "Sorghum")),
        ("Burkina_to_Ghana_Upper_East", "VOLT_BFA", gh,
         ("Maize", "Rice", "Groundnuts (In Shell)", "Millet", "Sorghum"))):
        dest_id = source_id[dest]
        qualifying = []
        for u, ug in geom.items():
            if cross[u]["BCCODE"] != upstream_bcu or source_id[u] == dest_id or not path(source_id[u], dest_id):
                continue
            major, major_share = max(((k, area(ug.Intersection(hg)) / area(ug))
                                      for k, (_, _, hg) in network.items() if hg.Intersects(ug)),
                                     key=lambda kv: kv[1])
            if major_share >= .6 and path(major, dest_id):
                qualifying.append(u)
        crop_yr = []
        for c in chosen_crops:
            gy = set().union(*(ys for (f, crop, s0, ps0), ys in screen_years.items()
                               if f == dest and crop == c))
            n = collections.Counter(y for (u, crop, s0, ps0), ys in screen_years.items()
                                    if u in qualifying and crop == c for y in ys)
            crop_yr.append({y for y in gy if n[y] >= 2})
        sync = sorted(set.intersection(*crop_yr))
        screens.append({"pair": label, "downstream_fnid": dest,
                        "upstream_majority_connected_districts": len(qualifying),
                        "comparison_products": ";".join(chosen_crops),
                        "all_comparison_products_same_years": len(sync),
                        "same_years_list": ";".join(map(str, sync)),
                        "local_CHIRPS_valid_months": weather[dest]})
    with (a.output / "volta_pair_screen.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(screens[0]), lineterminator="\n"); w.writeheader(); w.writerows(screens)
    out = a.output / "upper_east_pair_crop_year_coverage.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0]), lineterminator="\n"); w.writeheader(); w.writerows(results)
    checks = {"input_sha256": hashes, "hydro_level": 6, "hydro_target_hybas_id": target_id,
              "source_districts": source_checks, "downstream_region_hydro_overlays": destination,
              "valid_local_months": dict(weather), "raw_keys_checked": len(keys),
              "output_unique_rows": len(results), "caveat": "A connected subbasin does not locate a crop field, intake or water delivery."}
    (a.output / "upper_east_network_qa.json").write_text(json.dumps(checks, ensure_ascii=False, indent=2) + "\n")
    print(out, len(results), "rows")


if __name__ == "__main__":
    main()
