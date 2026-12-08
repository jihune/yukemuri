// C11: the pages of /api/catalog-export. A page stops at EXPORT_PAGE_ROWS rows or EXPORT_PAGE_BYTES bytes (lib/catalog-export.ts)
// so one request stays well inside the 10 ms of CPU a Workers Free request has, and the reader that walks the pages (the
// runner's catalog-checkpoint.py: it sends limit=250, ignores how many rows come back, follows `next` until it is null and only
// checks that the cursor advances) still gets every row exactly once. Built Worker over a temporary Miniflare D1.
import {createRequire} from 'node:module';
import {readFileSync,realpathSync,readdirSync,mkdtempSync,rmSync} from 'node:fs';
import {resolve,join} from 'node:path';
import {tmpdir} from 'node:os';
import assert from 'node:assert/strict';
const require=createRequire(realpathSync('node_modules/wrangler/package.json'));
const {Miniflare}=require('miniflare'),temp=mkdtempSync(join(tmpdir(),'yukemuri-export-pages-'));
const modules=[{type:'ESModule',path:resolve('dist/server/index.js')},...readdirSync('dist/server',{recursive:true}).filter(p=>p.endsWith('.js')&&p!=='index.js').map(p=>({type:'ESModule',path:resolve('dist/server',p)}))];
const KEY='export-pages-test-only',ROWS=80,PAGE_BYTES=300000,RESPONSE_BYTES=900000;
const runtime=new Miniflare({modules,modulesRoot:resolve('dist/server'),compatibilityDate:'2026-05-15',compatibilityFlags:['nodejs_compat'],d1Databases:{DB:'export-pages-test'},d1Persist:join(temp,'db'),bindings:{CRAWL_ACCESS_KEY:KEY}});
try{
 const db=await runtime.getD1Database('DB');
 for(const f of readdirSync('drizzle').filter(f=>f.endsWith('.sql')).sort())for(const s of readFileSync(join('drizzle',f),'utf8').replace(/--> statement-breakpoint/g,'').split(';').map(s=>s.trim()).filter(Boolean))await db.prepare(s).run();
 // Rows of three sizes in catalog_meta (key, value): 30 of 60,000 bytes (a page holds four), one of 390,000 bytes (over
 // the page size, under the response limit: a page of its own), 200 of one byte. And 500 queue rows.
 const fat='あ'.repeat(20000),huge='あ'.repeat(130000);
 assert.equal(new TextEncoder().encode(fat).length,60000);assert.equal(new TextEncoder().encode(huge).length,390000);
 for(let i=0;i<30;i++)await db.prepare('INSERT INTO catalog_meta(key,value) VALUES (?,?)').bind('c11-fat-'+String(i).padStart(3,'0'),fat).run();
 await db.prepare('INSERT INTO catalog_meta(key,value) VALUES (?,?)').bind('c11-huge',huge).run();
 for(let i=0;i<200;i++)await db.prepare('INSERT INTO catalog_meta(key,value) VALUES (?,?)').bind('c11-small-'+String(i).padStart(3,'0'),'x').run();
 for(let i=0;i<500;i++)await db.prepare("INSERT INTO crawl_jobs(url,provider,kind,status,attempts,next_at) VALUES (?,?,?,?,?,?)").bind('https://www.jalan.net/yad'+(800000+i)+'/','jalan','detail','pending',0,0).run();
 const get=path=>runtime.dispatchFetch('http://localhost'+path,{headers:{'X-Yukemuri-Crawl-Key':KEY}});
 // What catalog-checkpoint.py does for one table: limit=250 whatever comes back, `after` is the JSON of the last `next`.
 const walk=async(table,limit=250)=>{
  const rows=[],pages=[];let cursor;
  for(;;){
   const response=await get('/api/catalog-export?table='+table+'&limit='+limit+(cursor?'&after='+encodeURIComponent(JSON.stringify(cursor)):''));
   assert.equal(response.status,200,table);
   const text=await response.text(),page=JSON.parse(text);
   pages.push({rows:page.rows.length,bytes:new TextEncoder().encode(text).length});rows.push(...page.rows);
   if(page.next===null)break;
   assert.notDeepEqual(page.next,cursor,table+': the cursor advances');
   assert.ok(page.rows.length>0,table+': a page with a next page holds a row');
   cursor=page.next;
   assert.ok(pages.length<2000,table+': the walk ends');
  }
  return {rows,pages};
 };
 const expected=async(table,key)=>(await db.prepare(`SELECT ${key} FROM ${table} ORDER BY ${key}`).all()).results.map(r=>r[key]);
 for(const [table,key] of [['catalog_meta','key'],['crawl_jobs','url']]){
  const {rows,pages}=await walk(table),want=await expected(table,key);
  assert.deepEqual(rows.map(r=>r[key]),want,table+': every row once, in key order');
  assert.ok(pages.every(p=>p.rows<=ROWS),table+': no page holds more than '+ROWS+' rows: '+JSON.stringify(pages.map(p=>p.rows)));
  assert.ok(pages.every(p=>p.bytes<=RESPONSE_BYTES),table+': no page passes the response limit');
  assert.ok(pages.filter(p=>p.rows>1).every(p=>p.bytes<=PAGE_BYTES),table+': a page of several rows stays within '+PAGE_BYTES+' bytes: '+JSON.stringify(pages.filter(p=>p.rows>1).map(p=>p.bytes)));
  console.log(table+': '+rows.length+' rows in '+pages.length+' pages, at most '+Math.max(...pages.map(p=>p.rows))+' rows and '+Math.max(...pages.map(p=>p.bytes))+' bytes a page');
  if(table==='crawl_jobs')assert.ok(pages.length>=Math.ceil(want.length/ROWS),'the queue table takes at least '+Math.ceil(want.length/ROWS)+' pages');
 }
 // The 390,000-byte row is not dropped or refused: it is a page of its own, and the fat rows are four to a page.
 const meta=await walk('catalog_meta');
 const alone=meta.pages.filter(p=>p.bytes>PAGE_BYTES);
 assert.equal(alone.length,1,'one page passes the page size: the huge row alone');assert.equal(alone[0].rows,1);assert.ok(alone[0].bytes<=RESPONSE_BYTES);
 assert.ok(meta.pages.some(p=>p.rows===4),'fat rows go four to a page');
 // The client's own limit does not raise the cap, and a smaller one still works.
 const big=await (await get('/api/catalog-export?table=crawl_jobs&limit=1000')).json();assert.equal(big.rows.length,ROWS);assert.notEqual(big.next,null);
 assert.deepEqual((await walk('crawl_jobs',7)).rows.map(r=>r.url),await expected('crawl_jobs','url'),'a smaller limit is kept and every row still comes once');
 console.log('Catalog export pages passed: at most '+ROWS+' rows or '+PAGE_BYTES+' bytes a page (a larger row alone, up to '+RESPONSE_BYTES+'), every row once through the cursor walk of the runner with limit 250, limit 1000 capped, a smaller limit kept.');
}finally{await runtime.dispose();rmSync(temp,{recursive:true,force:true})}
