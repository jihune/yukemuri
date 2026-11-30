// D04 9.2 follow-up: which Jalan and curated records show facilityYears in the snapshot (status.json scopes).
// Reads the Jalan records that a Trip.com record was merged into (manifest mergedInto) and the curated
// records (core ids with neither trip- nor jalan- prefix) through /api/hotel-comparison, 4 ids a request,
// one request every 3 s. Public GETs only, through Chromium. Usage: node linked-years.mjs [out.json]
import {createRequire} from 'node:module';
import {writeFileSync} from 'node:fs';
const {chromium}=createRequire(import.meta.url)('playwright');
const origin='https://yukemuri.jihune.workers.dev',out=process.argv[2];
const browser=await chromium.launch();
try{
 const page=await browser.newPage();
 await page.goto(origin+'/snapshot/manifest.json');
 const get=path=>page.evaluate(async path=>{const r=await fetch(path,{cache:'no-store'});return{status:r.status,body:await r.json()}},path);
 const manifest=(await get('/snapshot/manifest.json')).body,core=(await get(manifest.files.core)).body;
 const inCore=new Set(core.ids);
 const merged=[...new Set(Object.values(manifest.mergedInto))].sort(),mergedInCore=merged.filter(id=>inCore.has(id));
 const curated=core.ids.filter(id=>!id.startsWith('trip-')&&!id.startsWith('jalan-')).sort();
 const groups={mergedJalan:mergedInCore,curated},rows=[];let first=true;
 for(const [group,ids] of Object.entries(groups))for(let i=0;i<ids.length;i+=4){
  if(!first)await page.waitForTimeout(3000);first=false;
  const part=ids.slice(i,i+4),r=await get('/api/hotel-comparison?ids='+part.join(','));
  if(r.status!==200)throw new Error(`comparison ${r.status}`);
  for(const h of r.body.hotels)rows.push({group,id:h.id,years:!!h.facilityYears,yearsSourceId:h.facilityYears?.sourceId??null});
  for(const id of r.body.missingIds)rows.push({group,id,missing:true});
 }
 const count=g=>({ids:groups[g].length,rows:rows.filter(r=>r.group===g).length,missing:rows.filter(r=>r.group===g&&r.missing).length,withYears:rows.filter(r=>r.group===g&&r.years).length,
  yearsFromTrip:rows.filter(r=>r.group===g&&r.yearsSourceId?.startsWith('trip-')).length});
 const result={measuredAt:new Date().toISOString(),snapshot:manifest.id,mergedTargetsTotal:merged.length,mergedTargetsNotInCore:merged.length-mergedInCore.length,mergedJalan:count('mergedJalan'),curated:count('curated'),rows};
 console.log(JSON.stringify({...result,rows:undefined},null,1));
 if(out)writeFileSync(out,JSON.stringify(result,null,1)+'\n',{encoding:'utf8'});
}finally{await browser.close()}
