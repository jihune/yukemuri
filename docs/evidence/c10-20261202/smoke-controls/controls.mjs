// Usage: node controls.mjs <repo-root-with-scripts/cloudflare-smoke.mjs>. Prints exit code and manifest reads per scenario.
import {createServer} from 'node:http';
import {spawn} from 'node:child_process';
import {mkdtempSync,writeFileSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
const root=resolve(process.argv[2]);
const ORIGIN='https://yukemuri.smoke-check.workers.dev',KEY='smoke-check-key-0123456789',ID='0123456789abcdef',OLD='fedcba9876543210';
const PAGE=`<main data-first-page="${ID}"><h3 class="card-title">A</h3></main>`;
let stale=0,manifestReads=0;
const server=createServer((req,res)=>{
 const url=new URL(req.url,'http://x'),key=req.headers['x-yukemuri-crawl-key'],worker=url.pathname.startsWith('/api/');
 const h={'x-robots-tag':'noindex, nofollow, noarchive'};
 const json=(s,b)=>{res.writeHead(s,{'content-type':'application/json',...h});res.end(JSON.stringify(b))};
 if(worker&&key!==KEY&&!/^Mozilla\//.test(req.headers['user-agent']??''))return json(403,{error:'tool'});
 if(url.pathname==='/snapshot/manifest.json'){manifestReads++;const old=stale>0&&stale--;return json(200,{format:1,hotels:2,id:old?OLD:ID,files:{core:'/snapshot/core.json'}})}
 if(url.pathname==='/snapshot/core.json')return json(200,{ids:['hotel-1']});
 if(url.pathname==='/'){res.writeHead(200,{'content-type':'text/html',...h});return res.end(PAGE)}
 if(url.pathname==='/api/hotels/hotel-1')return json(200,{id:'hotel-1'});
 if(url.pathname==='/api/collector-release')return key===KEY?json(200,{siteOrigin:ORIGIN}):json(403,{});
 if(url.pathname==='/robots.txt'){res.writeHead(200,{'content-type':'text/plain'});return res.end('User-agent: *\nAllow: /$\nDisallow: /\n')}
 json(404,{});
});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const folder=mkdtempSync(join(tmpdir(),'smoke-ctl-')),preload=join(folder,'preload.mjs'),built=join(folder,'manifest.json'),page=join(folder,'index.html');
writeFileSync(built,JSON.stringify({format:1,id:ID,hotels:2}));writeFileSync(page,PAGE);
writeFileSync(preload,`const real=globalThis.fetch;globalThis.fetch=(u,i)=>real(String(u).replace(${JSON.stringify(ORIGIN)},'http://127.0.0.1:${server.address().port}'),i);
const t=globalThis.setTimeout;globalThis.setTimeout=(f,ms,...a)=>t(f,Math.min(ms,10),...a);`);
const run=(label,staleReads,env={})=>new Promise(done=>{stale=staleReads;manifestReads=0;
 const child=spawn(process.execPath,['--import',preload,join(root,'scripts/cloudflare-smoke.mjs'),ORIGIN],{env:{PATH:process.env.PATH,YUKEMURI_CRAWL_ACCESS_KEY:KEY,SNAPSHOT_ID:ID,SNAPSHOT_MANIFEST:built,SNAPSHOT_PAGE:page,...env}});
 let out='';child.stdout.on('data',d=>out+=d);child.stderr.on('data',d=>out+=d);
 child.on('close',code=>{const why=(out.match(/AssertionError \[ERR_ASSERTION\]: (.*)/)||[])[1]??'';console.log(`${label.padEnd(54)} exit=${code} manifest_reads=${manifestReads}${why?'  '+why.slice(0,60):''}`);done()})});
try{
 await run('SNAPSHOT_ID of another snapshot (not the built one)',0,{SNAPSHOT_ID:OLD});
 await run('previous manifest on every read (never spreads)',100000);
 await run('previous manifest for 5 reads, then new (fast spread)',5);
 await run('previous manifest for 6 reads, then new (25 s case)',6);
 await run('previous manifest for 35 reads, then new',35);
 await run('previous manifest for 36 reads, then new',36);
}finally{server.close();rmSync(folder,{recursive:true,force:true})}
