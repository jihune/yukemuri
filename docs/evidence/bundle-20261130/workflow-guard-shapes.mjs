// 판정 규칙: 옛 guard는 두 꼴을 놓치고(문제 목록이 비어 있음) 새 guard는 둘 다 거절한다. 진짜 workflow는 둘 다 통과한다.
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
const [oldPath,newPath]=process.argv.slice(2);
const oldG=await import(pathToFileURL(oldPath).href),newG=await import(pathToFileURL(newPath).href);
const collect=readFileSync('.github/workflows/collect.yml','utf8');
const MAIN="github.ref == 'refs/heads/main'";
// 꼴 1: 지킴이 부정한 괄호 안에 있다. 'snapshot' job의 if 한 줄을 바꾼다.
const line=collect.match(/^    if: github\.ref == 'refs\/heads\/main' && inputs\.mode == 'gentle' && needs\.collect\.outputs\.pages != '0'$/m)[0];
const negated=collect.replace(line,`    if: inputs.mode == 'gentle' && !(inputs.x && ${MAIN} && inputs.y)`);
// 꼴 2: snapshot job의 if를 지우고, 바로 뒤 job의 키에 주석을 달아 그 if가 snapshot의 것으로 읽히게 한다.
const sIdx=collect.indexOf('\n  snapshot:\n'),cIdx=collect.indexOf('\n  chain:\n');
const snap=collect.slice(sIdx,cIdx);
const noIf=snap.replace(/^    if: .*\n/m,'');
const commented=collect.slice(0,sIdx)+noIf+collect.slice(cIdx).replace('\n  chain:\n','\n  chain: # note\n');
let bad=0;
const show=(label,text,jobs)=>{const o=oldG.mainOnlyProblems(text,jobs),n=newG.mainOnlyProblems(text,jobs);console.log(label.padEnd(34),'old:',o.length?'reports':'no problem found','| new:',n.length?'reports':'no problem found');return [o,n]};
let [o,n]=show('real collect.yml',collect,['collect','snapshot','chain']);if(o.length||n.length)bad++;
[o,n]=show('guard inside negated bracket',negated,['snapshot']);if(o.length!==0||n.length===0)bad++;
[o,n]=show('next job key with a comment',commented,['snapshot']);if(o.length!==0||n.length===0)bad++;
console.log(bad===0?'VERDICT PASS (old misses both, new reports both, real file passes both)':'VERDICT FAIL '+bad);
process.exit(bad?1:0);
