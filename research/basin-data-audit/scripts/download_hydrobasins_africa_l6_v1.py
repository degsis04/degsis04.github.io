#!/usr/bin/env python3
"""Recreate the pinned Africa-wide HydroBASINS v1c L6 GeoJSON mirror.

Source is an ArcGIS FeatureServer mirror of HydroSHEDS. Compare fields and
topology with the original HydroBASINS technical documentation before analysis.
"""
import argparse,hashlib,json,time,urllib.parse,urllib.request
URL='https://services.arcgis.com/hRUr1F8lE8Jq2uJo/arcgis/rest/services/HydroBASINS_Level6/FeatureServer/0/query'
EXPECTED='82d79a64a13e174da3e6beb8cc208d090cc4ab6b64c5c98d525ef14256526d9c'
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--out',required=True);a=ap.parse_args()
 ff=[]
 for off in range(0,3600,150):
  p=dict(f='geojson',where='1=1',outFields='HYBAS_ID,NEXT_DOWN,MAIN_BAS,ENDO,UP_AREA,PFAF_ID,DIST_MAIN',returnGeometry='true',
         outSR=4326,orderByFields='FID',resultOffset=off,resultRecordCount=150)
  for attempt in range(3):
   try:
    with urllib.request.urlopen(URL+'?'+urllib.parse.urlencode(p),timeout=120) as r:d=json.load(r)
    break
   except Exception:
    if attempt==2:raise
    time.sleep(2)
  ff.extend(d['features'])
 assert len(ff)==3597 and len({str(x['properties']['HYBAS_ID']) for x in ff})==3597
 data=json.dumps({'type':'FeatureCollection','features':ff})
 with open(a.out,'w') as f:f.write(data)
 h=hashlib.sha256(data.encode()).hexdigest()
 assert h==EXPECTED,(h,EXPECTED)
 print(len(ff),h)
if __name__=='__main__':main()
