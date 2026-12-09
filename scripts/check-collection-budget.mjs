// collection-budget.mjs without an account: pages from today's usage, the
// fallback when usage cannot be read, and the skip when the day is used up.
import assert from 'node:assert/strict';
import {mkdtempSync,writeFileSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {BUDGET,budgetToday,pagesFor} from './collection-budget.mjs';

// The measured costs (2026-10-18, after C04 and P04; the reads of a page 2026-12-08, C11; the snapshot 2026-12-08, V2) and the share of each free limit.
assert.deepEqual({...BUDGET},{maxPages:120,fallbackPages:16,minPages:16,share:0.85,writesPerPage:185,readsPerPage:8900,snapshotReads:170000,runReads:100});

// A fresh day: the cap. Nothing recorded yet counts as zero (an authorised query with no rows).
assert.equal(pagesFor({rowsRead:0,rowsWritten:0}).pages,120);
assert.equal(pagesFor({rowsRead:null,rowsWritten:null}).pages,120);
// Writes decide: 85,000 - 80,000 = 5,000 rows -> 27 pages.
assert.equal(pagesFor({rowsRead:0,rowsWritten:80_000}).pages,27);
// 2026-10-17 23:31Z: 90 a page allowed 79 pages, which wrote 10,224 rows and ended the day at 88.1%.
// 7,172 rows left -> 38 pages.
assert.equal(pagesFor({rowsRead:3_170_016,rowsWritten:77_828}).pages,38);
// Whatever today's usage, a run's pages stay within 85% at the costliest costs measured:
// 179.5 rows written a page (2026-10-18; a round of a Jalan detail and a new Jalan list page; runs wrote
// at most 56.0 a page) and 4 a run (the stored count); 8,859 rows read a page (2026-12-08, C11: the costliest of
// the 9 intervals of 120 pages on 12-03..12-08 with the days the 00:13Z backup had not finished left out, 8,858.8,
// run 47965492227, docs/C11-20261208.md; 6,066 on 11-20..11-22, C07R; 4,588 on 2026-10-18); and what the budget sets
// aside for the run's own reads and its stored count's (runReads, C07 plan 2) and for the snapshot after the
// run (snapshotReads: its builds read 155,113-157,293 rows on 11-16..11-22, docs/C07R-20261123.md, 160,447 on
// 2026-12-02, run 46805147547 job 143207967687, and 161,328 on 2026-12-08, run 47973647048).
// A run of 0 pages skips the collector and the snapshot.
for(let written=0;written<=85_000;written++){
 const {pages}=pagesFor({rowsRead:0,rowsWritten:written});
 assert.ok(pages===0||written+pages*179.5+4<=85_000,'writes '+written);
}
const READS_A_PAGE=8_859;
for(let read=0;read<=4_250_000;read++){
 const {pages}=pagesFor({rowsRead:read,rowsWritten:0});
 assert.ok(pages===0||read+pages*READS_A_PAGE+BUDGET.snapshotReads+BUDGET.runReads<=4_250_000,'reads '+read);
}
// The repeated check above takes its fixed term from BUDGET, so it only judges readsPerPage. What BUDGET sets aside
// for the snapshot and the run must still cover the costliest snapshot build measured (161,328 rows on 2026-12-08, run
// 47973647048; 160,447 on 2026-12-02, run 46805147547 job 143207967687) with the 5% margin of the V2 rule of
// docs/C07R-20261123.md (161,328 * 1.05 = 169,394.4), and the run's own 9 + 14 + 4 + 10 reads (C07 plan 2).
assert.ok(BUDGET.snapshotReads>=161_328*1.05&&BUDGET.runReads>=9+14+4+10,'the budget sets aside the costliest snapshot build with its 5% margin and the run itself');
// Reads decide: 4,250,000 - 3,800,000 - 170,000 - 100 = 279,900 rows -> 31 pages.
assert.equal(pagesFor({rowsRead:3_800_000,rowsWritten:0}).pages,31);
// 2026-10-13 05:36Z (87,579 written): over 85% of the writes, so the run skips.
assert.equal(pagesFor({rowsRead:1_647_393,rowsWritten:87_579}).pages,0);
assert.equal(pagesFor({rowsRead:4_200_000,rowsWritten:0}).pages,0);
// C04 follow-up: a run of 1-15 pages takes 0 and says why; 16 pages still run.
// Reads: 4,250,000 - 3,937,500 - 170,100 = 142,400 rows -> 16 pages; 1 row more -> 15 -> 0.
assert.equal(pagesFor({rowsRead:3_937_500,rowsWritten:0}).pages,16);
assert.deepEqual(pagesFor({rowsRead:3_937_501,rowsWritten:0}),{pages:0,reason:'today 0 rows written, 3937501 read; writes allow 459 pages, reads 15, cap 120; under 16 pages: skipped'});
// Writes: 85,000 - 82,040 = 2,960 rows -> 16 pages; 82,041 -> 15 -> 0.
assert.equal(pagesFor({rowsRead:0,rowsWritten:82_040}).pages,16);
assert.equal(pagesFor({rowsRead:0,rowsWritten:82_041}).pages,0);
assert.match(pagesFor({rowsRead:0,rowsWritten:82_041}).reason,/writes allow 15 pages, reads 458, cap 120; under 16 pages: skipped$/);
// A day already used up says nothing more.
assert.equal(pagesFor({rowsRead:4_200_000,rowsWritten:0}).reason,'today 0 rows written, 4200000 read; writes allow 459 pages, reads -14, cap 120');
// Unreadable usage: the pre-C03 run size, never the cap.
for(const bad of [null,undefined,{rowsRead:'x',rowsWritten:0},{rowsRead:0,rowsWritten:-1},{rowsRead:NaN,rowsWritten:0}])
 assert.equal(pagesFor(bad).pages,16,JSON.stringify(bad));

// budgetToday through cloudflare-usage.mjs queryDay with a stand-in GraphQL endpoint.
const folder=mkdtempSync(join(tmpdir(),'collection-budget-')),config=join(folder,'cloudflare-deploy.json');
writeFileSync(config,JSON.stringify({workerName:'yukemuri',databaseId:'0123abcd-4567-89ab-cdef-0123456789ab'}));
const env={CLOUDFLARE_API_TOKEN:'test-only-token',CLOUDFLARE_ACCOUNT_ID:'0123456789abcdef0123456789abcdef'};
const account=(read,written)=>({total:[],byStatus:[],d1:[],accountWorkers:[],accountD1:read===null?[]:[{sum:{rowsRead:read,rowsWritten:written}}]});
const answer=(status,body)=>{const calls=[];return {calls,fetch:async(url,init)=>{calls.push(JSON.parse(init.body).variables);return new Response(JSON.stringify(body),{status})}}};
const now=new Date('2026-10-14T00:30:00Z');
try{
 let api=answer(200,{data:{viewer:{accounts:[account(200_000,10_000)]}}});
 let result=await budgetToday({fetch:api.fetch,env,config,now});
 assert.equal(result.pages,120);assert.match(result.reason,/today 10000 rows written, 200000 read/);
 assert.equal(api.calls[0].date,'2026-10-14','today in UTC');
 api=answer(200,{data:{viewer:{accounts:[account(0,82_000)]}}});
 assert.equal((await budgetToday({fetch:api.fetch,env,config,now})).pages,16);
 api=answer(200,{data:{viewer:{accounts:[account(0,84_000)]}}});
 assert.equal((await budgetToday({fetch:api.fetch,env,config,now})).pages,0,'5 pages would fit: under 16, skipped');
 api=answer(200,{data:{viewer:{accounts:[account(null,null)]}}});
 assert.equal((await budgetToday({fetch:api.fetch,env,config,now})).pages,120,'no rows yet today');
 // Permission errors, server errors, an account the token cannot see, no token: fallback, never a throw.
 for(const [status,body] of [[403,{errors:[{message:'not authorized'}]}],[500,{}],[200,{data:{viewer:{accounts:[]}}}]]){
  api=answer(status,body);
  assert.equal((await budgetToday({fetch:api.fetch,env,config,now})).pages,16,String(status));
 }
 api=answer(200,{data:{viewer:{accounts:[account(0,0)]}}});
 assert.equal((await budgetToday({fetch:api.fetch,env:{},config,now})).pages,16,'no token');
 assert.equal(api.calls.length,0,'no request without a token');
 assert.equal((await budgetToday({fetch:async()=>{throw new TypeError('network')},env,config,now})).pages,16,'network error');
 assert.equal((await budgetToday({fetch:api.fetch,env,config:join(folder,'missing.json'),now})).pages,16,'no config');
}finally{rmSync(folder,{recursive:true,force:true})}
console.log('Collection budget passed: 120 pages on a fresh day, fewer as writes or reads near 85% of the free limits (reads of the run itself and of its snapshot reserved), 0 when used up or when fewer than 16 pages would fit, 16 when usage cannot be read.');
