#!/usr/bin/env python3
"""Screen original HarvestStat strata on directed HydroBASINS level-6 reaches.

Run with /usr/bin/python3 (GDAL/OGR). This is an availability screen, not
an exposure join or a field-water measurement.
"""
import argparse
import collections as C
import csv
import hashlib
import json
from pathlib import Path
from osgeo import ogr, osr

ogr.UseExceptions()
HASHES = {
    'harvest':'f659e121e315b9d8656699e4b16421ed3b313e4c8d09d15199452000836dbef9',
    'boundary':'259e152dcae5b8629b2b76f789abb114219e07347a1dc1efaf8185281f7d028e',
    'crosswalk':'355686d9a14444636abb8d37df8cc23e6941da1423f1b33393d960122956b902',
    'catalog':'e9941d5cbd0daf6a9c9d8a223aab92a3811b9141d3b2cafd022052fd94163840',
    'monthly':'16a9cdfadea360e552e24bf3f566d8835770c622dd339b1cf603269026e80170',
    'calendar':'c913a629bf11d998d46097082a55ee784fd9b05d60a4e4545df7e2f302ec36be',
    'hydro':'82d79a64a13e174da3e6beb8cc208d090cc4ab6b64c5c98d525ef14256526d9c',
}
def read(p):
    with p.open(encoding='utf-8-sig',newline='') as f: yield from csv.DictReader(f)
def hashfile(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1048576),b''): h.update(b)
    return h.hexdigest()
def write(p,rr):
    assert rr
    with p.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rr[0]),lineterminator='\n');w.writeheader();w.writerows(rr)
def runlength(ys):
    best=cur=0;last=None
    for y in sorted(ys):
        cur=cur+1 if last==y-1 else 1;best=max(best,cur);last=y
    return best
def main():
    ap=argparse.ArgumentParser()
    for k in (*HASHES,'out'): ap.add_argument('--'+k,required=True,type=Path)
    a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    actual={k:hashfile(getattr(a,k)) for k in HASHES}
    assert all(actual[k]==v for k,v in HASHES.items()),actual
    catalog=list(read(a.catalog))
    bcu={x['dominant_bcu']:(x['BCODE'],x['country_code']) for x in catalog}
    assert len(bcu)==63 and len({v[0] for v in bcu.values()})==22 and len(catalog)==1674
    products=C.defaultdict(set)
    for x in catalog:products[x['dominant_bcu']].add(x['product'])
    best={}
    for x in read(a.crosswalk):
        f=x['fnid']
        if f not in best or float(x['admin_area_fraction'])>float(best[f]['admin_area_fraction']):best[f]=x
    assignment={f:x for f,x in best.items() if x['BCCODE'] in bcu and float(x['admin_area_fraction'])>=.8}
    ds=ogr.Open(str(a.boundary))
    geo={f['fnid']:(f['country_code'],f['admin_1'],f['admin_2'],f.GetGeometryRef().Clone()) for f in ds.GetLayer() if f['fnid'] in assignment}
    assert len(geo)==len(assignment)
    hs=ogr.Open(str(a.hydro))
    net={str(f['HYBAS_ID']):(str(f['NEXT_DOWN']),int(f['ENDO']),f.GetGeometryRef().Clone()) for f in hs.GetLayer()}
    assert len(net)==3597
    boxes={k:g.GetEnvelope() for k,(_,_,g) in net.items()}
    s=osr.SpatialReference();s.ImportFromEPSG(4326);t=osr.SpatialReference();t.ImportFromEPSG(6933)
    tx=osr.CoordinateTransformation(s,t)
    def area(g):
        q=g.Clone();q.Transform(tx);return q.GetArea()
    def boxoverlap(p,q):return p[0]<=q[1] and q[0]<=p[1] and p[2]<=q[3] and q[2]<=p[3]
    location={};repairs=0
    for f,(_,_,_,g) in geo.items():
        cent=g.Centroid();x,y=cent.GetX(),cent.GetY()
        cid=[k for k,(_,_,p) in net.items() if boxes[k][0]<=x<=boxes[k][1] and boxes[k][2]<=y<=boxes[k][3] and p.Contains(cent)]
        env=g.GetEnvelope();ar=area(g);parts=[]
        for k,(_,_,p) in net.items():
            if boxoverlap(env,boxes[k]) and p.Intersects(g):
                try:q=p.Intersection(g)
                except RuntimeError:q=p.MakeValid().Intersection(g.MakeValid());repairs+=1
                frac=area(q)/ar
                if frac>.000001:parts.append((frac,k))
        parts.sort(reverse=True)
        location[f]=(cid[0] if len(cid)==1 else None,parts[0][1] if parts else None,parts[0][0] if parts else 0)
    def chain(src,dest):
        if not src or not dest:return None
        seen=set();path=[];cur=src
        while cur in net and cur not in seen:
            path.append(cur)
            if cur==dest:return path
            seen.add(cur)
            if net[cur][1]==2:break # virtual endorheic continuation is not surface flow
            cur=net[cur][0]
        return None
    months=C.Counter()
    for x in read(a.monthly):
        if x['fnid'] in geo and x['grid_status']=='VALID' and x['rainfall_mm_month']:months[x['fnid']]+=1
    phen={}
    for x in read(a.calendar):
        if x['fnid'] in geo:phen[(x['fnid'],x['crop'],x['season_name'],x['crop_production_system'])]=x
    strata=C.defaultdict(lambda:{'raw':0,'qc0':0,'area':0,'production':0,'yield':0,'ratio_bad':0,'joint':set(),'values':{}})
    seen=set()
    for x in read(a.harvest):
        f=x['fnid']
        if f not in geo or x['product'] not in products[assignment[f]['BCCODE']]:continue
        key=(f,x['product'],x['season_name'],x['crop_production_system'],x['harvest_year'])
        assert key not in seen,('duplicate source key',key)
        seen.add(key);y=int(x['harvest_year'])
        if not 1981<=y<=2024:continue
        p=strata[key[:4]];p['raw']+=1;p['qc0']+=x['qc_flag']=='0'
        v={k:float(x[k]) if x[k] else 0 for k in ('area','production','yield')}
        for k in v:p[k]+=v[k]>0
        bad=all(z>0 for z in v.values()) and abs(v['production']/v['area']-v['yield'])/v['yield']>.2
        p['ratio_bad']+=bad
        if x['qc_flag']=='0' and all(z>0 for z in v.values()) and not bad:
            p['joint'].add(y);p['values'][y]=v['yield']
    stratum_rows=[];by_lower=C.defaultdict(list)
    for (f,crop,season,system),p in sorted(strata.items()):
        ys=sorted(p['joint']);v=p['values'];jumps=[]
        for y in ys[1:]:
            if y-1 in v and min(v[y],v[y-1])>0:
                factor=max(v[y],v[y-1])/min(v[y],v[y-1])
                if factor>=3:jumps.append(f'{y-1}>{y}:{factor:.2f}')
        fl=phen.get((f,crop,season,system))
        row=dict(fnid=f,bcu=assignment[f]['BCCODE'],product=crop,season_name=season,crop_production_system=system,
                 raw_year_rows=p['raw'],qc0_rows=p['qc0'],positive_area_rows=p['area'],positive_production_rows=p['production'],positive_yield_rows=p['yield'],
                 yield_ratio_mismatch_gt20pct_rows=p['ratio_bad'],joint_valid_years=len(ys),first_valid_year=ys[0] if ys else '',last_valid_year=ys[-1] if ys else '',
                 longest_continuous=runlength(ys),valid_year_list=';'.join(map(str,ys)),adjacent_yield_jumps_ge3x=';'.join(jumps),
                 physical_calendar_verified=fl['actual_phenology_verified'] if fl else 'NOT_ASSESSED')
        stratum_rows.append(row);by_lower[f].append((row,set(ys)))
    write(a.out/'lower_territory_product_strata.csv',stratum_rows)
    lower={};per_year={}
    for f,rr in by_lower.items():
        chosen={}
        for row,ys in rr:
            crop=row['product'];crit=(row['longest_continuous'],len(ys),row['season_name'],row['crop_production_system'])
            if crop not in chosen or crit>chosen[crop][0]:chosen[crop]=(crit,row,ys)
        qualifying=[(c,v[1],v[2]) for c,v in chosen.items() if len(v[2])>=8 and v[1]['longest_continuous']>=5]
        count=C.Counter(y for c,row,ys in qualifying for y in ys)
        per_year[f]={y:sorted(c+'|'+row['season_name']+'|'+row['crop_production_system'] for c,row,ys in qualifying if y in ys) for y in count}
        multi={y for y,n in count.items() if n>=3};all_ys=set().union(*(ys for c,row,ys in qualifying)) if qualifying else set()
        lower[f]=dict(n_products_source=len(chosen),products_ge8_run5=len(qualifying),qualifying_names=';'.join(sorted(c for c,_,_ in qualifying)),
                      distinct_years_qualifying=len(all_ys),years_3plus_products=len(multi),longest_3plus_products=runlength(multi),span_3plus=';'.join(map(str,sorted(multi))),
                      max_products_same_year=max(count.values(),default=0),min_products_in_3plus_year=min((count[y] for y in multi),default=0),
                      valid_rows_all_strata=sum(len(ys) for row,ys in rr),n_strata_with_jumps=sum(bool(row['adjacent_yield_jumps_ge3x']) for row,ys in rr),
                      verified_calendar_strata=sum(row['physical_calendar_verified']=='True' for row,ys in rr))
    bcu_fnids=C.defaultdict(list)
    for f,x in assignment.items():bcu_fnids[x['BCCODE']].append(f)
    bcu_rows=[dict(bcu=ub,basin=basin,country=country,source_catalog_products=len(products[ub]),districts_dominant_ge80=len(bcu_fnids[ub]),
                   other_country_bcu_in_same_basin=sum(b==basin and c!=country for b,c in bcu.values()),
                   status=('NO_GE80_DISTRICT' if not bcu_fnids[ub] else
                           'NO_OTHER_COUNTRY_BCU_IN_CATALOG' if not any(b==basin and c!=country for b,c in bcu.values()) else 'CONSIDERED'))
              for ub,(basin,country) in sorted(bcu.items())]
    write(a.out/'bcu_screen_coverage.csv',bcu_rows)
    out=[]
    for f in sorted(geo):
        db=assignment[f]['BCCODE'];basin,country=bcu[db];dc,dm,df=location[f]
        for ub,(ubasin,ucountry) in sorted(bcu.items()):
            if ubasin!=basin or ucountry==country:continue
            candidates=bcu_fnids[ub];centroid=[];major=[];same=[]
            for u in candidates:
                sc,sm,sf=location[u]
                if sc and dc and sc==dc:same.append(u)
                if sc and dc and sc!=dc and chain(sc,dc):centroid.append(u)
                if sm and dm and sm!=dm and sf>=.6 and chain(sm,dm):major.append(u)
            here=lower.get(f,{});dst_months=months[f];src_months=sum(months[u]==528 for u in major)
            if major and here.get('years_3plus_products',0)>0:gate='DIRECTIONAL_GEOGRAPHY_AND_OUTCOME'
            elif centroid and here.get('years_3plus_products',0)>0:gate='CENTROID_ONLY_SPATIAL_QA_NEEDED'
            elif major or centroid:gate='DIRECTIONAL_BUT_NO_THREE_CROP_PANEL'
            elif same:gate='SAME_SUBBASIN_ORDER_UNRESOLVED'
            else:gate='NO_VERIFIED_DIRECTED_LINK'
            weather='LOCAL_AND_UPSTREAM_MONTHLY_READY' if dst_months==528 and src_months else ('PARTIAL_MONTHLY_READY' if dst_months or src_months else 'CHIRPS_GRID_EXISTS_EXTRACTION_NEEDED')
            wg='ELIGIBLE_WEATHER_INDEX_CONSTRUCTION' if gate=='DIRECTIONAL_GEOGRAPHY_AND_OUTCOME' and weather=='LOCAL_AND_UPSTREAM_MONTHLY_READY' and here.get('longest_3plus_products',0)>=8 else 'DATA_OR_GEOMETRY_GATE_PENDING'
            issue='UPPER_EAST_MAIZE_MOFA_CONFLICT' if f=='GH2018A110' else ('YIELD_JUMP_SOURCE_REVIEW' if here.get('n_strata_with_jumps',0) else 'NO_ADJACENT_3X_FLAG_NOT_VALIDATED')
            rep=major[0] if major else (centroid[0] if centroid else '')
            route=chain(location[rep][1],dm) if major and rep else (chain(location[rep][0],dc) if rep else None)
            out.append(dict(basin=basin,upper_bcu=ub,upper_country=ucountry,lower_bcu=db,lower_country=country,lower_fnid=f,
                            lower_admin1=geo[f][1],lower_admin2=geo[f][2],lower_bcu_area_share=round(float(assignment[f]['admin_area_fraction']),4),
                            lower_largest_hybas=dm or '',lower_largest_hybas_share=round(df,4),upper_fnids_considered=len(candidates),
                            upper_majority_directed_fnids=len(major),upper_centroid_directed_fnids=len(centroid),same_hybas_fnids=len(same),
                            upper_majority_directed_fnid_list=';'.join(major),upper_centroid_directed_fnid_list=';'.join(centroid),
                            example_upper_fnid=rep,example_route_hybas=';'.join(route or []),lower_source_products=here.get('n_products_source',0),
                            lower_qualifying_products_ge8_run5=here.get('products_ge8_run5',0),lower_qualifying_product_names=here.get('qualifying_names',''),
                            lower_distinct_years_qualifying=here.get('distinct_years_qualifying',0),lower_years_3plus_products=here.get('years_3plus_products',0),
                            lower_longest_3plus_products=here.get('longest_3plus_products',0),lower_max_products_same_year=here.get('max_products_same_year',0),
                            lower_min_products_in_3plus_year=here.get('min_products_in_3plus_year',0),lower_year_list_3plus_products=here.get('span_3plus',''),
                            lower_valid_rows_all_strata=here.get('valid_rows_all_strata',0),lower_strata_with_3x_jumps=here.get('n_strata_with_jumps',0),
                            lower_physical_calendar_verified_strata=here.get('verified_calendar_strata',0),lower_CHIRPS_valid_months=dst_months,
                            upper_directed_fnids_with_528_CHIRPS_months=src_months,weather_status=weather,observed_discharge_link='NOT_VERIFIED_OR_NOT_OBTAINED',
                            intake_to_field_link='NOT_VERIFIED_OR_NOT_OBTAINED',institution_action_water_outcome_link='NOT_VERIFIED_OR_NOT_OBTAINED',
                            outcome_break_flag=issue,geography_outcome_gate=gate,weather_gate=wg,river_institution_gate='NOT_ESTIMABLE',
                            inclusion_exclusion_reason=(gate+'; '+wg+'; '+issue)))
    write(a.out/'all_considered_directed_pairs.csv',out)
    eligible={r['lower_fnid'] for r in out if r['upper_majority_directed_fnids'] or r['upper_centroid_directed_fnids']}
    year_rows=[dict(fnid=f,bcu=assignment[f]['BCCODE'],harvest_year=y,number_of_qualifying_products=len(cs),products_original_strata_selected=';'.join(cs)) for f in sorted(eligible) for y,cs in sorted(per_year.get(f,{}).items())]
    write(a.out/'directed_lower_product_year_counts.csv',year_rows)
    basins={r['basin'] for r in out}
    qa=dict(sha256=actual,catalog_strata=len(catalog),catalog_bcu=len(bcu),catalog_basins=len({v[0] for v in bcu.values()}),hydro_polygons=len(net),
            dominant_fnid_ge80=len(geo),source_keys_checked=len(seen),intersection_geometry_repairs=repairs,lower_strata=len(stratum_rows),pair_rows=len(out),
            basins_with_cross_country_catalog_territories=sorted(basins),basins_without_cross_country_catalog_territories=sorted({v[0] for v in bcu.values()}-basins),
            gate_counts=dict(C.Counter(r['geography_outcome_gate'] for r in out)),weather_gate_counts=dict(C.Counter(r['weather_gate'] for r in out)),
            distinct_lower_fnids=len({r['lower_fnid'] for r in out}),directed_lower_product_year_rows=len(year_rows),
            bcu_coverage_rows=len(bcu_rows),bcu_status_counts=dict(C.Counter(r['status'] for r in bcu_rows)),
            unique_pair_keys=len({(r['upper_bcu'],r['lower_fnid']) for r in out}),note='BCU and pair rows are not independent rainfall shocks. Negative or unjoined status is not proof of no river/water data.')
    assert qa['pair_rows']==qa['unique_pair_keys']
    (a.out/'screen_qa.json').write_text(json.dumps(qa,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:qa[k] for k in ('dominant_fnid_ge80','lower_strata','pair_rows','gate_counts','weather_gate_counts')},ensure_ascii=False))
if __name__=='__main__':main()
