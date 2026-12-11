#!/usr/bin/env python3
"""Compare a transcribed Ghana MOFA Upper East table against pinned HarvestStat v1.2.

MOFA fixture is transcribed from the 2000–2010 area, production and yield
tables at the primary URL included in every row. It is not a replacement series.
"""
import argparse,csv,hashlib,json
from pathlib import Path
HARVEST_SHA='f659e121e315b9d8656699e4b16421ed3b313e4c8d09d15199452000836dbef9'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def rows(p):
    with p.open(encoding='utf-8-sig',newline='') as f: yield from csv.DictReader(f)
def main():
    a=argparse.ArgumentParser();a.add_argument('--harvest',type=Path,required=True);a.add_argument('--mofa',type=Path,required=True);a.add_argument('--out',type=Path,required=True)
    x=a.parse_args();assert sha(x.harvest)==HARVEST_SHA
    primary=list(rows(x.mofa));assert len(primary)==11 and [int(r['year']) for r in primary]==list(range(2000,2011))
    source=[r for r in rows(x.harvest) if r['fnid']=='GH2018A110' and r['product']=='Maize' and 2000<=int(r['harvest_year'])<=2010]
    assert len(source)==11 and len({int(r['harvest_year']) for r in source})==11
    source={int(r['harvest_year']):r for r in source};out=[]
    for r in primary:
        y=int(r['year']);h=source[y];a=float(h['area']);p=float(h['production']);v=float(h['yield'])
        ma=float(r['mofa_area_ha']);mp=float(r['mofa_production_t']);mv=float(r['mofa_yield_t_ha'])
        out.append(dict(year=y,fnid=h['fnid'],hs_season=h['season_name'],hs_system=h['crop_production_system'],hs_qc_flag=h['qc_flag'],
                        hs_area_ha=a,hs_production_t=p,hs_yield_t_ha=v,mofa_area_ha=ma,mofa_production_t=mp,mofa_yield_t_ha=mv,
                        hs_internal_ratio_ok=abs(p/a-v)/v<.001,area_relative_difference=(a-ma)/ma,
                        production_relative_difference=(p-mp)/mp,yield_relative_difference=(v-mv)/mv,
                        yield_disagreement_over_20pct=abs(v-mv)/mv>.2))
    x.out.mkdir(parents=True,exist_ok=True)
    with (x.out/'upper_east_maize_mofa_comparison.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(out[0]),lineterminator='\n');w.writeheader();w.writerows(out)
    qa=dict(harvest_sha256=HARVEST_SHA,mofa_fixture_sha256=sha(x.mofa),years=len(out),years_disagreement_over_20pct=sum(r['yield_disagreement_over_20pct'] for r in out),
            same_area_2000_2001=all(out[i]['hs_area_ha']==out[i]['mofa_area_ha'] for i in (0,1)),source_conflict='CAUSE_UNRESOLVED; do not treat source ratio as independent validation')
    (x.out/'upper_east_maize_source_qa.json').write_text(json.dumps(qa,indent=2)+'\n')
    print(qa)
if __name__=='__main__':main()
