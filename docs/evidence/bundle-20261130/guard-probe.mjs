// 주어진 build-search-snapshot.mjs의 readOnly가 각 문장을 거절하는지, 같은 문장을 메모리 SQLite가 실제로 실행해 행을 지우는지 본다.
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
import {DatabaseSync} from 'node:sqlite';

const {readOnly} = await import(pathToFileURL(resolve(process.argv[2])).href);
const guard = readOnly({prepare: () => ({})}).db;
const cases = [
  ['$a(--) in a CTE', 'WITH x AS (SELECT $a(--)) DELETE FROM hotels'],
  ['$é(--) non-ASCII name (Codex)', 'WITH x AS (SELECT $é(--)) DELETE FROM hotels'],
  ["$ inside a CTE name, quote in brackets (Opus P2-1)", "WITH x$a(')x') AS (SELECT 1) DELETE FROM hotels"],
  ['@a(--)', 'WITH x AS (SELECT @a(--)) DELETE FROM hotels'],
  [':a(--)', 'WITH x AS (SELECT :a(--)) DELETE FROM hotels'],
  ['#a(--)', 'WITH x AS (SELECT #a(--)) DELETE FROM hotels'],
];
for (const [label, sql] of cases) {
  let refused = false;
  try { guard.prepare(sql); } catch { refused = true; }
  let rowsLeft = 'n/a';
  try {
    const db = new DatabaseSync(':memory:');
    db.exec('CREATE TABLE hotels(id TEXT)');
    db.exec("INSERT INTO hotels VALUES ('a'),('b')");
    db.prepare(sql).run({});
    rowsLeft = db.prepare('SELECT count(*) AS c FROM hotels').get().c;
  } catch (e) { rowsLeft = 'sqlite error: ' + String(e.message).slice(0, 40); }
  console.log(label.padEnd(54), refused ? 'refused' : 'PASSED ', '| rows left', rowsLeft);
}
