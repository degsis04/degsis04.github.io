#!/usr/bin/env python3
"""Upper East crop-year and two rainfall signals; diagnostic only, no regression.

Run with /usr/bin/python3 (GDAL/OGR). Inputs are deliberately pinned. The
upstream signal uses district-wide CHIRPS means as proxies on clipped district
areas; it is NOT pixel-level rain over the full catchment or observed runoff.
"""
import argparse
import collections
import csv
import hashlib
import json
import math
from pathlib import Path
from osgeo import ogr, osr

ogr.UseExceptions()
EXPECTED = {
    "harvest": "f659e121e315b9d8656699e4b16421ed3b313e4c8d09d15199452000836dbef9",
    "boundary": "259e152dcae5b8629b2b76f789abb114219e07347a1dc1efaf8185281f7d028e",
    "hydro": "7351b5f5bb38c2012a9293cdd68d11bcd72360187daea1215f59f09c5bae5a33",
    "monthly": "16a9cdfadea360e552e24bf3f566d8835770c622dd339b1cf603269026e80170",
    "calendar": "c913a629bf11d998d46097082a55ee784fd9b05d60a4e4545df7e2f302ec36be",
    "jrc": "160e7cafb314eee59d0f2dc342c5a44fea45f67242327f0b1e8ec15299c839c0",
}
TARGET = "GH2018A110"
INLET = "1060803360"  # level-6 polygon of Upper East; coarse reach, not border coordinate
MONTHS = (6, 7, 8, 9)  # fixed in advance: after statistical planting (Jun), before harvest (Oct)
PERIODS = {**{y: "main_1997_2008" for y in range(1997, 2009)},
           **{y: "check_2009_2012" for y in range(2009, 2013)},
           **{y: "check_2020_2022" for y in range(2020, 2023)}}
FOUR = {"BF2020A21300", "BF2020A24901", "BF2020A25101", "BF2020A25404"}


def read(path):
    with path.open(newline="", encoding="utf-8-sig") as f:
        yield from csv.DictReader(f)


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write(path, records):
    assert records
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(records[0]), lineterminator="\n")
        w.writeheader(); w.writerows(records)


def number(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError):
        return None


def main():
    ap = argparse.ArgumentParser()
    for k in (*EXPECTED, "out"):
        ap.add_argument("--" + k, required=True, type=Path)
    a = ap.parse_args(); a.out.mkdir(parents=True, exist_ok=True)
    hashes = {k: sha(getattr(a, k)) for k in EXPECTED}
    assert hashes == EXPECTED, (hashes, EXPECTED)

    layer = ogr.Open(str(a.hydro))
    net = {str(f["HYBAS_ID"]): (str(f["NEXT_DOWN"]), int(f["ENDO"]), f.GetGeometryRef().Clone())
           for f in layer.GetLayer()}
    assert INLET in net

    def reaches(k):
        seen = set()
        while k in net and k not in seen:
            if k == INLET:
                return True
            seen.add(k)
            if net[k][1] == 2:
                break
            k = net[k][0]
        return False

    upstream = sorted(k for k in net if k != INLET and reaches(k))
    assert len(upstream) == 10
    source = osr.SpatialReference(); source.ImportFromEPSG(4326)
    equal_area = osr.SpatialReference(); equal_area.ImportFromEPSG(6933)
    proj = osr.CoordinateTransformation(source, equal_area)

    def km2(g):
        p = g.Clone(); p.Transform(proj); return p.GetArea() / 1e6

    full_area = sum(km2(net[k][2]) for k in upstream)
    ds = ogr.Open(str(a.boundary))
    admin = {f["fnid"]: (f["country_code"], f.GetGeometryRef().Clone()) for f in ds.GetLayer()}
    assert TARGET in admin
    pieces = []
    for fnid, (country, g) in admin.items():
        if country != "BF":
            continue
        for k in upstream:
            pg = net[k][2]
            if g.Intersects(pg):
                ar = km2(g.Intersection(pg))
                if ar > 1e-6:
                    pieces.append((fnid, k, ar))
    admin_area = collections.defaultdict(float)
    for f, k, ar in pieces:
        admin_area[f] += ar

    # Existing monthly panel is a mean over each WHOLE district. A clipped area
    # weights its proxy, but does not magically clip the original CHIRPS grid.
    monthly = {}
    counts = collections.Counter()
    candidates = set(admin_area) | {TARGET}
    for r in read(a.monthly):
        f = r["fnid"]
        if f not in candidates:
            continue
        key = (f, int(r["year"]), int(r["month"]))
        assert key not in monthly, ("duplicate monthly key", key)
        val = number(r["rainfall_mm_month"])
        if val is not None and r["grid_status"] == "VALID":
            monthly[key] = val; counts[f] += 1
        else:
            monthly[key] = None
    included = sorted(f for f in admin_area if counts[f] == 528)
    assert len(included) == 19 and counts[TARGET] == 528
    weights_total = sum(admin_area[f] for f in included)
    weights = {f: admin_area[f] / weights_total for f in included}
    assert abs(sum(weights.values()) - 1) < 1e-12
    weight_rows = [{"fnid": f, "hybas_id": k, "intersection_km2_EPSG6933": round(ar, 5),
                    "piece_weight_in_partial_index": round(ar/weights_total, 10),
                    "district_total_connected_km2": round(admin_area[f], 5),
                    "district_weight_in_partial_index": round(weights[f], 10),
                    "district_valid_months_1981_2024": counts[f]}
                   for f, k, ar in sorted(pieces) if f in included]
    write(a.out / "upstream_intersection_weights.csv", weight_rows)

    def season(f, year):
        vals = [monthly.get((f, year, m)) for m in MONTHS]
        return sum(vals) if all(v is not None for v in vals) else None

    annual = {}
    for y in range(1981, 2025):
        loc = season(TARGET, y)
        us = {f: season(f, y) for f in included}
        upper = sum(weights[f] * us[f] for f in included) if all(v is not None for v in us.values()) else None
        annual[y] = (loc, upper)
    assert all(all(v is not None for v in annual[y]) for y in range(1981, 2025))
    ref = range(1981, 2011)
    avg = [sum(annual[y][i] for y in ref)/30 for i in (0, 1)]
    sd = [math.sqrt(sum((annual[y][i]-avg[i])**2 for y in ref)/29) for i in (0, 1)]
    assert all(v > 0 for v in sd)
    rainfall = []
    for y in PERIODS:
        lo, up = annual[y]
        lz, uz = (lo-avg[0])/sd[0], (up-avg[1])/sd[1]
        rainfall.append({"harvest_year": y, "period": PERIODS[y],
                         "months": ";".join(map(str, MONTHS)),
                         "local_upper_east_mm": round(lo, 4),
                         "upstream_partial_mm": round(up, 4),
                         "local_anomaly_mm_1981_2010": round(lo-avg[0], 4),
                         "upstream_anomaly_mm_1981_2010": round(up-avg[1], 4),
                         "local_z_1981_2010": round(lz, 5),
                         "upstream_partial_z_1981_2010": round(uz, 5),
                         "opposite_anomaly_sign": lz*uz < 0,
                         "upstream_spatial_share": round(weights_total/full_area, 6),
                         "upstream_aggregation": "area_weighted_BF_district_means_partial"})
    write(a.out / "rain_signal_years.csv", rainfall)

    calendar_flags = {r["crop"]: r for r in read(a.calendar) if r["fnid"] == TARGET}
    jrc = {r["crop_name"]: r for r in read(a.jrc)
           if r["name0_shr"] == "Ghana" and r["name1_shr"] == "Upper East"}
    raw = {}
    all_products = set()
    for r in read(a.harvest):
        if r["fnid"] != TARGET:
            continue
        y = int(r["harvest_year"])
        if y not in PERIODS:
            continue
        assert r["season_name"] == "Main" and r["crop_production_system"] == "All (PS)"
        key = (y, r["product"])
        assert key not in raw, ("duplicate outcome key", key)
        raw[key] = r; all_products.add(r["product"])
    assert len(all_products) == 8
    joined = {int(r["harvest_year"]): r for r in rainfall}
    panel = []
    for y in PERIODS:
        for product in sorted(all_products):
            r = raw.get((y, product))
            vals = {k: number(r[k]) if r else None for k in ("area", "production", "yield")}
            if r is None:
                status = "NO_SOURCE_ROW"
            elif r["qc_flag"] != "0":
                status = "EXCLUDED_QC_" + r["qc_flag"]
            elif any(v is None for v in vals.values()):
                status = "EXCLUDED_MISSING_OUTCOME"
            elif any(v <= 0 for v in vals.values()):
                status = "EXCLUDED_NONPOSITIVE_OUTCOME"
            elif abs(vals["production"]/vals["area"] - vals["yield"])/vals["yield"] > .2:
                status = "EXCLUDED_YIELD_RATIO_MISMATCH"
            else:
                status = "VALID_NUMERIC_PROVISIONAL_WINDOW"
            if r:
                assert (r["planting_month"], r["harvest_month"]) == ("6", "10")
            flag = calendar_flags.get(product)
            phenology = "JRC_PROVISIONAL_NOT_FIELD_VERIFIED" if flag else "METADATA_ONLY_NO_FIELD_VALIDATION"
            if flag:
                assert flag["actual_phenology_verified"] == "False"
                assert flag["jrc_crop_season"] in jrc
            reference = jrc[flag["jrc_crop_season"]] if flag else None
            panel.append({"fnid": TARGET, "harvest_year": y, "product": product,
                          "period": PERIODS[y], "source_row_present": r is not None,
                          "original_season": r["season_name"] if r else "",
                          "original_system": r["crop_production_system"] if r else "",
                          "planting_month_metadata": r["planting_month"] if r else "",
                          "harvest_month_metadata": r["harvest_month"] if r else "",
                          "qc_flag": r["qc_flag"] if r else "",
                          "area_ha": r["area"] if r else "",
                          "production_tonnes": r["production"] if r else "",
                          "yield_tonnes_per_ha": r["yield"] if r else "",
                          "outcome_status": status, "physical_season_status": phenology,
                          "JRC_reference_sowing_dekads": (reference["sos_s"]+"-"+reference["sos_e"]) if reference else "",
                          "JRC_reference_end_dekads": (reference["eos_s"]+"-"+reference["eos_e"]) if reference else "",
                          "rain_window_status": "FIXED_JUN_SEP_PROXY_NOT_PHYSICAL_SEASON",
                          "rain_lag_months": 0,
                          **{k: v for k, v in joined[y].items() if k not in ("harvest_year", "period")}})
    assert len(panel) == len(PERIODS)*len(all_products)
    assert len({(r["harvest_year"], r["product"]) for r in panel}) == len(panel)
    write(a.out / "upper_east_year_product_panel.csv", panel)

    main = [r for r in rainfall if r["period"] == "main_1997_2008"]
    l = [float(r["local_z_1981_2010"]) for r in main]
    u = [float(r["upstream_partial_z_1981_2010"]) for r in main]
    ml, mu = sum(l)/len(l), sum(u)/len(u)
    vl = sum((x-ml)**2 for x in l); vu = sum((x-mu)**2 for x in u)
    cov = sum((x-ml)*(y-mu) for x,y in zip(l,u))
    corr = cov / math.sqrt(vl*vu)
    residual_sd = math.sqrt((vu - cov**2/vl)/(len(l)-1))
    valid = lambda p: sum(r["outcome_status"] == "VALID_NUMERIC_PROVISIONAL_WINDOW"
                          for r in panel if r["period"] == p)
    product_counts = {c: {p: sum(r["product"] == c and r["period"] == p and
                               r["outcome_status"] == "VALID_NUMERIC_PROVISIONAL_WINDOW" for r in panel)
                          for p in set(PERIODS.values())} for c in sorted(all_products)}
    intervening = collections.Counter()
    for r in read(a.harvest):
        if r["fnid"] != TARGET or not 2013 <= int(r["harvest_year"]) <= 2019:
            continue
        if r["qc_flag"] == "0" and all(number(r[k]) is not None and number(r[k]) > 0
                                        for k in ("area", "production", "yield")):
            intervening[int(r["harvest_year"])] += 1
    qa = {"input_sha256": hashes, "target_fnid": TARGET, "inlet_hybas_id": INLET,
          "upstream_hybas_ids_excluding_inlet": upstream,
          "hydro_upstream_polygon_area_km2": round(full_area, 4),
          "available_BF_intersecting_districts": len(admin_area),
          "included_BF_districts": len(included), "included_BF_fnids": included,
          "included_clipped_area_km2": round(weights_total, 4),
          "partial_upstream_fraction": round(weights_total/full_area, 6),
          "four_original_districts_clipped_area_km2": round(sum(admin_area[f] for f in FOUR),4),
          "four_original_districts_fraction": round(sum(admin_area[f] for f in FOUR)/full_area, 6),
          "missing_BF_districts": {f: round(admin_area[f],4) for f in admin_area if f not in included},
          "baseline_years": "1981-2010", "rain_months_fixed": list(MONTHS),
          "baseline_local_mean_mm": round(avg[0], 4), "baseline_upstream_mean_mm": round(avg[1], 4),
          "baseline_local_sd_mm": round(sd[0],4), "baseline_upstream_sd_mm": round(sd[1],4),
          "main_independent_years": len(main),
          "main_source_rows": sum(r["source_row_present"] for r in panel if r["period"]=="main_1997_2008"),
          "main_valid_outcome_rows": valid("main_1997_2008"),
          "extension_2009_2012_valid_rows": valid("check_2009_2012"),
          "extension_2020_2022_valid_rows": valid("check_2020_2022"),
          "valid_outcomes_by_product_period": product_counts,
          "intervening_2013_2019_valid_outcomes_by_year": {str(y): intervening[y] for y in range(2013,2020)},
          "opposite_sign_years": [r["harvest_year"] for r in main if r["opposite_anomaly_sign"]],
          "correlation_two_weather_signals_12years": round(corr,5),
          "upstream_residual_sd_z_after_local_weather_projection": round(residual_sd,5),
          "warning": "District CHIRPS means applied to clipped intersection; full upper catchment and field delivery unobserved."}
    (a.out / "rain_signal_qa.json").write_text(json.dumps(qa, ensure_ascii=False, indent=2)+"\n")
    draw_svg(a.out / "rain_signal_1997_2008.svg", main)
    print(json.dumps({k: qa[k] for k in ("main_independent_years", "main_valid_outcome_rows",
          "partial_upstream_fraction", "opposite_sign_years", "correlation_two_weather_signals_12years")}, ensure_ascii=False))


def draw_svg(path, main):
    w, h = 820, 420
    left, top, right, bottom = 68, 42, 26, 72
    xs = [left+i*(w-left-right)/(len(main)-1) for i in range(len(main))]
    vals = [[float(r[k]) for r in main] for k in ("local_z_1981_2010", "upstream_partial_z_1981_2010")]
    lim = max(2, math.ceil(max(abs(v) for series in vals for v in series)*2)/2)
    yy = lambda v: top+(lim-v)*(h-top-bottom)/(2*lim)
    lines = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Осадки Upper East и частичного верхового водосбора, отклонения от 1981–2010">',
             '<rect width="100%" height="100%" fill="white"/>',
             '<text x="68" y="23" font-family="Arial" font-size="17" font-weight="bold">Два сигнала осадков, июнь–сентябрь</text>']
    for tick in range(-int(lim),int(lim)+1):
        y=yy(tick)
        lines += [f'<line x1="{left}" y1="{y:.1f}" x2="{w-right}" y2="{y:.1f}" stroke="{("#566" if tick==0 else "#ddd")}"/>',
                  f'<text x="{left-12}" y="{y+4:.1f}" text-anchor="end" font-family="Arial" font-size="12">{tick}</text>']
    for x,r in zip(xs,main):
        lines.append(f'<text x="{x:.1f}" y="{h-bottom+20}" text-anchor="middle" font-family="Arial" font-size="11">{r["harvest_year"]}</text>')
    for series,col in zip(vals,("#214d92","#b34a2b")):
        pts=" ".join(f"{x:.1f},{yy(v):.1f}" for x,v in zip(xs,series))
        lines.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="2.5"/>')
        lines += [f'<circle cx="{x:.1f}" cy="{yy(v):.1f}" r="3" fill="{col}"/>' for x,v in zip(xs,series)]
    lines += ['<text x="68" y="384" fill="#214d92" font-family="Arial" font-size="13">● Местный дождь Upper East</text>',
              '<text x="350" y="384" fill="#b34a2b" font-family="Arial" font-size="13">● Частичный верховой индекс (19 районов БФ)</text>',
              '<text x="68" y="405" font-family="Arial" font-size="11">Аномалии в SD базового периода; осадки, не речной сток. Двенадцать годов, без связи с урожаем.</text>', '</svg>']
    path.write_text("\n".join(lines)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
