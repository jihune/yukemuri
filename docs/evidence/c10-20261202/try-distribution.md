# not yet 재시도 분포 (생성 시각 2026-12-02T04:40:24Z)

명령: `python3 -I analyze.py /tmp/claude-0/-home-user-yukemuri/b0fb35ef-6b14-5f36-930f-b9bad8dcbf21/scratchpad/c10-logs --logs /tmp/claude-0/-home-user-yukemuri/b0fb35ef-6b14-5f36-930f-b9bad8dcbf21/scratchpad/c10-logs/logs --out /tmp/claude-0/-home-user-yukemuri/b0fb35ef-6b14-5f36-930f-b9bad8dcbf21/scratchpad/c10-logs/try-distribution`

## 1. 센 job / 뺀 job

- deploy가 이름에 들어간 job: 173, 센 job: 172, 뺀 job: 1
- 뺀 까닭별: {'smoke_step_absent_or_skipped': 1}
  - job 142820786620 (run 46692990835): smoke_step_absent_or_skipped / job conclusion=failure, smoke step conclusions=[(20, 'skipped'), (24, 'skipped')]
- 이름에 deploy가 없는 job(대상 아님): [{'workflow': 'collect.yml', 'name': 'chain', 'conclusion': 'skipped', 'count': 88}, {'workflow': 'collect.yml', 'name': 'chain', 'conclusion': 'success', 'count': 157}, {'workflow': 'collect.yml', 'name': 'collect', 'conclusion': 'success', 'count': 246}, {'workflow': 'collect.yml', 'name': 'snapshot', 'conclusion': 'skipped', 'count': 86}]
- smoke 실행 172번, 결과 {'passed': 171, 'assertion_failed': 1}, 로그의 smoke 시작 줄 172개
- not yet 줄: 로그 전체 54개 / smoke 블록 안 54개

## 2. smoke 실행 한 번 단위, 대상 종류별 최대 try (열 = 최대 try, 값 = smoke 실행 수)

| 대상 종류 | 0 | 1 | 2 | 3 | 4 | 5 | >5 | 도달 못함(unreached) | unknown |
|---|---|---|---|---|---|---|---|---|---|
| manifest | 143 | 26 | 2 | 0 | 0 | 1 | 0 | 0 | 0 |
| file | 162 | 5 | 3 | 1 | 0 | 0 | 0 | 1 | 0 |
| page | 169 | 2 | 0 | 0 | 0 | 0 | 0 | 1 | 0 |

(파일 종류는 한 실행 안의 파일 중 가장 늦은 try. 실패한 실행에서 실패 대상 뒤의 종류는 읽히지 않아 unreached.)

smoke 실행 전체에서 어느 대상이든 가장 늦은 try:

| 가장 늦은 try | smoke 실행 수 |
|---|---|
| 0 | 135 |
| 1 | 30 |
| 2 | 5 |
| 3 | 1 |
| 4 | 0 |
| 5 | 1 |
| >5 | 0 |

## 2b. 개별 대상 단위 (참고)

| 대상 종류 | 0 | 1 | 2 | 3 | 4 | 5 | >5 | zero_count_unknown |
|---|---|---|---|---|---|---|---|---|
| manifest | 143 | 26 | 2 | 0 | 0 | 1 | 0 | 0 |
| file | 844 | 6 | 4 | 1 | 0 | 0 | 0 | 0 |
| page | 169 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |

(0열은 대상 수에서 not yet 있는 대상 수를 뺀 값: manifest·`/`는 도달한 실행마다 1, 파일은 Smoke passed 줄의 `N files`.)

not yet가 한 번이라도 찍힌 대상의 마지막 try 뒤 읽기 결과:

| 대상 종류 | 마지막 not yet try | 그 다음 읽기 | 대상 수 |
|---|---|---|---|
| manifest | 1 | passed | 26 |
| manifest | 2 | passed | 2 |
| manifest | 5 | failed | 1 |
| file | 1 | passed | 6 |
| file | 2 | passed | 4 |
| file | 3 | passed | 1 |
| page | 1 | passed | 2 |

## 3. 실패한 smoke 실행

| run id | job id | 날짜(UTC) | smoke 시작(UTC) | 끝내 안 맞은 대상 | 마지막 try | served snapshot 불일치 | 메시지 | 결과 |
|---|---|---|---|---|---|---|---|---|
| 46548077022 | 142314035465 | 2026-12-01 | 2026-12-01T01:14:19Z | /snapshot/manifest.json | 5 | served snapshot is not the one this run built | served snapshot is not the one this run built | assertion_failed |

## 4. 간격과 걸린 시간

- 같은 대상의 연속 try 간격(초): {'n': 12, 'min': 5.056, 'median': 5.215, 'max': 5.541}, 구간별 {'<5.0': 0, '5.0-5.5': 11, '5.5-6.0': 1, '6.0-8.0': 0, '>=8.0': 0}
- 다른 대상 사이 인접 not yet 간격(초): {'n': 5, 'min': 5.428, 'median': 5.628, 'max': 6.733}, 구간별 {'<5.0': 0, '5.0-5.5': 1, '5.5-6.0': 3, '6.0-8.0': 1, '>=8.0': 0}
- 첫 not yet부터 smoke 끝(Smoke passed 줄 또는 AssertionError 줄)까지(초), not yet가 있는 smoke 실행: {'n': 37, 'min': 6.582, 'median': 11.155, 'max': 31.476}
  - 결과별: {'assertion_failed': {'n': 1, 'min': 25.301, 'median': 25.301, 'max': 25.301}, 'passed': {'n': 36, 'min': 6.582, 'median': 11.014, 'max': 31.476}}
- 첫 not yet부터 마지막 not yet까지(초), 같은 실행(not yet 줄이 하나뿐인 실행은 0): {'n': 37, 'min': 0.0, 'median': 0.0, 'max': 23.166}
- 같은 값, not yet 줄이 2개 이상인 실행만: {'n': 8, 'min': 5.099, 'median': 8.183, 'max': 23.166}
- 한 대상의 첫 try부터 마지막 try까지(초), try가 2개 이상인 대상: {'n': 8, 'min': 5.099, 'median': 5.32, 'max': 20.248}

## 5. 이상한 점

- 없음

- 대조 실행 시각 2026-12-02T04:41:14Z
## 6. 대조 (스크립트가 실제로 센다는 확인)

- 먼저 `grep -c "not yet (try" logs/*.log`로 센 것: not yet 줄이 하나라도 있는 로그 37개, 줄 합계 54개 (스크립트 결과: not yet가 있는 smoke 실행 37번, 줄 54개)

### 대조 minus5: delete the `not yet (try 5)` line of the failed job

- 전체 로그 세트(원본 대비, 이 로그 하나만 바꿈): `/notyet_lines_in_smoke_runs` 54 -> 53; `/overall_max_try_per_smoke_run/4` 0 -> 1; `/overall_max_try_per_smoke_run/5` 1 -> 0; `/per_run_kind_max_try/manifest/4` 0 -> 1; `/per_run_kind_max_try/manifest/5` 1 -> 0; `/per_target_instance_max_try/manifest/4` None -> 1; `/per_target_instance_max_try/manifest/5` 1 -> None; `/targets_after_last_notyet/manifest/try4_failed` None -> 1; `/targets_after_last_notyet/manifest/try5_failed` 1 -> None
- 그 로그 하나만(원본 사본 대비): `/notyet_lines_in_smoke_runs` 5 -> 4; `/overall_max_try_per_smoke_run/4` 0 -> 1; `/overall_max_try_per_smoke_run/5` 1 -> 0; `/per_run_kind_max_try/manifest/4` 0 -> 1; `/per_run_kind_max_try/manifest/5` 1 -> 0; `/per_target_instance_max_try/manifest/4` None -> 1; `/per_target_instance_max_try/manifest/5` 1 -> None; `/targets_after_last_notyet/manifest/try4_failed` None -> 1; `/targets_after_last_notyet/manifest/try5_failed` 1 -> None

### 대조 plus6: plant one `not yet (try 6)` line (synthetic time 01:14:44.75) after the try 5 line

- 전체 로그 세트(원본 대비, 이 로그 하나만 바꿈): `/anomalies_count` 0 -> 1; `/notyet_lines_in_smoke_runs` 54 -> 55; `/overall_max_try_per_smoke_run/5` 1 -> 0; `/overall_max_try_per_smoke_run/>5` None -> 1; `/per_run_kind_max_try/manifest/5` 1 -> 0; `/per_run_kind_max_try/manifest/>5` None -> 1; `/per_target_instance_max_try/manifest/5` 1 -> None; `/per_target_instance_max_try/manifest/>5` None -> 1; `/targets_after_last_notyet/manifest/try5_failed` 1 -> None; `/targets_after_last_notyet/manifest/try6_failed` None -> 1
- 그 로그 하나만(원본 사본 대비): `/anomalies_count` 0 -> 1; `/notyet_lines_in_smoke_runs` 5 -> 6; `/overall_max_try_per_smoke_run/5` 1 -> 0; `/overall_max_try_per_smoke_run/>5` None -> 1; `/per_run_kind_max_try/manifest/5` 1 -> 0; `/per_run_kind_max_try/manifest/>5` None -> 1; `/per_target_instance_max_try/manifest/5` 1 -> None; `/per_target_instance_max_try/manifest/>5` None -> 1; `/targets_after_last_notyet/manifest/try5_failed` 1 -> None; `/targets_after_last_notyet/manifest/try6_failed` None -> 1

### 대조 minus1: delete the only `not yet (try 1)` line of job 125072263456

- 전체 로그 세트(원본 대비, 이 로그 하나만 바꿈): `/notyet_lines_in_smoke_runs` 54 -> 53; `/overall_max_try_per_smoke_run/0` 135 -> 136; `/overall_max_try_per_smoke_run/1` 30 -> 29; `/per_run_kind_max_try/manifest/0` 143 -> 144; `/per_run_kind_max_try/manifest/1` 26 -> 25; `/per_target_instance_max_try/manifest/0` 143 -> 144; `/per_target_instance_max_try/manifest/1` 26 -> 25; `/targets_after_last_notyet/manifest/try1_passed` 26 -> 25
- 그 로그 하나만(원본 사본 대비): `/notyet_lines_in_smoke_runs` 1 -> 0; `/overall_max_try_per_smoke_run/0` 0 -> 1; `/overall_max_try_per_smoke_run/1` 1 -> 0; `/per_run_kind_max_try/manifest/0` 0 -> 1; `/per_run_kind_max_try/manifest/1` 1 -> 0; `/per_target_instance_max_try/manifest/0` None -> 1; `/per_target_instance_max_try/manifest/1` 1 -> None; `/targets_after_last_notyet/manifest/try1_passed` 1 -> None

### 대조 plus5_in_passing: plant a `text.json: not yet (try 5)` line after its try 2 line in a passing job (143183601877): the run still ends in Smoke passed

- 전체 로그 세트(원본 대비, 이 로그 하나만 바꿈): `/anomalies_count` 0 -> 1; `/notyet_lines_in_smoke_runs` 54 -> 55; `/overall_max_try_per_smoke_run/2` 5 -> 4; `/overall_max_try_per_smoke_run/5` 1 -> 2; `/per_run_kind_max_try/file/2` 3 -> 2; `/per_run_kind_max_try/file/5` 0 -> 1; `/per_target_instance_max_try/file/2` 4 -> 3; `/per_target_instance_max_try/file/5` None -> 1; `/targets_after_last_notyet/file/try2_passed` 4 -> 3; `/targets_after_last_notyet/file/try5_passed` None -> 1
- 그 로그 하나만(원본 사본 대비): `/anomalies_count` 0 -> 1; `/notyet_lines_in_smoke_runs` 5 -> 6; `/overall_max_try_per_smoke_run/2` 1 -> 0; `/overall_max_try_per_smoke_run/5` 0 -> 1; `/per_run_kind_max_try/file/2` 1 -> 0; `/per_run_kind_max_try/file/5` 0 -> 1; `/per_target_instance_max_try/file/2` 2 -> 1; `/per_target_instance_max_try/file/5` None -> 1; `/targets_after_last_notyet/file/try2_passed` 2 -> 1; `/targets_after_last_notyet/file/try5_passed` None -> 1
