// Post-deploy checks against the public Worker. Prints statuses and counts only;
// the maintenance key comes from YUKEMURI_CRAWL_ACCESS_KEY and is never printed.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const origin=process.argv[2],key=process.env.YUKEMURI_CRAWL_ACCESS_KEY;
assert.match(origin??'',/^https:\/\/yukemuri\.[a-z0-9-]+\.workers\.dev$/,'Expected the public workers.dev origin');
assert(key,'YUKEMURI_CRAWL_ACCESS_KEY is required');
// The snapshot this run built: its id from the workflow and the manifest the
// build wrote (format from lib/search-snapshot.ts SNAPSHOT_FORMAT).
const expectedId=process.env.SNAPSHOT_ID;
assert.match(expectedId??'',/^[0-9a-f]{16}$/,'SNAPSHOT_ID of this run is required');
const built=JSON.parse(readFileSync(process.env.SNAPSHOT_MANIFEST||'dist/client/snapshot/manifest.json','utf8'));
assert.equal(built.id,expectedId,'the built manifest is not the snapshot of this run');
// The static page this run built (its snapshot's first page, rendered by this
// version): served as it is once this version has spread. A deploy that
// published the site's snapshot again keeps the snapshot id, so the id alone
// cannot tell the new version from the old one (C07 plan 3).
const builtPage=readFileSync(process.env.SNAPSHOT_PAGE||'dist/client/index.html','utf8');
// The Worker refuses a client that is not a browser unless it carries the
// maintenance key (lib/edge-guard.ts), so the public checks name a browser-style agent.
const AGENT='Mozilla/5.0 (compatible; YukemuriSmoke/1.0; +https://github.com/jihune/yukemuri)',ROBOTS='noindex, nofollow, noarchive';
const get=async(path,headers={})=>{
 const response=await fetch(origin+path,{headers:{Accept:'application/json','User-Agent':AGENT,...headers},redirect:'manual',signal:AbortSignal.timeout(60_000)});
 return {status:response.status,robots:response.headers.get('X-Robots-Tag'),body:/json/.test(response.headers.get('Content-Type')??'')?await response.json():await response.text()};
};
// A new version can take a while to reach every location: retry each static
// check (TRIES reads, GAP_MS apart) before failing. On 2026-12-01 six reads over 25 s all
// returned the previous manifest (run 46548077022, job 142314035465). A snapshot that
// really differs still fails, after the last read.
const TRIES=36,GAP_MS=5000;
const retry=async(label,read,ok)=>{for(let attempt=1;;attempt++){const value=await read();if(ok(value)||attempt>=TRIES)return value;console.log(`${label}: not yet (try ${attempt}), retrying`);await new Promise(r=>setTimeout(r,GAP_MS))}};
// The search snapshot is a static asset: the manifest of this deploy and its files.
const manifest=await retry('/snapshot/manifest.json',()=>get('/snapshot/manifest.json'),m=>m.status===200&&m.body?.id===expectedId);
assert.equal(manifest.status,200,'/snapshot/manifest.json status '+manifest.status);
assert.equal(manifest.body?.id,expectedId,'served snapshot is not the one this run built');
assert.equal(manifest.body.format,built.format,'served snapshot format differs from the build');
assert(manifest.body.hotels>0&&manifest.body.hotels===built.hotels,'/snapshot/manifest.json has no catalogue or not this one');
// A file this edge does not have yet comes back as the single-page fallback
// (200, HTML), so wait until each file is JSON (deploy 9a6d63f smoke, 2026-10-13).
const files={};
for(const [name,path] of Object.entries(manifest.body.files)){
 const file=await retry(path,()=>get(path),f=>f.status===200&&f.body!==null&&typeof f.body==='object');
 assert.equal(file.status,200,path+' status '+file.status);
 assert(file.body!==null&&typeof file.body==='object',path+' is not JSON (the static asset is not served yet)');
 files[name]=file.body;
}
// The static page carries the first page of this snapshot as cards; the first
// hotel of the snapshot has a detail.
const page=await retry('/',()=>get('/',{Accept:'text/html'}),p=>p.status===200&&p.body===builtPage);
assert.equal(page.status,200,'/ status '+page.status);
assert.equal(page.body,builtPage,'/ is not the static page this run built');
const cards=(String(page.body).match(/class="card-title"/g)??[]).length;
assert(String(page.body).includes(`data-first-page="${manifest.body.id}"`)&&cards>0,'/ has no first page of the served snapshot');
const ids=files.core?.ids;
assert(Array.isArray(ids)&&ids.length>0,'core.json has no hotel ids');
const detail=await get('/api/hotels/'+encodeURIComponent(ids[0]));
assert.equal(detail.status,200,'/api/hotels/<id> status '+detail.status);
// Not for search engines: static assets (public/_headers) and Worker responses (edge-guard).
for(const [label,response] of [['/',page],['/snapshot/manifest.json',manifest],['/api/hotels/<id>',detail]])assert.equal(response.robots,ROBOTS,label+' X-Robots-Tag');
// A tool without the key (here Node's own default agent) is refused before the app.
const tool=await get('/api/hotels/'+encodeURIComponent(ids[0]),{'User-Agent':'node'});
assert.equal(tool.status,403,'/api/hotels/<id> from a tool without the key must be refused');assert.equal(tool.robots,ROBOTS);
// The maintenance key, on a route that reads no D1: the collector release
// (built for this origin). /api/crawl?report=1 used to be checked here, but it
// prepares an unprepared catalogue (writes) and scans the queue and hotels on
// every deploy (docs/cloudflare-deploy.md).
const denied=await get('/api/collector-release');
assert.equal(denied.status,403,'/api/collector-release must reject a missing key');
// The maintenance key passes with the collector's own agent, as the collector and backup send it.
const release=await get('/api/collector-release',{'X-Yukemuri-Crawl-Key':key,'User-Agent':'YukemuriCatalogUpdater/1.0 (+'+origin+')'});
assert.equal(release.status,200,'/api/collector-release with key status '+release.status);
assert.equal(release.body?.siteOrigin,origin,'the collector release is not built for this origin');
const robots=await get('/robots.txt');
// Every crawler: only the home page, so that search engines can read its noindex.
assert.equal(robots.status,200);assert.match(String(robots.body),/^User-agent: \*\nAllow: \/\$\nDisallow: \/$/m);
console.log(`Smoke passed: first page with ${cards} cards, a detail 200, snapshot ${manifest.body.id} with ${manifest.body.hotels} hotels and ${Object.keys(manifest.body.files).length} files, noindex on static and Worker responses, a tool without the key 403, collector release without key 403 and with key 200 for this origin, robots.txt opens only the home page.`);
