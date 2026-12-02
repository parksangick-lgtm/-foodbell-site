# 일정표 담당 → 내역서 '담당·차량' 저절로 적기 — 계획서

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** '확정 행사 불러오기'로 채운 일정표 줄의 담당 · 차량이 바뀌면, 그 행사 내역서의 `staffCar` 에 저절로 적고, 인쇄한 내역서는 '인쇄함' 그대로 둔다.

**Architecture:** 불러온 줄에 행사 id(`data-ev`)와 마지막으로 맞춘 글(`data-ev-car`)을 남긴다(저장 HTML 에 같이 남음). 일정표가 저장될 때 조금 기다렸다가
(치는 칸은 건너뜀) 글이 달라진 줄만 저장소 한 묶음 처리로 적는다 — 그 순간 '인쇄함'이면 `printedAt` 과 `updatedAt` 을 같은 서버 시각으로.
사무실 PC 프로그램 · 보안 규칙은 안 바꾼다.

**Tech Stack:** 정적 html + ES 모듈, Firebase Firestore 웹 SDK(`runTransaction`), 시험 — `node --test`(JS) · pytest + Playwright(서류 시험, 시험 프로젝트).

**상태:** 계획서 사장님 확인함(12-02 "그렇게해줘"). 만들기는 `c:\galleypark` 에서 연 새 대화에서 관리자(`foodbell-manager`)가 —
사무실 PC 의 휴대폰용 PDF 다시 그리기(12-02 21:16 시작)가 끝난 뒤에(같은 PC 부하로 시험이 가짜 실패하지 않게). 올리기 직전에 사장님께 한 번 더 여쭘(Task 4 Step 4).
**12-03 사무실:** Task 1 ~ 4 Step 3 · Task 5 만듦(JS 146 · 서류 시험 241 통과, 320 넘침 0). 사장님 "지금 올리기" — 남긴 드문 경우: 두 기기에서 같은 줄을 고치고 앞 기기가 못 적고 떠나면, 앞 기기를 다시 열 때 옛 담당이 적힐 수 있음(추정, 관리자 보고 R1). 남은 것: Step 5 배포 확인 · Step 6 첫 실제 사용 뒤 확인(실제 저장소 읽기 — 그때 사장님께 여쭘).

**Spec:** `docs/superpowers/specs/2026-12-01-daily-staff-to-sheet-design.md` (사장님 확인함 12-01). 6절 가정 셋은 12-02 사무실에서 확인 끝 —
`C:\dev\vibe-study\skill-observations\evidence\2026-12-02-daily-staff-counts\`(`assume12-output.txt` · `count-output.txt`).

## 확인한 숫자 (12-02 사무실, 실제 저장소 — 읽기만, 건수만)

- 확정 119건 중 '담당·차량' 채움 **4** · 인쇄 표시 83 · 지금 '인쇄함' 75. → 설계의 추정("내역서에는 담당을 다시 안 적으신다") 맞음.
- 일정표 43장 · 줄 196개 모두 담당이 적혀 있음. 그날 확정 행사와 짝이 맞는 줄 80개(40%) — 그중 75개는 내역서 담당이 비어 있음.
  최근 11-28 ~ 12-01 은 줄 대부분(4/5 · 4/6 · 5/5 · 4/4)이 확정 행사와 짝 → 시제철에는 이 기능이 닿는 줄이 많다. 나머지는 제사 · 행사 일(내역서 없음).
- 가정 1: 한 번 쓰기 · 한 묶음 처리 둘 다 서버 시각 둘이 같음(시험 프로젝트). 실제 저장소에도 `printedAt == updatedAt` 인 확정 20건(printed.py 가 쓴 것).
- 가정 2: 그렇게 쓴 행사 → `pdf_sync.folder` = '확정'. 대조: 인쇄 표시 없음 · 인쇄 뒤 고침 → '확정 (인쇄 전)'.
- 가정 3: `staff_sheets._PLAIN` 에 `staffCar` 있음(11줄), 고친 행사만 다시 올림(`updatedAt > since`).

## Global Constraints

- 시험은 **시험 프로젝트에만** 쓴다(`C:\foodbell-keys\sije-test-admin.json`). 실제 데이터에 시험으로 쓰지 않는다.
- `서류최종점검.py` 와 서류 시험은 같이 돌리지 않는다. Playwright 시험 묶음도 한 PC 에서 동시에 돌리지 않는다.
- 사무실 PC 프로그램(`tools/sije_web/pdf_sync.py` · `staff_sheets.py` · `printed.py` · `office_agent.py`) · `firestore.rules` 는 **고치지 않는다** → 예약 작업 다시 켜기 · 규칙 올리기 없음.
- '인쇄함' 판정은 `pdf_sync.printed` 와 똑같이: `printedAt` 이 있고 (`updatedAt` 이 없거나 `updatedAt <= printedAt`). 시각 비교는 초 · 나노초까지(밀리초로 자르지 않는다).
- 글 잇기: 담당 칸과 차량 칸을 `' · '` 로 잇는다. 빈 쪽은 뺀다. 둘 다 비면 `''`(내역서 칸도 비움).
- 실패 알림 글(그대로): `내역서에 담당을 적지 못했습니다 (${code})` — code 는 `e.code || e.name || '알 수 없음'`. 잘 적혔을 때는 알림 없음.
- 손님 이름 · 번호 · 행사 id 를 콘솔 · 주소(URL) · 직원 게시판(`share()` 의 rows) · 사진 카드에 새로 싣지 않는다.
- 캐시 번호: 고친 css/js 를 `?v=` 로 부르는 곳 전부 올린다. 목록은 손으로 적지 말고 과제 끝에 `git diff --name-only -- js/ css/` 와 파일마다
  `git grep -n "<파일이름>?v="` 로 뽑는다(기록장 #159). `store.js` 는 부르는 곳 전부 같은 번호(`js/sije/store.js` 6줄 주석).
- 이 저장소는 답이 끝날 때 자동 저장(commit · push → 버셀 배포)된다. 과제 사이 커밋은 하지 않는다(커밋 단계 없음). 시작 커밋을 적어 두고 과제마다 바꾼 파일 목록을 남긴다.
- `CLAUDE.md` · `.claude/` · 훅 · 도우미 설명서는 도우미가 고치지 않는다(메인이 한다).

## Review Focus

1. **줄을 손으로 다 비웠다가 다른 일을 친 경우** — 이음이 남아 엉뚱한 내역서에 적히면 안 된다 → 비운 줄(`filled` 거짓)은 이음을 뗀다. 시험: Task 3 `test_daily_staff_cleared_row_unlinks`.
2. **빈 줄을 다시 채울 때(사진으로 채우기 · 다른 행사 불러오기)** — 그 줄에 옛 이음이 있으면 바꾸거나 뗀다(`fillRows`). 시험: `test_daily_staff_photo_fill_reused_row_unlinks`.
3. **끊긴 곳 · 저장소 거절** — 일정표 저장은 그대로, 한 줄 알림, 다음 저장 때 다시. 알림이 치는 내내 되풀이되지 않게 실패가 이어지는 동안 한 번만. 시험: `test_daily_staff_write_failure_toast_and_retry`.
4. **이어 친 이름 단추** — 이름 단추로 담당을 넣어도(입력 이벤트) 적힌다. 시험: Task 3 `test_daily_staff_name_button_writes`.
5. **직원 화면 · 사진에 행사 id 가 안 나감** — `share()` · `rowsData()` 결과와 사진 카드 글에 `data-ev` 값이 없다. 시험: `test_daily_staff_link_not_shared`.

---

### Task 1: 담당 · 차량 잇기와 '인쇄함' 판정 — 순수 함수 모듈

**Files:**
- Create: `js/docs/staff-car.js`
- Modify: `daily-schedule.html` — 안의 `splitCar`(1183~1188줄 근처)를 지우고 새 모듈에서 import (그 함수를 부르는 곳은 이 파일 `eventRow` 하나 — `git grep -n splitCar` 로 확인. 지우기와 마지막 부르는 곳 바꾸기를 같은 과제에서, #161)
- Test: `tools/sije_web/js-tests/staff-car.test.mjs`

**Interfaces:**
- Produces (`js/docs/staff-car.js`):
  - `splitCar(text: string) -> [staff: string, car: string]` — 지금 `daily-schedule.html` 의 것과 똑같은 동작(옮기기만).
  - `joinCar(staff: string, car: string) -> string` — 앞뒤 빈칸 떼고 빈 쪽 빼고 `' · '` 로.
  - `isPrinted(ev: {printedAt?, updatedAt?}) -> boolean` — 시각은 `{seconds, nanoseconds}` 꼴(Firestore Timestamp)로 받는다.
  - `staffCarPatch(ev, text: string, now) -> object` — `isPrinted(ev)` 면 `{staffCar: text, printedAt: now, updatedAt: now}`, 아니면 `{staffCar: text, updatedAt: now}`.

- [ ] **Step 1: 실패하는 시험 쓰기** — `staff-car.test.mjs` (기존 `cards.test.mjs` 처럼 `node:test` · `node:assert/strict`):
  - `joinCar('가 · 나', '1호차') === '가 · 나 · 1호차'`, `joinCar(' 가 ', '') === '가'`, `joinCar('', '1호차') === '1호차'`, `joinCar('', '') === ''`.
  - 왕복: `'가짜담당 · 1호차'`, `'가 · 나 · 2호차'`, `'가'`, `'1호차'`, `''` 각각 `joinCar(...splitCar(x)) === x`.
  - `splitCar('가짜담당 · 1호차')` → `['가짜담당', '1호차']`, `splitCar('가, 나/3 호 차')` → `['가 · 나', '3 호 차']`(지금 동작 그대로 붙잡기).
  - `isPrinted({})` 거짓 · `{printedAt: T(5,0), updatedAt: T(5,0)}` 참 · `{printedAt: T(5,0), updatedAt: T(5,1)}` 거짓(1 나노초 늦음) · `{printedAt: T(5,0)}` 참 · `{printedAt: T(5,999000), updatedAt: T(5,999500)}` 거짓(같은 밀리초 안) — `T = (s, n) => ({seconds: s, nanoseconds: n})`.
  - `staffCarPatch` — 인쇄함이면 키 셋이고 `printedAt` 과 `updatedAt` 이 같은 `now` 객체, 아니면 `printedAt` 키가 **없다**(`'printedAt' in p === false`).
- [ ] **Step 2: 돌려서 실패 확인** — `node --test tools/sije_web/js-tests/staff-car.test.mjs` → 모듈 없음으로 실패.
- [ ] **Step 3: `js/docs/staff-car.js` 만들기** — 위 네 함수 export. `splitCar` 는 지금 코드 그대로 옮긴다.
- [ ] **Step 4: `daily-schedule.html` 에서 import 로 바꾸기** — 인라인 `splitCar` 를 지우고 `import { splitCar, joinCar } from './js/docs/staff-car.js?v=1';` 를 다른 import 줄(530~535) 옆에.
- [ ] **Step 5: 시험** — `node --test tools/sije_web/js-tests/*.test.mjs` → 기준(12-01 집: 140 pass) + 새 시험, fail 0.
  서류 시험: `python -X utf8 -m pytest tools/sije_web/tests/test_doc_pages.py -k "daily_events" -q -rf` (먼저 `--collect-only -q | tail -1` 로 개수) → 전부 통과(불러오기의 담당 · 차량 나누기가 그대로인지).

### Task 2: 저장소 쓰기 — `writeStaffCar` (공통 부품을 거쳐 일정표에)

**Files:**
- Modify: `js/sije/store.js` — `ensureViewKey`(94줄) 아래에 새 함수, 위에 `staff-car.js` import
- Modify: `js/docs/doc-page.js` — import 목록(12줄 근처)에 `writeStaffCar`, `D.eventsOn = eventsOn;`(213줄) 아래에 `D.writeStaffCar = writeStaffCar;`
- Modify: 캐시 번호 — `store.js?v=7` → `8` (doc-page.js · list-page.js · sheet-page.js · `test_sheet_page.py` 에 적힌 곳), `doc-page.js?v=20` → `21` (부르는 html 전부). 목록은 Global Constraints 의 grep 으로.
- Test: `tools/sije_web/js-tests/doc-page-imports.test.mjs`(있는 시험 — import 이름이 store.js export 에 있는지), 서류 시험 파일 전체

**Interfaces:**
- Consumes: `staffCarPatch` (Task 1)
- Produces: `writeStaffCar(id: string, text: string) -> Promise<void>` — `runTransaction` 안에서 그 행사를 읽고, 없으면 `code: 'not-found'` 오류로 거절,
  있으면 `tx.update(ref, staffCarPatch(snap.data(), text, fs.serverTimestamp()))`. 화면에서는 `window.FoodbellDoc.writeStaffCar`.

- [ ] **Step 1: 함수 · 연결 넣기** (위 Files 그대로). 함수 위 주석: 무엇을 지키는지 한 줄(설계 3-4절, `pdf_sync.printed` 와 같은 판정).
- [ ] **Step 2: 캐시 번호** — `git grep -n "store.js?v="` · `git grep -n "doc-page.js?v="` 결과 전부. 끝나면 두 grep 에 옛 번호가 0 줄(`-- ':!docs'` 로 좁혀서).
- [ ] **Step 3: 시험** — JS 전체(fail 0) · `test_doc_pages.py` **파일 전체**(여러 서류가 같이 쓰는 `doc-page.js` 를 고쳤으므로 — 스킬 2절 표 둘째 줄) · `test_sheet_page.py` · `test_selector_trap.py`. 실패가 나면 먼저 기록에서 `429` · `Quota exceeded` 를 찾는다.

### Task 3: 일정표 — 줄 잇기 · 저장 때 적기 · 실패 알림

**Files:**
- Modify: `daily-schedule.html` — `eventRow`(1190) · `newEvents`(1210) · `loadEvents`(1224) · `offerEvents`(1240) · `fillRows`(1098) · `save`(730) · staff/car 칸 `focusout`
- Test: `tools/sije_web/tests/test_doc_pages.py` — '확정 행사 불러오기' 절(3224줄~) 뒤에 새 절 `# ---------- 일정표 담당 → 내역서 (2026-12-02) ----------`

**Interfaces:**
- Consumes: `splitCar` · `joinCar` (Task 1), `window.FoodbellDoc.writeStaffCar` (Task 2)
- 줄 표시(저장 HTML 에 남음): `tr.item[data-ev="<행사 id>"]`, `data-ev-car="<마지막으로 내역서와 맞춘 joinCar 값>"`.

- [ ] **Step 1: 실패하는 서류 시험 쓰기** — `put_events` · `daily_new` · `edit_cell` · `wait_db` · `ev_day` 를 그대로 쓴다. 날짜는 `ev_day(330)` 대처럼 다른 시험과 안 겹치게.
  행사 문서의 시각은 시험에서 `datetime` 으로 넣는다(`printedAt` · `updatedAt`). 쓰기를 기다리는 시험은 `wait_db(...)`, '안 적힘' 시험은 **같은 일정표에
  적혀야 하는 줄 하나를 같이 두고 그 줄이 적힌 것을 기다린 뒤** 다른 행사의 `updatedAt` 이 그대로인지 본다(안 뜸에 뜻을 주는 대조).
  1. `test_daily_staff_writes_staffcar` — 불러온 줄 담당을 '가짜둘' 로 고치고 칸 밖을 누름 → 그 행사 `staffCar == '가짜둘 · 1호차'`(차량 그대로).
  2. `test_daily_staff_keeps_printed` — `printedAt == updatedAt`(인쇄함) 행사 → 적은 뒤 `printedAt == updatedAt`, 그 문서를 `pdf_sync.folder` 에 넣으면 `'확정'`.
  3. `test_daily_staff_unprinted_stays_unprinted` — 인쇄 표시 없는 행사 → 적은 뒤에도 `'printedAt' not in doc`.
  4. `test_daily_staff_edited_after_print_keeps_printedat` — `printedAt < updatedAt` 행사 → 적은 뒤 `printedAt` 이 넣은 값 그대로, `folder` = `'확정 (인쇄 전)'`.
  5. `test_daily_staff_hand_and_held_rows_untouched` — 손으로 친 줄(장소가 행사와 같아도) · 연기 표시한 불러온 줄의 담당을 고침 → 그 두 행사 `updatedAt` 그대로(대조 줄은 적힘).
  6. `test_daily_staff_other_field_no_write` — 불러온 줄의 메모 · 시간만 고침 → `updatedAt` 그대로(대조 줄은 적힘).
  7. `test_daily_staff_after_reopen` — 불러오고 닫았다가(새로 열기) 담당 고침 → 적힘.
  8. `test_daily_staff_sheet_edit_not_overwritten` — 불러온 뒤 시험 쪽에서 행사 `staffCar` 를 '내역서에서' 로 바꿈 → 일정표의 다른 칸만 고침 → `staffCar == '내역서에서'`.
  9. `test_daily_staff_clear_both_empties_sheet` — 불러온 줄(다른 칸은 그대로)의 담당 · 차량을 둘 다 지움 → `staffCar == ''`(설계 3-3절).
  + Review Focus 1 ~ 5 의 시험 다섯(이름은 Review Focus 에 적은 대로).
    3번 실패 시험은 `window.FoodbellDoc.writeStaffCar` 를 거절하는 가짜(`code: 'unavailable'`)로 바꿔 알림 글을 보고, 진짜로 되돌린 뒤 아무 칸이나 고치면 적힌다.
- [ ] **Step 2: 돌려서 실패 확인** — 이 절만 `-k "daily_staff"`(개수 먼저). '안 적힘' 시험(5 · 6 · 8 · Review Focus 1 · 2)이 **어느 줄에서** 빨간지 적는다 —
  보호 줄(`updatedAt` 그대로)에서가 아니라 대조 줄 기다리기에서 빨간 것이 정상이다(기능이 없으니 대조 줄도 안 적힘). 기록장 #169.
- [ ] **Step 3: 만들기** —
  - `newEvents()` 가 `[{id, ev}]` 를 돌려주게(정렬 · 거르기는 그대로), `loadEvents` · `offerEvents` 는 `({id, ev}) => eventRow(ev, id)`.
  - `eventRow(ev, id)` 가 줄 객체에 `ev: id` 를 더한다.
  - `fillRows`: 줄을 채운 뒤 `r.ev` 가 있으면 `tr.dataset.ev = r.ev; tr.dataset.evCar = joinCar(field(tr,'staff'), field(tr,'car'))`, 없으면 두 표시를 지운다.
  - `syncStaff()`(새): 주인 · `writeStaffCar` 있을 때만. `tr.item[data-ev]` 마다 — 안 채워진 줄은 이음을 떼고 넘어감, 연기 · 취소 줄 넘어감,
    지금 포커스가 그 줄 담당 · 차량 칸이면 넘어감, `joinCar` 값이 `data-ev-car` 와 같으면 넘어감. 남은 줄을 차례로 `writeStaffCar` → 성공하면 `data-ev-car` 갱신.
    표시가 하나라도 바뀌었으면 `save()` 로 저장(다음 `syncStaff` 는 할 것이 없어 끝난다). 실패가 있으면 알림 한 줄 — 실패가 이어지는 동안은 한 번만(성공하면 다시 알릴 수 있게).
  - 부르는 때: `save()` 안에서 `queueStaffSync()`(2000ms 모아서 한 번), 그리고 담당 · 차량 칸 `focusout` 에서 `queueStaffSync()`.
- [ ] **Step 4: 시험 통과** — `-k "daily_staff"` 전부 통과, 이어서 `-k "daily or today"`(개수 먼저 — 11-30 에 118개 · 538초, 10분 넘으면 둘로 나눠).
- [ ] **Step 5: 보호 줄이 무는지 한 번** — 통과한 뒤 `syncStaff` 의 '연기 · 취소 줄 넘어감' 한 줄과 '같으면 넘어감' 한 줄을 차례로 꺼서(한 줄만 맞는지 센 뒤 바꾸고, 원본은 복사해 두었다가 되돌리고 diff 로 같은지 확인)
  5번 · 6번 시험이 **보호 줄에서** 빨간지 본다. 되돌린 뒤 그 둘 다시 통과. 결과(어느 줄에서 빨갰나)를 보고에 적는다.
- [ ] **Step 6: 캐시 번호** — `daily-schedule.html` 은 html 이라 번호 없음. Task 1 의 `staff-car.js?v=1` 은 새 파일이라 그대로. `git diff --name-only -- js/ css/` 로 빠진 것 없는지.

### Task 4: 사무실 쪽 확인 · 전체 시험 · 올리기 전 여쭘

**Files:**
- Test: `tools/sije_web/tests/test_pdf_sync.py`(있으면 그 파일, 없으면 `pdf_sync` 시험이 있는 파일) — `test_folder_keeps_confirmed_when_printed_equals_updated`

- [ ] **Step 1: 파이썬 시험** — `printedAt == updatedAt`(같은 `datetime`) 인 확정 → `folder == '확정'`, 1 마이크로초 늦은 `updatedAt` → `'확정 (인쇄 전)'`. 돌려서 통과(코드는 안 고침 — 지금 동작을 붙잡는 시험).
- [ ] **Step 2: 전체 시험 한 번** — `python -X utf8 -m pytest tools/sije_web/tests -q -rf`(15분쯤) + JS 전체. 기준과 비교: 늘어난 시험 수, 실패 0. #118 의 약한 신호 시험이 혼자 실패하면 그 기록 규칙대로(판정 보류, 이름 적기).
- [ ] **Step 3: 화면 확인** — `python -X utf8 서류최종점검.py --width 320 daily-schedule.html` (서류 시험이 다 끝난 뒤). 넘침 0 · 오류 없음. 사진 카드에 새로 보이는 것 없음.
- [ ] **Step 4: 사장님께 여쭘 (메인 — 도우미 아님)** — 이 기능은 올라가는 순간 사장님이 평소처럼 일정표를 고치실 때 실제 내역서에 씁니다. 답을 끝내면 자동 저장이 올리므로,
  **답을 끝내기 전에** 시험 결과(수)와 함께 "올릴까요?" 를 묻는다. 아니면 바뀐 파일을 저장소 밖으로 옮겨 둔다.
- [ ] **Step 5: (자동 저장으로 올라간 뒤)** 배포 확인 — `daily-schedule.html` 에 `staff-car.js?v=1`, `doc-page.js?v=21` 이 서버에 있는지 `curl` 로(스킬 4절).
- [ ] **Step 6: 첫 실제 사용 뒤** — 사장님이 일정표에서 담당을 적으신 뒤 5분쯤 지나: 그 행사 내역서 담당 칸 · 담당자 링크 · 휴대폰용 PDF 에 이름, `확정 (인쇄 전)` 폴더 개수가 늘지 않았는지(전후 개수).

### Task 5: 빈틈 둘 막기 (12-03 사무실 — 사장님 결정 "두 빈틈 고친 뒤 올리기", ②는 "장소 칸을 고치면 끊기")

Task 1 ~ 4 Step 3 끝난 뒤 검토에서 나온 빈틈(관리자 보고 5칸 2 · 3번). 올리기(Task 4 Step 4)는 이 과제가 끝난 뒤.

**Files:** `daily-schedule.html`, `js/docs/doc-page.js`(목록 단추에 '떠나기 전' 차례 하나 — 캐시 `doc-page.js?v=21` → `22`, 부르는 html 전부), `tools/sije_web/tests/test_doc_pages.py`

- 빈틈 ① — 담당 칸에 이름을 치고 바로(2초 안) '목록' 을 누르면 지금은 안 적힌다(포커스가 칸에 있는 동안 건너뛰고, 칸을 떠나면 2초 뒤라 그 사이 페이지가 넘어감).
  - '목록' 을 누르면 기다리던 담당 적기를 **바로** 하고, 일정표 저장과 함께 기다린 뒤 넘어간다. 끊긴 곳에서는 지금처럼 오래 붙잡지 않는다(일정표 저장과 같은 `atMost` 한도).
  - 일정표를 **열 때**(주인 · 서류가 그려진 뒤) 한 번 `syncStaff` — 창을 닫아 못 적은 것을 다음에 열 때 적는다(칸을 고치지 않아도).
  - 시험: `test_daily_staff_list_button_right_after_typing`(이름을 치고 기다리지 않고 '목록' → 그 행사 `staffCar` 가 새 값) ·
    `test_daily_staff_written_on_reopen`(쓰기가 안 된 채 떠난 일정표 — 예: 가짜 `writeStaffCar` 로 막고 떠남 — 를 다시 열면 칸을 안 고쳐도 적힘) ·
    `test_daily_staff_list_button_not_stuck`(`writeStaffCar` 가 끝나지 않는 가짜일 때도 '목록' 이 한도 안에 넘어감).
- 빈틈 ② — 불러온 줄을 덮어써서 다른 일로 쓰면 원래 행사 내역서에 적힌다.
  - 불러온 줄(`data-ev`)의 **장소 칸(`data-f="place"`) 글자를 고치면** 그 자리에서 이음을 뗀다(`input`). 장소 오타만 고쳐도 끊긴다 — 사장님이 고르신 안전한 쪽.
  - 시험: `test_daily_staff_place_edit_unlinks` — 불러온 줄의 장소를 고치고 담당도 고침 → 그 행사 `updatedAt` 그대로(대조 줄은 적힘, '안 적힘' 시험 규칙대로).
- 빨간 실행에서 '안 적힘' 시험이 대조 줄 기다리기에서 빨간지, 초록 뒤 새 보호 줄(장소 고치면 끊기)을 한 번 꺼서 보호 assert 에서 빨간지(#169).
- 시험 범위: 새 시험 + `-k "daily_staff"` → `doc-page.js` 를 고쳤으므로 `test_doc_pages.py` 파일 전체 + `test_selector_trap.py` + JS 전체. 429 규칙 그대로.
- 화면: `서류최종점검.py --width 320 daily-schedule.html` 한 번(서류 시험이 다 끝난 뒤).

## 보조 규칙 점검 (superpowers-extras 2절)

- 앞 단계 최종 검토 수정 옮겨 적기: 11-30 계획의 기록 #157 · #159 · #161 · #169 → Global Constraints(캐시 목록 grep) · Task 1(지우기와 부르는 곳 같은 과제) · Task 3 Step 2 · 5(보호 줄) · '안 적힘' 시험마다 대조 줄.
- 늘 켜져 도는 프로그램: 고치지 않음 → 다시 켜기 해당 없음.
- 설계 추정값과 잰 값: 6절 추정 "담당을 내역서에 다시 안 적으심" → 잰 값 확정 119건 중 4건(위 '확인한 숫자'). 완료 보고에 Task 4 Step 6 의 전후 개수를 나란히.
- 새로 만든 것에 시험이 닿는 길: 새 함수는 `window.FoodbellDoc` 으로 화면이 부르고, 서류 시험은 그 화면을 연다 — 같은 실행 안 '새 도우미 · 훅' 없음.
- 도우미가 못 읽는 스킬 사실: 캐시 번호 규칙 · 서류 시험 돌리기 규칙(동시 금지 · 429 · `-k` 경로 낱말 금지)을 Global Constraints 와 Step 에 옮겨 적음.
- 자동 저장 저장소: Task 4 Step 5 에 '(자동 저장으로 올라간 뒤)'.
