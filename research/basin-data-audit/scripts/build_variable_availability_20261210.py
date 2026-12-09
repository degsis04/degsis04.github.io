"""Rebuild the four-task availability table from frozen B/V archives and this repo.

Usage (from repository root):
  python research/basin-data-audit/scripts/build_variable_availability_20261210.py \
    --b-zip /path/B_final_handoff.zip --v-zip /path/V_final_handoff.zip \
    --output research/basin-data-audit/design/VARIABLE_AVAILABILITY_20261210.md

This checks keys and counts only. It does not refit a model or change source data.
"""

import argparse
import csv
import hashlib
import io
import zipfile
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "research/basin-data-audit/results"
KEY = ("dominant_bcu", "product", "season_name", "crop_production_system")
ROW_KEY = ("fnid", "product", "season_name", "crop_production_system", "harvest_year")
SOURCE_COMMIT = "b54ce7a9c3a2e27724c4411fcb423838fd257b1f"
EXPECTED_ZIP_SHA = {
    "b": "276f714cb15a7c3e95999c5247900067a350075d00ff40c004cc571f55710659",
    "v": "9af12ece4d68bb0600f075be553d1ffda3ef6c994033be5d16667ca3df7e13e5",
}
EXPECTED_REPO_SHA = {
    "calendar_qa_v1/clean_3crop_district_season_year_rows.csv": "6f67ca7b02563b61c4c191e738cc4cda8e1412a8a0e59be7b8d0ae77b3d65f96",
    "climate_panel/district_chirps_v3_monthly_1981_2024_with_anomalies.csv": "16a9cdfadea360e552e24bf3f566d8835770c622dd339b1cf603269026e80170",
    "season_outcome_crosswalk_v1/EXPLORATORY_not_causal_HarvestStat_x_JRC_x_CHIRPS_yield_weather.csv": "e60b19ff57aa20cbc228ee8eb4ab733b0562402dcff773458b3ecee79be4b7bc",
    "malawi_rainfed_weather_yield_v1/malawi_812_MAIN_RAINFED_exploratory_weather_yield_input.csv": "1a55579237102437ec45266ce1aab414e7871acd2e7578b08774722e5f4dcc8d",
}


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def read_zip_csv(archive, member):
    with archive.open(member) as handle:
        return list(csv.DictReader(io.TextIOWrapper(handle, encoding="utf-8-sig", newline="")))


def tuple_key(row, fields):
    return tuple(row[field] for field in fields)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--b-zip", required=True, type=Path)
    parser.add_argument("--v-zip", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    assert sha256(args.b_zip) == EXPECTED_ZIP_SHA["b"], "Different B archive version"
    assert sha256(args.v_zip) == EXPECTED_ZIP_SHA["v"], "Different V archive version"
    for path, digest in EXPECTED_REPO_SHA.items():
        assert sha256(BASE / path) == digest, f"Different repository input version: {path}"

    with zipfile.ZipFile(args.b_zip) as b, zipfile.ZipFile(args.v_zip) as v:
        assert b.testzip() is None and v.testzip() is None
        strata = read_zip_csv(b, "B10_output/B10_strata_103.csv")
        funnel = read_zip_csv(b, "B10_output/B10_funnel.csv")
        exposure = read_zip_csv(b, "B09_output/B09_exposure_103.csv")
        joins = read_zip_csv(v, "V11/V11_join_counts.csv")

    agriculture = read_csv(BASE / "calendar_qa_v1/clean_3crop_district_season_year_rows.csv")
    monthly = read_csv(BASE / "climate_panel/district_chirps_v3_monthly_1981_2024_with_anomalies.csv")
    joined = read_csv(BASE / "season_outcome_crosswalk_v1/EXPLORATORY_not_causal_HarvestStat_x_JRC_x_CHIRPS_yield_weather.csv")
    malawi = read_csv(BASE / "malawi_rainfed_weather_yield_v1/malawi_812_MAIN_RAINFED_exploratory_weather_yield_input.csv")

    eligible = {tuple_key(row, KEY) for row in strata}
    assert len(eligible) == 103
    ag = [row for row in agriculture if tuple_key(row, KEY) in eligible]
    rain = [row for row in joined if tuple_key(row, KEY) in eligible]
    assert len({tuple_key(row, ROW_KEY) for row in ag}) == len(ag)
    assert len({tuple_key(row, ROW_KEY) for row in rain}) == len(rain)
    assert {tuple_key(row, ROW_KEY) for row in rain} <= {tuple_key(row, ROW_KEY) for row in ag}
    assert all(row["qc_flag"] == "0" and all(float(row[f]) > 0 for f in ("area", "production", "yield")) for row in ag)
    assert all(row["crosswalk_phenology_status"] != "VERIFIED" for row in rain)

    stages = {row["stage"]: row for row in funnel}
    assert len(ag) == int(stages["B01_version_B_103"]["valid_FNID_stratum_harvest_year_rows_n"])
    complete = [row for row in rain if row["precip_total_mm_broad"] and row["precip_total_mm_core"]]
    assert all(row["window_data_status_broad"] == "COMPLETE" and row["window_data_status_core"] == "COMPLETE" for row in complete)
    assert len(ag) == 28972 and len(rain) == 7698 and len(complete) == 7650
    district_ids = {row["fnid"] for row in monthly}
    monthly_possible = [row for row in ag if row["fnid"] in district_ids]
    assert len(monthly_possible) == 14520
    assert len(malawi) == 812
    assert {(row["fnid"], row["harvest_year"]) for row in malawi} <= {
        (row["fnid"], row["harvest_year"]) for row in rain
        if row["country_code"] == "MW" and row["product"] == "Maize"
        and row["season_name"] == "Main" and row["crop_production_system"] == "Rainfed (PS)"
    }
    classes = Counter(row["decision_class"] for row in exposure)
    assert classes["river_candidate_only"] == 3
    candidate_keys = {tuple_key(row, KEY) for row in exposure if row["decision_class"] == "river_candidate_only"}
    candidate_ag = sum(tuple_key(row, KEY) in candidate_keys for row in ag)
    assert candidate_ag == 1280
    assert len(joins) == 6 and all(int(row["verified_rows_after_join"]) == 0 for row in joins)

    commit = SOURCE_COMMIT
    basins = len({row["BCODE"] for row in ag})
    bcu = len({row["dominant_bcu"] for row in ag})
    rain_bcu = len({row["dominant_bcu"] for row in rain})
    rain_basins = len({row["BCODE"] for row in rain})
    text = f"""# Пригодность переменных для четырёх исследовательских задач

Срез 10.12.2026. Репозиторий: `{commit}`; входы — архив Б (SHA-256 `{sha256(args.b_zip)}`) и архив В (SHA-256 `{sha256(args.v_zip)}`). Подтверждённое число строк относится **к названной комбинации переменных и единице**, а не к наличию всех компонентов причинной цепочки. «Предварительное» — уже созданная, но семантически не валидированная строка. Пустое пересечение обозначено как 0 подтверждённых **соединений**, а не как нулевой эффект или нулевой расход воды.

| Задача | Единица наблюдения | Существует в источниках → потенциально присоединяется → уже соединено | Пересечение территории и лет | Подтверждено / предварительно | Чего недостаёт | Допустимый вывод |
|---|---|---|---|---|---|---|
| **1. Урожайность, площадь, выпуск** | FNID × культура × исходный сезон × исходная система × год уборки | HarvestStat: `yield`, `area`, `production`, QC, месяц/год и FNID; TFDD: код бассейна и доля пересечения → район привязан к доминирующей BCU; 103 строгие страты уже отобраны. | {basins} бассейнов, {bcu} BCU, 103 страты; 1981–2024 по фактически доступным годам. | **{len(ag):,}** проверенных аграрных строк; из них {stages['B02_two_district_QC_years']['valid_FNID_stratum_harvest_year_rows_n']} в годах с ≥2 районами на страту. 0 дополнительных предварительных строк в определённой здесь строгой выборке. | Для сопоставления через границу: единое значение исходного сезона и системы, стабильность районных границ; `All` и `Rainfed` одного года не суммировать. | Описательная динамика районов и агрегатов при явном правиле агрегации; не эффект институтов. |
| **2. Сезонные осадки и урожайность** | Та же районная строка × два справочных сезонных окна CHIRPS | Месячный CHIRPS есть для 253 FNID (1981–2024); по FNID месячный ряд географически доступен для **{len(monthly_possible):,}** строгих аграрных строк ({len({r['fnid'] for r in monthly_possible})} FNID), но их сезон ещё не соединён. JRC + CHIRPS уже соединены с HarvestStat для {len(rain):,} строгих строк; у {len(complete):,} есть оба полных окна и нормированные аномалии. | Готовое соединение: {rain_basins} бассейна (Нигер, Вольта, Замбези), {rain_bcu} BCU, {len({tuple_key(r, KEY) for r in rain})} страты, 1981–2023. Пилот Малави: 812 строк внутри готового соединения. | **0** строк с независимо подтверждённым физическим сезоном; **{len(complete):,}** предварительно соединённых строк с двумя полными окнами. Ещё {len(rain)-len(complete)} строк имеют неполные окна и не входят в этот знаменатель. | Независимая сверка физического сезона и системы FNID × год; охват остальных BCU и чувствительность к календарю. | Предварительная описательная связь погодного индекса с урожайностью; пилот Малави не добавлять второй раз и не трактовать как эффект институтов. |
| **3. Речная вода или орошение сверх осадков** | Обслуживаемый участок/сектор/casier × культура × физический сезон × год уборки; район — только географический контекст | MIRCA/GMIA дают модельную площадь/источник орошения; гидропосты и документы по трём объектам существуют отдельно. {classes['river_candidate_only']} строгие рисовые страты ({candidate_ag:,} аграрных районных строк) отмечены **только кандидатами**, но не имеют общего ключа участка, забора, сезонных м³ и исхода. | Кандидаты: Malanville (Нигер/Бенин), Office du Niger (Нигер/Мали), Sourou/Niassan (Вольта/Буркина-Фасо); периоды аграрных рядов различны. Общего проверенного участка × сезона × года нет. | **0** подтверждённых и **0** предварительно соединённых наблюдений «подача × урожай». {candidate_ag:,} строк — контекст кандидатов, не числитель теста. | Исполнительная GIS забора и обслуженных полей; ряд расхода/водозабора и фактически доставленных м³ по сезону; тот же объект и урожай. | Описать документированный маршрут и пробелы; добавочная роль воды пока не проверена. |
| **4. Институты и устойчивость производства** | Исполненное решение × затронутый забор × обслуженный участок × физический сезон × исход урожая, с датами и сравнением | Договоры, нормы, протоколы и отдельные гидро/агро ряды существуют; V11 проверяет ключи по новому Di и Office du Niger. Ни один шаг `решение → вода → поле → урожай` не соединён. | Новый Di: провинциальный рис 2015–2023 не равен секторному; Office du Niger: исторический Q и кандидатные месячные ряды не совпадают с современной панелью casier. Совместное окно с одним ID неизвестно. | **0** подтверждённых и **0** предварительно соединённых полных цепочек; шесть проверок соединения V11 дают 0 допустимых строк. | Датированное исполнение межгосударственного решения, передача к забору, сезонная подача, урожай тех же полей, сопоставимый период и группа. | Только аудит институтов и измеримости; связи с устойчивостью или причинного эффекта пока утверждать нельзя. |

**Аудиторские локаторы.** Б: `B10_output/B10_funnel.csv` (стадии B01/B02), `B09_output/B09_exposure_103.csv` (классы), `B10_output/B10_strata_103.csv` (ключи). В: `V11/V11_join_counts.csv`, `V11/V11_linkage_ledger.csv`, `V12/V12_scientific_decision.pdf`. Репозиторий: `results/calendar_qa_v1/clean_3crop_district_season_year_rows.csv`, `results/climate_panel/district_chirps_v3_monthly_1981_2024_with_anomalies.csv`, `results/season_outcome_crosswalk_v1/EXPLORATORY_not_causal_HarvestStat_x_JRC_x_CHIRPS_yield_weather.csv`, `results/malawi_rainfed_weather_yield_v1/malawi_812_MAIN_RAINFED_exploratory_weather_yield_input.csv`. Все пути репозитория относительно `research/basin-data-audit`.

**Правило пересчёта:** скрипт `scripts/build_variable_availability_20261210.py` читает два ZIP и указанные файлы репозитория, проверяет уникальность районных строк и включение сезонного соединения в строгую выборку, но не запускает регрессию. Суммы 28 972 и 28 908 относятся к разным фильтрам Б10; 14 520 — лишь географическая доступность месячного ряда, 7 698 — готовый предварительный календарный join, 7 650 — его полные погодные окна. Эти числа не складываются.
""".replace("28,972", "28 972").replace("14,520", "14 520").replace("7,698", "7 698").replace("7,650", "7 650").replace("1,280", "1 280")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text, encoding="utf-8")
    print(f"wrote {args.output}; {len(ag)} agricultural, {len(rain)} provisional joined, {len(complete)} complete windows")


if __name__ == "__main__":
    main()
