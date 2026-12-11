"""Inventory current official FAOSTAT FBS and SUA bulk downloads (no estimates)."""

import csv
import hashlib
import io
import json
import pathlib
import urllib.request
import zipfile

OUT = pathlib.Path(__file__).resolve().parents[1] / "results/national_food_context_v1"


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "research-reproduction/1.0"})
    with urllib.request.urlopen(req, timeout=180) as response:
        return response.read(), response.url


def download(domain, fallback):
    api = f"https://faostatservices.fao.org/api/v1/en/bulkdownloads/{domain}/"
    urls = []
    try:
        payload, _ = get(api)
        metadata = json.loads(payload)
        print(domain, "API_METADATA", str(metadata)[:6000])
        def find_links(node):
            if isinstance(node, dict):
                for value in node.values():
                    find_links(value)
            elif isinstance(node, list):
                for value in node:
                    find_links(value)
            elif isinstance(node, str) and node.startswith("https://") and node.lower().endswith(".zip"):
                urls.append(node)
        find_links(metadata)
    except Exception as exc:
        print(domain, "API_METADATA_ERROR", repr(exc))
    urls += [fallback]
    errors = []
    for url in dict.fromkeys(urls):
        if "normalized" not in url.lower():
            continue
        try:
            data, actual_url = get(url)
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                members = archive.namelist()
                csv_name = next(x for x in members if x.lower().endswith(".csv") and "all_data" in x.lower())
                with archive.open(csv_name) as stream:
                    reader = csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", errors="replace"))
                    fieldnames = reader.fieldnames
                    items = set()
                    elements = set()
                    areas = set()
                    years = set()
                    count = 0
                    for row in reader:
                        count += 1
                        items.add((row.get("Item Code", ""), row.get("Item", "")))
                        elements.add((row.get("Element Code", ""), row.get("Element", ""), row.get("Unit", "")))
                        areas.add((row.get("Area Code (M49)", ""), row.get("Area", "")))
                        years.add(row.get("Year", ""))
            return {"url": actual_url, "sha256": hashlib.sha256(data).hexdigest(),
                    "bytes": len(data), "csv_member": csv_name, "members": members,
                    "rows": count, "columns": fieldnames, "items": sorted(items),
                    "elements": sorted(elements), "areas": sorted(areas),
                    "years": sorted(years)}
        except Exception as exc:
            errors.append((url, repr(exc)))
    raise RuntimeError(f"No normalized {domain} archive available: {errors}")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for domain, url in [
        ("FBS", "https://files-faostat.fao.org/production/FBS/FoodBalances_E_All_Data_(Normalized).zip"),
        ("SUA", "https://files-faostat.fao.org/production/SUA/SUA_E_All_Data_(Normalized).zip"),
    ]:
        obj = download(domain, url)
        (OUT / f"official_{domain.lower()}_inventory.json").write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")
        print(domain, obj["url"], obj["sha256"], obj["rows"], len(obj["items"]), len(obj["elements"]))
