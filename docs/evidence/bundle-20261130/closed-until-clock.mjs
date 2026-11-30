// 판정 규칙: 시계를 먼 날로 돌렸을 때 옛 고정 날짜는 계약에서 거절되고 고친 식은 통과해야 한다.
// 계약은 lib/lifecycle-contract.ts(Worker가 쓰는 것)이고 시계는 Date를 바꿔 돌린다.
import {pathToFileURL} from 'node:url';
const RealDate=Date;
function setClock(iso){
 const fixed=RealDate.parse(iso);
 globalThis.Date=class extends RealDate{constructor(...a){a.length?super(...a):super(fixed)}static now(){return fixed}};
}
const {lifecyclePatch}=await import(pathToFileURL(process.argv[2]).href);
const payload=closedUntil=>({id:'qa-current',state:'temporarily_closed',sourceUrl:'https://official.example/closure',sourceKind:'official_property',sourceLabel:'QA official notice',evidence:'Whole property temporarily closed for renovation.',identityEvidence:'Exact hotel name and address verified.',checkedAt:new Date().toISOString(),effectiveDate:new Date().toISOString().slice(0,10),closedUntil});
let bad=0;
for(const day of ['2026-11-30T12:00:00Z','2027-06-30T12:00:00Z','2027-07-01T00:30:00Z','2027-07-01T23:59:00Z','2030-01-01T00:30:00Z','2099-01-01T00:30:00Z']){
 setClock(day);
 const old=lifecyclePatch.safeParse(payload('2027-06-30')).success;
 const fixed=lifecyclePatch.safeParse(payload(new Date(Date.now()+180*86400000).toISOString().slice(0,10))).success;
 console.log(day,'old fixed date accepted:',old,'| today+180 accepted:',fixed);
 // 옛 고정 날짜는 2027-07-01부터 거절돼야 하고(통제 확인), 고친 식은 어느 날이든 통과해야 한다.
 const expectOld=RealDate.parse(day)<RealDate.parse('2027-07-01T00:00:00Z');
 if(old!==expectOld||!fixed)bad++;
}
console.log(bad===0?'VERDICT PASS':'VERDICT FAIL ('+bad+')');
process.exit(bad===0?0:1);
