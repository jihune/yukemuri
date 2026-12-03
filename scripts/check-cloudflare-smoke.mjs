// cloudflare-smoke.mjs against a local stand-in for the public Worker: the
// keyed check uses the collector release (no D1), the static checks retry
// while a new version spreads (TRIES reads, C10: 6 reads over 25 s were too few on
// 2026-12-01), and a wrong or stale deploy fails after the last read. No network.
import {createServer} from 'node:http';
import {spawn} from 'node:child_process';
import {mkdtempSync,writeFileSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import assert from 'node:assert/strict';

// TRIES: the reads of one static check in scripts/cloudflare-smoke.mjs before it fails.
const TRIES=36;
const ORIGIN='https://yukemuri.smoke-check.workers.dev',KEY='smoke-check-key-0123456789',ID='0123456789abcdef',OLD='fedcba9876543210';
const PAGE=`<main data-first-page="${ID}"><h3 class="card-title">A</h3></main>`,OLD_PAGE=PAGE.replace('<main ','<main data-version="old" ');
let state,requests=[];
const ROBOTS_TXT='User-agent: GPTBot\nDisallow: /\n\nUser-agent: *\nAllow: /$\nDisallow: /\n';
// staticRobots / workerRobots: the X-Robots-Tag of static assets and of Worker
// responses; refuseTools: whether the Worker refuses a client that is not a browser.
const reset=over=>{state={staleManifest:0,staleCore:0,stalePage:0,staleRelease:false,detail:200,robots:ROBOTS_TXT,staticRobots:true,workerRobots:true,refuseTools:true,...over};requests=[];agents=[]};
let agents=[];
const server=createServer((req,res)=>{
 const url=new URL(req.url,'http://x'),key=req.headers['x-yukemuri-crawl-key'],worker=url.pathname.startsWith('/api/');requests.push(url.pathname+url.search);agents.push(req.headers['user-agent']);
 const robots=(worker?state.workerRobots:state.staticRobots)?{'x-robots-tag':'noindex, nofollow, noarchive'}:{};
 const json=(status,body)=>{res.writeHead(status,{'content-type':'application/json',...robots});res.end(JSON.stringify(body))};
 if(worker&&state.refuseTools&&key!==KEY&&!/^Mozilla\//.test(req.headers['user-agent']??''))return json(403,{error:'tool'});
 if(url.pathname==='/snapshot/manifest.json'){const stale=state.staleManifest>0&&state.staleManifest--;return json(200,{format:1,hotels:2,id:stale?OLD:ID,files:{core:'/snapshot/core.json',cards:'/snapshot/cards.json'}})}
 // A file the edge does not have yet: the single-page fallback (200, HTML).
 if(url.pathname==='/snapshot/core.json'){if(state.staleCore>0&&state.staleCore--){res.writeHead(200,{'content-type':'text/html'});return res.end('<html></html>')}return json(200,{ids:['hotel-1','hotel-2']})}
 if(url.pathname==='/snapshot/cards.json')return json(200,[]);
 // The static page: an old version's (the same snapshot published again) until it spreads.
 if(url.pathname==='/'){res.writeHead(200,{'content-type':'text/html',...robots});return res.end(state.stalePage>0&&state.stalePage--?OLD_PAGE:PAGE)}
 if(url.pathname==='/api/hotels/hotel-1')return json(state.detail,{id:'hotel-1'});
 if(url.pathname==='/api/collector-release')return key===KEY?json(200,{siteOrigin:state.staleRelease?'https://yukemuri.jihun7891.chatgpt.site':ORIGIN}):json(403,{error:'Maintenance access required'});
 if(url.pathname==='/robots.txt'){res.writeHead(200,{'content-type':'text/plain'});return res.end(state.robots)}
 json(404,{});
});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const folder=mkdtempSync(join(tmpdir(),'smoke-check-')),preload=join(folder,'preload.mjs'),built=join(folder,'manifest.json'),page=join(folder,'index.html');
writeFileSync(built,JSON.stringify({format:1,id:ID,hotels:2}));writeFileSync(page,PAGE);
// Route the Worker origin to the stand-in and keep the 5-second retry short (10 ms).
writeFileSync(preload,`const real=globalThis.fetch;globalThis.fetch=(u,i)=>real(String(u).replace(${JSON.stringify(ORIGIN)},'http://127.0.0.1:${server.address().port}'),i);
const t=globalThis.setTimeout;globalThis.setTimeout=(f,ms,...a)=>t(f,Math.min(ms,10),...a);`);
const smoke=env=>new Promise(done=>{const child=spawn(process.execPath,['--import',preload,resolve('scripts/cloudflare-smoke.mjs'),ORIGIN],{env:{PATH:process.env.PATH,YUKEMURI_CRAWL_ACCESS_KEY:KEY,SNAPSHOT_ID:ID,SNAPSHOT_MANIFEST:built,SNAPSHOT_PAGE:page,...env}});let out='';child.stdout.on('data',d=>out+=d);child.stderr.on('data',d=>out+=d);child.on('close',code=>done({code,out}))});
try{
 reset();let r=await smoke();
 assert.equal(r.code,0,r.out);assert.match(r.out,/collector release without key 403 and with key 200 for this origin/);
 assert(!requests.some(p=>p.startsWith('/api/crawl')),'no /api/crawl?report=1 (D1 scan, prepares an unprepared catalogue)');
 assert(!r.out.includes(KEY),'key never printed');
 reset({staleManifest:3});r=await smoke();
 assert.equal(r.code,0,r.out);assert.equal(requests.filter(p=>p==='/snapshot/manifest.json').length,4,'retried until the new snapshot was served');
 // The previous snapshot until the last read allowed, then the new one: passes; one read longer: fails.
 reset({staleManifest:TRIES-1});r=await smoke();
 assert.equal(r.code,0,r.out);assert.equal(requests.filter(p=>p==='/snapshot/manifest.json').length,TRIES,'the new snapshot on the last read passes');
 // The previous snapshot for good: a snapshot that is not this run's fails after exactly TRIES reads, not before.
 reset({staleManifest:TRIES});r=await smoke();assert.notEqual(r.code,0,'an old snapshot on every read fails');
 assert.match(r.out,/served snapshot is not the one this run built/);assert.equal(requests.filter(p=>p==='/snapshot/manifest.json').length,TRIES,'failed after TRIES reads');
 reset({stalePage:3});r=await smoke();
 assert.equal(r.code,0,r.out);assert.equal(requests.filter(p=>p==='/').length,4,'retried until the static page of this run was served');
 reset({stalePage:TRIES});r=await smoke();assert.notEqual(r.code,0,'another version\'s static page on every read fails (same snapshot id)');
 assert.equal(requests.filter(p=>p==='/').length,TRIES,'failed after TRIES reads');
 reset({staleCore:3});r=await smoke();
 assert.equal(r.code,0,r.out);assert.equal(requests.filter(p=>p==='/snapshot/core.json').length,4,'retried while the file was the HTML fallback');
 reset({staleCore:TRIES});r=await smoke();assert.notEqual(r.code,0,'a file served as HTML on every read fails');
 assert.equal(requests.filter(p=>p==='/snapshot/core.json').length,TRIES,'failed after TRIES reads');
 reset({staleRelease:true});r=await smoke();assert.notEqual(r.code,0,'a release built for another origin fails');
 reset({detail:500});r=await smoke();assert.notEqual(r.code,0,'a failing detail fails');
 assert(agents.every(a=>/^Mozilla\/5\.0 \(compatible; YukemuriSmoke\//.test(a)||/^YukemuriCatalogUpdater\//.test(a)||a==='node'),'public checks name a browser-style agent');
 reset({robots:'User-agent: *\n'});r=await smoke();assert.notEqual(r.code,0,'robots.txt without Disallow fails');
 reset({robots:'User-agent: *\nDisallow: /api/\n'});r=await smoke();assert.notEqual(r.code,0,'robots.txt that blocks only /api/ fails');
 reset({staticRobots:false});r=await smoke();assert.notEqual(r.code,0,'static assets without X-Robots-Tag fail');
 reset({workerRobots:false});r=await smoke();assert.notEqual(r.code,0,'Worker responses without X-Robots-Tag fail');
 reset({refuseTools:false});r=await smoke();assert.notEqual(r.code,0,'a Worker that serves a tool without the key fails');
 reset();r=await smoke({YUKEMURI_CRAWL_ACCESS_KEY:''});assert.notEqual(r.code,0,'no key fails');
 reset();r=await smoke({SNAPSHOT_ID:''});assert.notEqual(r.code,0,'an empty SNAPSHOT_ID fails (no snapshot id from the run)');assert.equal(requests.length,0,'before any request');
 reset();r=await smoke({SNAPSHOT_ID:OLD});assert.notEqual(r.code,0,'an id that is not the built manifest fails');
 writeFileSync(built,JSON.stringify({format:2,id:ID,hotels:2}));reset();r=await smoke();assert.notEqual(r.code,0,'a served format other than the build fails');
 writeFileSync(built,JSON.stringify({format:1,id:ID,hotels:2}));
}finally{server.close();rmSync(folder,{recursive:true,force:true})}
console.log('Smoke script passed: collector release as the keyed check (no /api/crawl), noindex on static and Worker responses, a tool without the key refused, static retry until the new snapshot, until the static page is the one this run built and until each snapshot file is JSON, failures for an empty or foreign SNAPSHOT_ID, another format, an old snapshot, a release for another origin, a failing detail, robots.txt and a missing key.');
