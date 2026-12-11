#!/usr/bin/env python3
"""Audit all Ghana Upper East crop-year values against MOFA's published table.

No source values are replaced; the earlier weather join is read without
recalculation. A raw FDW release is used only to trace HarvestStat provenance.
"""
import argparse,collections,csv,hashlib,json
from pathlib import Path
HARVEST='f659e121e315b9d8656699e4b16421ed3b313e4c8d09d15199452000836dbef9'
RAW_FDW='053543b96a614d651772c3a4c6f23926da97723b78728218d76a6006a9556dde'
MOFA_EXTRACT='5bb43f9e28f8752ac4982d36dd4b7693437e9d0edca86d74fb788e6ccd4fe316'
PANEL='0a0756dfab7816fe41b2da432b04408458a066ec42a919a6e71c87695f7990fa'
FDW_URL='https://github.com/HarvestStat/HarvestStat-Africa/blob/5b62fb5/data/crop_raw_data/adm_crop_data_raw_GH.csv'
NAMES={'Maize':'Maize (Corn)','Rice':'Rice (Paddy)','Millet':'Millet','Sorghum':'Sorghum',
       'Groundnuts (In Shell)':'Groundnuts (In Shell)','Cowpea':'Cowpea (unspecified)',
       'Sweet Potatoes':'Sweet Potatoes','Soybean':'Soybean (unspecified)','Yams':'Yams'}
FIELDS=('area','production','yield')
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1048576),b''):h.update(b)
 return h.hexdigest()
def rows(p):
 with p.open(encoding='utf-8-sig',newline='') as f:yield from csv.DictReader(f)
def write(p,rr):
 assert rr
 with p.open('w',encoding='utf-8',newline='') as f:
  w=csv.DictWriter(f,fieldnames=list(rr[0]),lineterminator='\n');w.writeheader();w.writerows(rr)
def num(v):
 s=str(v).replace(',','').strip()
 try:return float(s) if s and s not in ('–','—','──','nan') else None
 except ValueError:return None
def positive(v):return v is not None and v>0
def internal(a,p,y):
 if not all(map(positive,(a,p,y))):return None,None
 ratio=p/a
 # MOFA reports yield to 0.01 t/ha, and some area/production are rounded.
 return ratio, abs(ratio-y)<=0.01
def pct(h,m):return 100*(h/m-1) if positive(h) and positive(m) else None
def main():
 ap=argparse.ArgumentParser()
 for k in ('harvest','fdw','mofa','panel','out'):ap.add_argument('--'+k,type=Path,required=True)
 a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
 assert {k:sha(getattr(a,k)) for k in ('harvest','fdw','mofa','panel')}==dict(harvest=HARVEST,fdw=RAW_FDW,mofa=MOFA_EXTRACT,panel=PANEL)
 hs=[r for r in rows(a.harvest) if r['fnid']=='GH2018A110' and 2000<=int(r['harvest_year'])<=2010]
 hk={(r['product'],int(r['harvest_year'])):r for r in hs}
 assert len(hs)==len(hk)==82
 mo=list(rows(a.mofa));mk={(r['hs_product_mapping'],int(r['year'])):r for r in mo}
 assert len(mo)==len(mk)==88
 fdw=collections.defaultdict(list);fdw_indicators=collections.defaultdict(list)
 for r in rows(a.fdw):
  if r['geographic_unit_name']!='Upper East':continue
  year=int(r['period_date'][:4]) if r['period_date'] else 0
  if 2000<=year<=2010:
   fdw_indicators[(r['product'],year,r['fnid'],r['source_organization'],r['season_name'],r['indicator'])].append(r)
   if r['indicator']=='Quantity Produced' and r['status']=='Collected':fdw[(r['product'],year)].append(r)
 all_products=sorted(set(NAMES)|{r['product'] for r in hs});assert len(all_products)==9
 result=[];lookup={}
 for product in all_products:
  for year in range(2000,2011):
   h=hk.get((product,year));m=mk.get((product,year));hv=[num(h[k]) if h else None for k in FIELDS]
   mv=[num(m['mofa_'+k+'_raw']) if m else None for k in FIELDS]
   hi,hi_ok=internal(*hv);mi,mi_ok=internal(*mv)
   diffs=[pct(v,w) for v,w in zip(hv,mv)]
   complete=all(map(positive,hv+mv))
   # Area 0.1%; production/yield 1%. Strictly a practical concordance rule,
   # never proof that either source is correct or has identical definitions.
   agree=complete and hi_ok and mi_ok and abs(diffs[0])<=.1 and all(abs(x)<=1 for x in diffs[1:])
   lenient_5pct=complete and hi_ok and mi_ok and abs(diffs[0])<=1 and all(abs(x)<=5 for x in diffs[1:])
   status='совпадает' if agree else 'различается_причина_не_установлена' if complete else 'невозможно_сопоставить'
   fdw_matches=[]
   if h and positive(hv[1]):
    fdw_matches=[r for r in fdw[(NAMES[product],year)] if num(r['value'])==hv[1]]
   provenance=fdw_matches[0] if len(fdw_matches)==1 else None
   def raw_indicator(name):
    if not provenance:return None
    key=(provenance['product'],year,provenance['fnid'],provenance['source_organization'],provenance['season_name'],name)
    possible=fdw_indicators[key]
    return possible[0] if len(possible)==1 else None
   planted=raw_indicator('Area Planted');harvested=raw_indicator('Area Harvested')
   row=dict(product_harveststat=product,product_fdw_original=NAMES[product],year=year,fnid_harveststat='GH2018A110',
    product_definition_status=('G_NUTS_OR_RICE_FORM_UNSPECIFIED_IN_MOFA' if product in ('Groundnuts (In Shell)','Rice') else 'NAME_MATCH_FORM_NOT_INDEPENDENTLY_VERIFIED'),
    territory_definition_status='UPPER_EAST_ADMIN1_NAME_MATCH_HISTORICAL_BOUNDARY_UNVERIFIED',
    hs_season_original=h['season_name'] if h else '',hs_system_original=h['crop_production_system'] if h else '',
    hs_qc_flag=h['qc_flag'] if h else '',hs_area_ha=hv[0],hs_production_metric_tonnes=hv[1],hs_yield_t_ha=hv[2],
    mofa_area_crop_original=m['mofa_area_crop_label'] if m else '',mofa_production_crop_original=m['mofa_production_crop_label'] if m else '',
    mofa_yield_crop_original=m['mofa_yield_crop_label'] if m else '',
    mofa_area_raw=m['mofa_area_raw'] if m else '',mofa_production_raw=m['mofa_production_raw'] if m else '',mofa_yield_raw=m['mofa_yield_raw'] if m else '',
    mofa_area_ha=mv[0],mofa_production_reported_Mt=mv[1],mofa_yield_T_ha=mv[2],
    mofa_area_unit_original='Hectares(Ha)' if m else '',mofa_production_unit_original='Mt' if m else '',mofa_yield_unit_original='T/Ha' if m else '',
    pct_diff_area_hs_minus_mofa=round(diffs[0],5) if diffs[0] is not None else '',
    pct_diff_production_hs_minus_mofa=round(diffs[1],5) if diffs[1] is not None else '',
    pct_diff_yield_hs_minus_mofa=round(diffs[2],5) if diffs[2] is not None else '',
    hs_production_div_area=round(hi,6) if hi is not None else '',hs_internal_0p01_t_ha=hi_ok if hi_ok is not None else 'NOT_CHECKABLE',
    mofa_production_div_area=round(mi,6) if mi is not None else '',mofa_internal_0p01_t_ha=mi_ok if mi_ok is not None else 'NOT_CHECKABLE',
    lenient_5pct_concordance=lenient_5pct,status=status,status_reason=('all three positive, arithmetic both pass and |area|≤0.1%, |production/yield|≤1%' if agree else
       'both triples present; disagreement or internal arithmetic issue; no documented explanation' if complete else 'at least one source lacks a positive complete triple'),
    fdw_exact_production_matches=len(fdw_matches),fdw_raw_fnid=provenance['fnid'] if provenance else '',
    fdw_source_organization=provenance['source_organization'] if provenance else '',
    fdw_source_document=provenance['source_document'] if provenance else '',fdw_raw_unit=provenance['unit'] if provenance else '',
    fdw_area_planted_ha=num(planted['value']) if planted else '',fdw_area_harvested_ha=num(harvested['value']) if harvested else '',
    fdw_area_harvested_status=harvested['status'] if harvested else '',
    hs_url='https://github.com/HarvestStat/HarvestStat-Africa/blob/5b62fb5/public/hvstat_africa_data_v1.2.csv',
    fdw_url=FDW_URL,mofa_url=m['mofa_url'] if m else '')
   result.append(row);lookup[(product,year)]=row
 assert len(result)==99 and len({(r['product_harveststat'],r['year']) for r in result})==99
 write(a.out/'all_product_mofa_comparison_2000_2010.csv',result)
 panel=[r for r in rows(a.panel) if r['period']=='main_1997_2008']
 assert len(panel)==96 and len({(r['product'],int(r['harvest_year'])) for r in panel})==96
 p_out=[]
 for r in panel:
  y=int(r['harvest_year']);numeric=r['outcome_status']=='VALID_NUMERIC_PROVISIONAL_WINDOW'
  c=lookup.get((r['product'],y))
  if not numeric:decision='NOT_NUMERICALLY_VALID_IN_PR20'
  elif y<2000:decision='NO_PRIMARY_TABLE_1997_1999_UNTESTED'
  elif c['status']=='совпадает':decision='CHECKED_CONCORDANT_BOTH_INTERNAL_OK'
  elif c['status']=='различается_причина_не_установлена':decision='PRIMARY_DISAGREEMENT_OR_ARITHMETIC_UNRESOLVED'
  else:decision='PRIMARY_COMPARISON_INCOMPLETE'
  p_out.append(dict(fnid=r['fnid'],harvest_year=y,product=r['product'],original_season=r['original_season'],original_system=r['original_system'],
   pr20_outcome_status=r['outcome_status'],pr20_qc_flag=r['qc_flag'],pr20_numeric_valid=numeric,
   mofa_status=c['status'] if c else 'вне_таблицы_1997_1999',mofa_internal_ok=c['mofa_internal_0p01_t_ha'] if c else 'NOT_ASSESSED',
   primary_audit_decision=decision,has_detected_primary_conflict=decision=='PRIMARY_DISAGREEMENT_OR_ARITHMETIC_UNRESOLVED',
   demonstrated_primary_concordance=decision=='CHECKED_CONCORDANT_BOTH_INTERNAL_OK'))
 write(a.out/'pr20_panel_primary_audit_1997_2008.csv',p_out)
 per=[]
 for product in sorted({r['product'] for r in panel}):
  q=[r for r in p_out if r['product']==product]
  count=collections.Counter(r['primary_audit_decision'] for r in q)
  per.append(dict(product=product,pr20_numeric_valid=sum(r['pr20_numeric_valid'] for r in q),
   checked_concordant=count['CHECKED_CONCORDANT_BOTH_INTERNAL_OK'],conflict_or_internal_issue=count['PRIMARY_DISAGREEMENT_OR_ARITHMETIC_UNRESOLVED'],
   incomplete_primary=count['PRIMARY_COMPARISON_INCOMPLETE'],years_1997_1999_unchecked=count['NO_PRIMARY_TABLE_1997_1999_UNTESTED'],
   pr20_non_numeric=count['NOT_NUMERICALLY_VALID_IN_PR20']))
 write(a.out/'pr20_crop_summary_1997_2008.csv',per)
 counts=collections.Counter(r['primary_audit_decision'] for r in p_out)
 qa=dict(input_sha256={k:sha(getattr(a,k)) for k in ('harvest','fdw','mofa','panel')},hs_rows_2000_2010=len(hs),mofa_extracted_rows=len(mo),union_rows=len(result),
  comparison_status_counts={s:sum(r['status']==s for r in result) for s in ('совпадает','различается_причина_известна','различается_причина_не_установлена','невозможно_сопоставить')},
  lenient_5pct_concordance_count=sum(r['lenient_5pct_concordance'] for r in result),
  complete_comparable_triples=sum(all(positive(r[k]) for k in ('hs_area_ha','hs_production_metric_tonnes','hs_yield_t_ha','mofa_area_ha','mofa_production_reported_Mt','mofa_yield_T_ha')) for r in result),
  mofa_internal_fail_complete=sum(r['mofa_internal_0p01_t_ha'] is False for r in result),
  fdw_exact_match_rows=sum(r['fdw_exact_production_matches']==1 for r in result),
  pr20_panel_rows=len(panel),pr20_numeric_valid=sum(r['pr20_numeric_valid'] for r in p_out),pr20_decisions=dict(counts),
  note='Concordance is a screening threshold, not truth. MOFA production heading is Mt; its numerical scale is treated as tonnes conditionally. Neither source is automatically definitive.')
 assert qa['pr20_numeric_valid']==70 and sum(counts.values())==96
 (a.out/'audit_qa.json').write_text(json.dumps(qa,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps({k:qa[k] for k in ('comparison_status_counts','complete_comparable_triples','mofa_internal_fail_complete','fdw_exact_match_rows','pr20_decisions')},ensure_ascii=False))
if __name__=='__main__':main()
