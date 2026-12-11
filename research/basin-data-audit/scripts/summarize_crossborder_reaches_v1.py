#!/usr/bin/env python3
"""Make an auditable five-reach shortlist and a directed topology sketch."""
import csv,hashlib,json
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]/'results/crossborder_reach_screen_v1'
PICKS=[
 ('NGER_NER','BJ2015A20704','Karimama: 29 years; several core crops without adjacent 3x flags; lower polygon covers 44% of district','FULL_UPSTREAM_CATCHMENT_AND_DISTRICT_LOCATION_NEEDED'),
 ('NGER_NER','NG1996A124','Kwara: 25 years and 13 products; broad administrative region and several source breaks','FULL_UPSTREAM_CATCHMENT_AND_FIELD_LOCATION_NEEDED'),
 ('VOLT_BEN','TG2009A20403','Kpendjal: 18 years and high lower polygon share; Millet jump needs source audit','UPPER_CATCHMENT_AND_MILLET_SOURCE_QA_NEEDED'),
 ('ZAMB_ZWE','ZM2011A20912','Sinazongwe: 17-year three-crop block; multiple abrupt yield changes and water-source unknown','FIELD_INTAKE_GEOMETRY_AND_SOURCE_QA_NEEDED'),
 ('NILE_ETH','SD2013A115','Gezira: 34-year three-crop block; monthly CHIRPS extraction and irrigation geography pending','CHIRPS_EXTRACTION_AND_FIELD_INTAKE_GEOMETRY_NEEDED'),
]
def load(p):
 with p.open(newline='',encoding='utf-8') as f:return list(csv.DictReader(f))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 pair_path=BASE/'all_considered_directed_pairs.csv';d=load(pair_path);by={(r['upper_bcu'],r['lower_fnid']):r for r in d}
 assert len(by)==len(d)==3047
 selected=[]
 for upper,lower,why,next_q in PICKS:
  r=by[(upper,lower)];assert r['geography_outcome_gate']=='DIRECTIONAL_GEOGRAPHY_AND_OUTCOME'
  selected.append(dict(basin=r['basin'],upper_bcu=upper,example_upper_fnid=r['example_upper_fnid'],lower_fnid=lower,
   lower_admin1=r['lower_admin1'],lower_admin2=r['lower_admin2'],lower_bcu=r['lower_bcu'],
   directed_upper_districts=r['upper_majority_directed_fnids'],lower_largest_hybas_area_fraction=r['lower_largest_hybas_share'],
   example_hybas_route=r['example_route_hybas'],lower_products_ge8_years_run5=r['lower_qualifying_products_ge8_run5'],
   years_at_least_three_products=r['lower_years_3plus_products'],longest_consecutive_years_at_least_three_products=r['lower_longest_3plus_products'],
   example_years_first=r['lower_year_list_3plus_products'].split(';')[0],example_years_last=r['lower_year_list_3plus_products'].split(';')[-1],
   lower_monthly_CHIRPS=r['lower_CHIRPS_valid_months'],directed_upper_districts_monthly_CHIRPS=r['upper_directed_fnids_with_528_CHIRPS_months'],
   verified_physical_calendar_strata=r['lower_physical_calendar_verified_strata'],source_jump_flag=r['outcome_break_flag'],
   observed_discharge_link=r['observed_discharge_link'],intake_field_link=r['intake_to_field_link'],
   weather_index_status=r['weather_gate'],why_shortlisted=why,next_geometry_or_QA=next_q))
 out=BASE/'five_reach_shortlist.csv'
 with out.open('w',newline='',encoding='utf-8') as f:
  w=csv.DictWriter(f,fieldnames=list(selected[0]),lineterminator='\n');w.writeheader();w.writerows(selected)
 ue=by[('VOLT_BFA','GH2018A110')]
 weather=[r for r in d if r['weather_gate']=='ELIGIBLE_WEATHER_INDEX_CONSTRUCTION']
 unique=sorted({r['lower_fnid'] for r in weather});assert len(unique)==30 and 'GH2018A110' in unique
 ranking=sorted({r['lower_fnid']:r for r in weather}.values(),key=lambda r:(-int(r['lower_longest_3plus_products']),-int(r['lower_qualifying_products_ge8_run5']),r['lower_fnid']))
 rank=next(i+1 for i,r in enumerate(ranking) if r['lower_fnid']=='GH2018A110')
 qa=dict(pair_csv_sha256=sha(pair_path),shortlist_csv_sha256=sha(out),shortlisted_routes=len(selected),weather_ready_distinct_lower=len(unique),
  upper_east_diagnostic_rank_by_unadjusted_three_product_run=rank,upper_east_diagnostic_run_years=int(ue['lower_longest_3plus_products']),
  upper_east_prior_homogeneous_pilot_years=12,ranking_note='Unadjusted rank is not a quality ranking; MOFA source conflict and category changes bar using 16 as homogeneous pilot years.')
 (BASE/'shortlist_qa.json').write_text(json.dumps(qa,indent=2)+'\n')
 lines=['# Направления по HydroBASINS level 6','','Каждая стрелка: хотя бы один верховой район с ≥60% площади в исходном суббассейне; цепь `NEXT_DOWN` ведёт к наибольшему пересечению нижнего района. Маршрут не доказывает водозабор полем.','','```mermaid','flowchart TB']
 for i,r in enumerate(selected):
  lines.append(f'  U{i}["{r["upper_bcu"]}"] -->|"{r["basin"]}, {r["longest_consecutive_years_at_least_three_products"]} лет"| L{i}["{r["lower_admin2"] or r["lower_admin1"]} ({r["lower_fnid"]})"]')
 lines.append('  U5["VOLT_BFA"] -->|"пилот, 12 однородных лет"| L5["Upper East (GH2018A110)"]')
 lines.extend(['```','','Полные `HYBAS_ID` цепочки и исходные `FNID` находятся в `five_reach_shortlist.csv`; в некоторых местах нижний полигон покрывает меньше половины административного района.'])
 (BASE/'directed_reach_scheme.md').write_text('\n'.join(lines)+'\n')
 print(json.dumps(qa))
if __name__=='__main__':main()
