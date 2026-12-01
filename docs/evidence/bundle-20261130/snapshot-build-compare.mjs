// 판정 규칙(docs/BUNDLE-20261130.md): 같은 임시 D1에서 고치기 전·후 build-search-snapshot.mjs로 만든 스냅숏 파일
// (core·cards·text·status·geo)의 바이트가 같고, manifest는 inputs 해시(와 그 해시가 만드는 차이)만 달라야 통과다.
import {createRequire} from 'node:module';
import {mkdtempSync,mkdirSync,writeFileSync,readFileSync,readdirSync,realpathSync,rmSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {tmpdir} from 'node:os';
import {pathToFileURL} from 'node:url';
import {mkdtempSync as mk} from 'node:fs';
import assert from 'node:assert/strict';
const require=createRequire(realpathSync('node_modules/wrangler/package.json'));
const {Miniflare}=require('miniflare');
const KEY='compare-only',temp=mkdtempSync(join(tmpdir(),'yukemuri-snap-compare-'));
const modules=[{type:'ESModule',path:resolve('dist/server/index.js')},...readdirSync('dist/server',{recursive:true}).filter(p=>p.endsWith('.js')&&p!=='index.js').map(p=>({type:'ESModule',path:resolve('dist/server',p)}))];
const mf=new Miniflare({modules,modulesRoot:resolve('dist/server'),compatibilityDate:'2026-05-15',compatibilityFlags:['nodejs_compat'],d1Databases:{DB:'compare'},d1Persist:join(temp,'d1'),bindings:{CRAWL_ACCESS_KEY:KEY}});
let verdict='FAIL';
try{
 const db=await mf.getD1Database('DB');
 for(const f of readdirSync('drizzle').filter(f=>f.endsWith('.sql')).sort())for(const s of readFileSync(join('drizzle',f),'utf8').split('--> statement-breakpoint').map(s=>s.trim()).filter(Boolean))await db.prepare(s).run();
 const r=await mf.dispatchFetch('http://localhost/api/crawl-prepare',{method:'POST',headers:{'X-Yukemuri-Crawl-Key':KEY}});assert.equal(r.status,200);
 const oldM=await import(pathToFileURL(resolve('scripts/zz-snap-old.mjs')).href),newM=await import(pathToFileURL(resolve('scripts/build-search-snapshot.mjs')).href);
 const out={},lib=createRequire(import.meta.url)(newM.compileLib(mkdtempSync(join(temp,'lib-')))),geocode=async list=>list.map(()=>null);
 for(const [name,m] of [['old',oldM],['new',newM]]){
  const dir=join(temp,name);mkdirSync(dir,{recursive:true});writeFileSync(join(dir,'index.html'),'<!DOCTYPE html><html><head><meta charset="utf-8"></head><body></body></html>');
  await m.buildSnapshot({db,out:dir,now:new Date('2026-10-12T00:00:00Z'),geocode,builder:lib,inputs:m.snapshotInputs().hash});
  const manifest=JSON.parse(readFileSync(join(dir,'snapshot','manifest.json'),'utf8')),v=join(dir,'snapshot','v',manifest.id);
  out[name]={manifest,files:Object.fromEntries(readdirSync(v).sort().map(f=>[f,readFileSync(join(v,f),'utf8')])),inputsNow:m.snapshotInputs()};
 }
 const names=Object.keys(out.old.files);
 console.log('snapshot files:',names.join(','),'| old id',out.old.manifest.id,'new id',out.new.manifest.id);
 for(const n of names)assert.equal(out.new.files[n],out.old.files[n],'file differs: '+n);
 assert.deepEqual(Object.keys(out.new.files),names);
 const strip=m=>{const {inputs,...rest}=m;return rest};
 assert.deepEqual(strip(out.new.manifest),strip(out.old.manifest),'manifest differs beyond inputs');
 console.log('manifest.inputs old',String(out.old.manifest.inputs).slice(0,12),'new',String(out.new.manifest.inputs).slice(0,12));
 assert.notEqual(out.new.manifest.inputs,out.old.manifest.inputs,'the inputs hash should change');
 assert(!out.old.inputsNow.files.includes('cloudflare-deploy.json')&&out.new.inputsNow.files.includes('cloudflare-deploy.json'));
 verdict='PASS';
}finally{await mf.dispose();rmSync(temp,{recursive:true,force:true})}
console.log('VERDICT '+verdict);process.exit(verdict==='PASS'?0:1);
