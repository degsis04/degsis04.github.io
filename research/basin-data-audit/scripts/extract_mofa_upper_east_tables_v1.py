#!/usr/bin/env python3
"""Transcribe the three 2000–2010 tables from the Ghana MOFA Upper East HTML.

Run with a saved HTML response and lxml. The fixture records literal cell text;
the large webpage is not redistributed. The source can change in future.
"""
import argparse,csv,hashlib
from pathlib import Path
from lxml import html

URL='https://mofa.gov.gh/site/directorates/26-regional-directorates/71-upper-east-region'
HTML_SHA='b736139c7180da9d9ae935f152c3f525055306a42926f32b3facf42467ff9729'
PRODUCTS=['Maize','Rice','Millet','Sorghum','Groundnuts (In Shell)','Cowpea','Sweet Potatoes','Soybean']

def cells(tr):return [' '.join(x.text_content().split()) for x in tr.xpath('./th|./td')]
def main():
 p=argparse.ArgumentParser();p.add_argument('--html',required=True,type=Path);p.add_argument('--out',required=True,type=Path);a=p.parse_args()
 raw=a.html.read_bytes();assert hashlib.sha256(raw).hexdigest()==HTML_SHA,'Source HTML changed; inspect tables before adapting fixture'
 tables=html.fromstring(raw).xpath('//table');assert len(tables)>=5
 data=[]
 for table_id,skip in [(2,2),(3,2),(4,3)]:
  rr=[cells(t) for t in tables[table_id].xpath('.//tr')][skip:]
  assert len(rr)==8 and all(len(r)==12 for r in rr)
  data.append(rr)
 out=[]
 for i,crop in enumerate(PRODUCTS):
  for j,year in enumerate(range(2000,2011)):
   out.append(dict(hs_product_mapping=crop,year=year,mofa_area_crop_label=data[0][i][0],mofa_production_crop_label=data[2][i][0],
                   mofa_yield_crop_label=data[1][i][0],mofa_area_raw=data[0][i][j+1],mofa_production_raw=data[2][i][j+1],
                   mofa_yield_raw=data[1][i][j+1],mofa_area_unit_original='Hectares(Ha)',mofa_production_unit_original='Mt',
                   mofa_yield_unit_original='T/Ha',mofa_url=URL,html_sha256=HTML_SHA))
 assert len(out)==88 and len({(r['hs_product_mapping'],r['year']) for r in out})==88
 with a.out.open('w',newline='',encoding='utf-8') as f:
  w=csv.DictWriter(f,fieldnames=list(out[0]),lineterminator='\n');w.writeheader();w.writerows(out)
 print(len(out),a.out)
if __name__=='__main__':main()
