// C11: the plans (EXPLAIN QUERY PLAN) of the statements /api/crawl runs for a claim (every gentle group, both lanes) and for
// a page report, on the built Worker over a temporary Miniflare D1 (never the production database). A statement is recorded
// with its bound arguments in front of the real D1, then planned through the same D1. SQLite plans from the schema and the
// statements: with no ANALYZE statistics the plan does not depend on the table sizes, so this shows scans the statement cannot
// avoid, not what production D1 chose if it holds statistics (unverified).
// Usage: node docs/evidence/c11-20261208/explain-claims.mjs [--out explain-claims.json]    (after `node scripts/run-framework.mjs build`)
import {createRequire} from 'node:module';
import {readFileSync,realpathSync,readdirSync,mkdtempSync,rmSync,writeFileSync,cpSync} from 'node:fs';
import {resolve,join} from 'node:path';
import {tmpdir} from 'node:os';
import {randomUUID} from 'node:crypto';
const require=createRequire(realpathSync('node_modules/wrangler/package.json'));
const {Miniflare}=require('miniflare');
const argv=process.argv.slice(2),out=argv.includes('--out')?argv[argv.indexOf('--out')+1]:null,KEY='explain-claims-only';
const temp=mkdtempSync(join(tmpdir(),'yukemuri-explain-')),server=join(temp,'server');
cpSync(resolve('dist','server'),server,{recursive:true});
writeFileSync(join(server,'__sqllog.js'),`import app from './index.js';
import {env} from 'cloudflare:workers';
let log=[],wrapped=false;
const statement=(inner,sql,args)=>({__inner:inner,__sql:sql,__args:args,
 bind:(...a)=>statement(inner.bind(...a),sql,a),
 all:async()=>{log.push({sql,args});return inner.all()},
 run:async()=>{log.push({sql,args});return inner.run()},
 first:async column=>{log.push({sql,args});const r=await inner.all();const row=r.results[0]??null;return column===undefined?row:row?(row[column]??null):null},
 raw:async()=>{throw new Error('raw() is not recorded')}});
function wrap(){
 if(wrapped)return;wrapped=true;
 const db=env.DB,prepare=db.prepare.bind(db),batch=db.batch.bind(db);
 db.prepare=sql=>statement(prepare(sql),sql,[]);
 db.batch=async list=>{for(const s of list)log.push({sql:s.__sql??'',args:s.__args??[]});return batch(list.map(s=>s.__inner??s))};
}
export default {async fetch(request,env2,ctx){
 wrap();
 if(new URL(request.url).pathname==='/__sqllog'){const body=JSON.stringify(log);log=[];return new Response(body)}
 return app.fetch(request,env2,ctx);
}};
`);
const modules=[{type:'ESModule',path:join(server,'__sqllog.js')},...readdirSync(server,{recursive:true}).filter(p=>p.endsWith('.js')&&p!=='__sqllog.js').map(p=>({type:'ESModule',path:join(server,p)}))];
const runtime=new Miniflare({modules,modulesRoot:server,compatibilityDate:'2026-05-15',compatibilityFlags:['nodejs_compat'],d1Databases:{DB:'explain-claims'},d1Persist:join(temp,'db'),bindings:{CRAWL_ACCESS_KEY:KEY}});
const GROUPS=[['jalan','detail'],['jalan','baths'],['trip','detail'],['jalan','refresh'],['trip','refresh'],['jalan','list'],['trip','list'],['trip','names'],['jalan','localnames']];
try{
 const db=await runtime.getD1Database('DB');
 for(const f of readdirSync('drizzle').filter(f=>f.endsWith('.sql')).sort())for(const s of readFileSync(join('drizzle',f),'utf8').split('--> statement-breakpoint').map(s=>s.trim()).filter(Boolean))await db.prepare(s).run();
 const send=(path,method,body)=>runtime.dispatchFetch('http://localhost'+path,{method,headers:{'Content-Type':'application/json','X-Yukemuri-Crawl-Key':KEY},...(body?{body:JSON.stringify(body)}:{})});
 const recorded=async()=>JSON.parse(await (await runtime.dispatchFetch('http://localhost/__sqllog')).text());
 for(let i=0;;i++){const r=await (await send('/api/crawl-prepare','POST')).json();if(r.done)break;if(i>99)throw new Error('crawl-prepare did not finish')}
 await recorded();
 const plans=[],seen=new Set();
 const plan=async(label,{sql,args})=>{
  const key=sql;if(seen.has(label+key))return;seen.add(label+key);
  const rows=(await db.prepare('EXPLAIN QUERY PLAN '+sql).bind(...args).all()).results.map(r=>r.detail);
  plans.push({label,sql:sql.replace(/\s+/g,' ').slice(0,100),scans:rows.filter(d=>/^SCAN /.test(d)),searches:rows.filter(d=>/^SEARCH /.test(d)).length,rows});
 };
 // A claim of each group in each lane, and the page report of the job a claim took.
 let leased;
 for(const lane of ['priority','national'])for(const [provider,phase] of GROUPS){
  const response=await send('/api/crawl','POST',{provider,phase,lane,token:randomUUID()});
  const body=await response.json(),statements=await recorded();
  if(response.status!==200)throw new Error(provider+'/'+phase+' '+response.status+' '+JSON.stringify(body));
  for(const s of statements)if(/^\s*(UPDATE crawl_jobs SET lease_token|SELECT \* FROM crawl_jobs)/.test(s.sql))await plan(provider+'/'+phase+'/'+lane,s);
  leased??=body.jobs?.[0];
  // The provider holds a claim until its lease ends: end it so the next group's statement runs the same way.
  await db.prepare('UPDATE crawl_jobs SET lease_until=0, lease_token=NULL').run();
 }
 if(leased){
  const token=randomUUID();
  await db.prepare('UPDATE crawl_jobs SET lease_token=?,lease_until=? WHERE url=?').bind(token,Date.now()/1000+300,leased.url).run();
  await recorded();
  await send('/api/crawl','PUT',{url:leased.url,status:'failed',error:'explain',observations:[],links:[],claimToken:token});
  for(const s of await recorded())if(/crawl_jobs|hotels|catalog_meta/.test(s.sql))await plan('report',s);
 }
 for(const p of plans)console.log(p.label.padEnd(22),String(p.searches).padStart(2)+' SEARCH',p.scans.length+' SCAN'+(p.scans.length?': '+p.scans.join(' | '):''));
 if(out)writeFileSync(out,JSON.stringify({measuredAt:new Date().toISOString(),note:'EXPLAIN QUERY PLAN of the recorded statements on a Miniflare D1 with the checked-in catalogue; no ANALYZE statistics; not production D1',plans},null,1));
}finally{await runtime.dispose();rmSync(temp,{recursive:true,force:true})}
