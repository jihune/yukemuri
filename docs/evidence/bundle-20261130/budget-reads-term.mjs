// 판정 규칙: 반복 단언의 고정 항만 바꿔 본다. readsPerPage가 6,066보다 낮으면 새 항은 실패하고 옛 항은 6,060~6,065에서 통과해야 한다.
import {pathToFileURL} from 'node:url';
const {pagesFor,BUDGET}=await import(pathToFileURL(process.argv[2]).href);
const A=6_066,oldFixed=9+14+4+10+122_302+10_000+2*3_051*5.73,newFixed=BUDGET.snapshotReads+BUDGET.runReads;
const firstFail=fixed=>{for(let read=0;read<=4_250_000;read++){const {pages}=pagesFor({rowsRead:read,rowsWritten:0});if(!(pages===0||read+pages*A+fixed<=4_250_000))return read}return null};
console.log(`readsPerPage ${BUDGET.readsPerPage}: old term ${firstFail(oldFixed)===null?'passes':'fails'}, new term ${firstFail(newFixed)===null?'passes':'fails'}`);
