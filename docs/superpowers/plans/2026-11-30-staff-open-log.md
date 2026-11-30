# 직원 '열어본 기록' 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> 이 저장소에서는 관리자(`.claude/agents/foodbell-manager.md`)가 일꾼에게 나눠 맡긴다(CLAUDE.md 작업 규칙 6).

**Goal:** 직원이 '푸드벨 일정'(today.html)을 열기만 해도 기록이 남고, 사장님 일정표 화면에 직원마다 한 줄(확인 · 열어 봄 · 고친 뒤 안 봄 · 아직)로 보인다.

**Architecture:** 직원 화면이 `share/{암호}/opens/{일정표id~휴대폰표}` 에 서버 시각을 덮어쓴다(로그인 없음, 보안 규칙으로 좁힘). 사장님 화면은 `watchConfirm` 이 확인 기록과 함께 그 일정표의 열어본 기록을 바로 읽고, 판정은 `js/docs/confirm.js` 의 순수 함수가 한다. 지난 기록은 지금 확인 기록처럼 게시판에서 일정표가 빠질 때 지운다.

**Tech Stack:** 정적 HTML/JS(ES 모듈, 빌드 없음), Firestore(웹 SDK · 보안 규칙), pytest + Playwright, `node --test`.

**Spec:** `docs/superpowers/specs/2026-11-30-staff-open-log-design.md` — 실행하는 쪽은 설계서도 끝까지 읽는다.

## Global Constraints

- 기록 문서: 경로 `share/{key}/opens/{sid}~{dev}`, 칸은 정확히 `sid` · `dev` · `name` · `at` 넷. `at` = `serverTimestamp()` 만.
- `dev` = 브라우저마다 무작위 글자, 정규식 `^[A-Za-z0-9_-]{8,40}$`, `localStorage` 키 `foodbell-today-dev`.
- `name` = `localStorage` 의 `foodbell-today-name` 이 그 일정표 `names` 에 있으면 그 이름, 아니면 `''`.
- 사장님 브라우저 표시 = `localStorage` 키 `foodbell-owner-device`, 값 `'1'`. 있으면 직원 화면은 아무것도 안 쓴다.
- 같은 화면(페이지 한 번 연 동안) · 같은 일정표는 **60초에 한 번까지**(`OPEN_GAP_MS = 60_000`). 이름 단추를 누를 때는 제한 없이 바로.
- 화면이 숨겨져 있으면(`document.visibilityState !== 'visible'`) 안 쓴다. 그 일정표에 `names` 가 없거나 비었으면 안 쓴다.
- 직원 화면에는 **새 글자 · 알림을 하나도 더하지 않는다**(사장님 결정). 못 쓰면 `console.warn` 만.
- 사장님 화면 글자(설계서 4절 그대로): `확인 19:12` · `열어 봄 20:10 · 이름 안 누름` · `고친 뒤 안 봄 (19:05 확인 · 22:30 고침)`(확인이 없으면 `(20:10 열어 봄 · 22:30 고침)`) · `아직` ·
  맨 끝 `이름 모르는 휴대폰 N대 · 21:05 열어 봄` · 요약 `직원 확인 3/7 · 열어 봄 1 · 아직 3`(0 인 묶음은 뺌, `직원 확인 n/m` 은 늘). 시각은 `HH:MM`.
- 사장님 화면 기록 칸은 주인만 · 사진 · 인쇄 · 복사 글 · 저장 HTML 에 없다(지금 `.day-confirm` 과 같음). 320 · 360 · 390 폭 넘침 0, 글자 14px 이상, 색은 그 파일 `--ink` · `--gold-deep` · `--seal`.
- `firestore.rules` 는 **메인이 이미 고쳐 시험 프로젝트에 올렸다(Task 1)** — 관리자 · 일꾼은 규칙 파일을 고치지도 올리지도 않는다. 실제 프로젝트 올리기도 메인.
- 하지 말 것(메인이 한다): `firestore.rules` · `CLAUDE.md` · `.claude/` 고치기, 실제 규칙 올리기, n8n, 배포 확인, 커밋(자동 저장).
- 시험 프로젝트 하루 한도(429): 첫 `Quota exceeded` · `RESOURCE_EXHAUSTED` · `429` 에서 시험 프로젝트를 쓰는 실행을 다 멈추고 '판정 보류' 로 보고(foodbell-site-dev 2절).
- 시험 명령: 파이썬 `python -X utf8 -m pytest <파일> -q -rf`, JS `node --test tools/sije_web/js-tests/*.test.mjs`. 동시에 두 묶음 돌리지 않는다.

## Review Focus

1. **게시판에 아직 없는 일정표**(사장님이 막 만들고 안 올림) — 직원 화면은 그 일정표를 못 그리므로 안 씀. 규칙이 거절해도 `pageerror` 없음. → Task 3 시험 `test_today_open_skips_no_names` 에 같이.
2. **오프라인으로 연 직원 화면** — 쓰기가 기기에 남았다가 연결되면 올라감, 화면 오류 없음. → 이미 있는 `test_today_offline_shows_last` 가 `pageerror` 0 으로 통과해야 함(Task 3 끝 실행).
3. **담당을 바꿔 목록에서 빠진 이름** — 그 이름의 열어본 기록은 사장님 화면에서 무시(이름 모르는 휴대폰으로도 안 셈). → Task 2 시험 `staffView ignores names not in list`.
4. **열어본 기록만 못 읽음**(실제 규칙이 늦게 올라간 경우) — 사장님 화면이 조용히 비지 않고 `직원 확인 기록을 읽지 못했습니다 (permission-denied)` 한 줄. → Task 4 시험 `test_daily_confirm_read_error_shows_line` 에 opens 거절 경우 더함.
5. **같은 휴대폰에서 '다른 이름'** — 그 일정표의 열어본 기록 이름도 새 이름으로 바로 바뀜. → Task 3 시험 `test_today_press_names_open_record`.

---

### Task 1 (메인 — 끝냄): 보안 규칙 + 규칙 시험

**Files:** Modify `firestore.rules`(설계서 5절 블록, marks 바로 아래) · Test `tools/sije_web/tests/test_rules_live.py`

- [x] 규칙 시험: 로그인 없이 `''` · 목록 이름 쓰기 됨, 덮어쓰기 됨, 막힘 7가지(목록 밖 이름 · 칸 더함 · 휴대폰 시각 · 문서 이름 다름 · 없는 게시판 · 게시판에 없는 일정표 · dev 모양 틀림), 로그인 없이 읽기 · 지우기 막힘, 사장님 읽기 · 지우기 됨.
- [x] `npx firebase-tools@15.34.0 deploy --only firestore:rules --project test` → 1분 뒤 규칙 시험 통과. (결과는 메인 보고에)

### Task 2: 판정 함수 (`js/docs/confirm.js`)

**Files:** Modify `js/docs/confirm.js` · Test `tools/sije_web/js-tests/confirm.test.mjs`

**Interfaces — Produces** (모두 순수 함수, 시각은 ms 숫자 또는 null):
- `staffView(entry, marks, opens)` — `entry = { at, names }`, `marks = [{ name, at }]`, `opens = [{ dev, name, at }]` →
  `{ rows: [{ name, kind, at, markAt, openAt }], unknown: { count, at } }`. `rows` 는 `names` 순서. `kind` ∈ `'done' | 'open' | 'stale' | 'waiting'`.
  판정(고친 시각 `E = entry.at`, `E` 가 null 이면 '고친 뒤' 조건은 늘 참): 확인 `at` ≥ E → done(at=확인 시각) · 아니고 그 이름 열어본 기록 중 가장 늦은 시각 ≥ E → open(at=그 시각) ·
  아니고 확인이나 열어본 기록이 있음 → stale(markAt · openAt) · 아니면 waiting. 확인 `at` 이 null(보내는 중)이면 확인 없음으로 친다.
  `unknown` = `name === ''` 인 열어본 기록의 서로 다른 `dev` 수와 가장 늦은 시각(없으면 `{ count: 0, at: null }`). 목록에 없는 이름의 기록은 어디에도 안 셈.
- `staffSummary(view)` → `'직원 확인 3/7 · 열어 봄 1 · 아직 3'` (아직 = stale + waiting, 0 인 묶음 뺌), 줄이 없으면 `''`.
- `staffRowText(row, hhmm, edited)` → Global Constraints 의 글자. `edited` = 고친 시각(ms).
- `unknownText(unknown, hhmm)` → `'이름 모르는 휴대폰 2대 · 21:05 열어 봄'`, count 0 이면 `''`.
- `confirmLine` 은 지운다(이 기능 뒤로 쓰는 곳 없음 — `git grep confirmLine` 0 확인). `staffNames` · `confirmState` 는 그대로(today.html 이 씀).
- 머리 주석의 '밤 9시' → '밤 8시', n8n 이 같은 규칙을 옮겨 적는다는 줄에 열어본 기록도.

- [ ] Step 1: 시험 먼저 — `staffView` 네 가지 kind 각각, 경계(시각 = E 이면 done/open), E null, 같은 이름 두 휴대폰 → 늦은 시각, 확인 at null → 확인 없음, `staffView ignores names not in list`(목록 밖 이름의 확인 · 열어본 기록 → rows 에도 unknown 에도 없음), unknown 의 같은 dev 두 번 = 1대; `staffSummary` 0 빼기 · 빈 목록 `''`; `staffRowText` 다섯 글자(설계서 예 그대로); `unknownText` 0 → `''`.
- [ ] Step 2: `node --test tools/sije_web/js-tests/confirm.test.mjs` → 새 시험 FAIL.
- [ ] Step 3: 구현.
- [ ] Step 4: JS 시험 전체 통과.

### Task 3: 직원 화면이 기록 남기기 (`js/sije/share-store.js` · `today.html`)

**Files:** Modify `js/sije/share-store.js`, `today.html` · Test `tools/sije_web/tests/test_today_page.py`

**Interfaces:**
- Produces: `markOpen(key, sid, dev, name)` in `share-store.js` — `confirmMark` 옆, `setDoc(doc(db,'share',key,'opens',`${sid}~${dev}`), { sid, dev, name, at: serverTimestamp() })` 를 돌려준다.
- today.html: 휴대폰표 `dev`(처음 한 번 만들어 `foodbell-today-dev` 에), `noteOpen(force = false)` — Global Constraints 의 조건을 모두 보고 `markOpen` 을 부른다.
  부르는 곳: `render()` 끝, `visibilitychange` 가 `visible` 일 때, `press(name)` 에서 `myName` 을 바꾼 뒤 `noteOpen(true)`.

- [ ] Step 1: 시험 먼저(시험 프로젝트 게시판 · `opens` 고정물은 `marks` 처럼 앞뒤로 비움, `wait_open(opens, sid, dev)` 도우미):
  - `test_today_open_records_device` — `named()` 게시판을 열면 `docA~{dev}` 한 장, 칸 `{sid, dev, name, at}`, `name == ''`, `dev` 가 `localStorage` 값과 같고 정규식에 맞음.
  - `test_today_open_uses_remembered_name` — `foodbell-today-name='가짜둘'` 로 열면 `name == '가짜둘'`, 목록 밖 이름(`'가짜셋'`)이면 `''`.
  - `test_today_open_throttled` — 연 뒤 사장님이 게시판을 고쳐(`put` 으로 줄 바꿈) 화면이 다시 그려져도 60초 안에는 `at` 그대로 · 문서 1장.
  - `test_today_open_skips_hidden` — `add_init_script` 로 `visibilityState` 를 `'hidden'` 으로 두면 8초 동안 문서 없음, 그 뒤 `'visible'` + `visibilitychange` 를 보내면 문서 생김(같은 시험 안 대조).
  - `test_today_open_skips_owner_browser` — `foodbell-owner-device='1'` 이면 8초 동안 문서 없음; 같은 시험에서 다른 context(표시 없음)는 문서 생김(대조).
  - `test_today_open_skips_no_names` — `names` 없는 옛 칸 · 빈 `names` 칸을 날짜 단추로 골라도 그 일정표 문서 없음, `pageerror` 0.
  - `test_today_open_follows_day_button` — 날짜 단추로 다른 일정표를 고르면 그 일정표 문서도 생김.
  - `test_today_press_names_open_record` — 이름 없이 연 문서(`''`) → '가짜하나' 누름 → 같은 문서 `name == '가짜하나'` → '다른 이름' 에서 '가짜둘' → `'가짜둘'`.
- [ ] Step 2: 새 시험만 돌려 FAIL 확인.
- [ ] Step 3: 구현. 화면에 보이는 글자 · 모양은 안 바뀐다.
- [ ] Step 4: `test_today_page.py` 전체 + `test_sije_view_page.py` 전체 통과(share-store.js 를 같이 씀).

### Task 4: 사장님 화면 (`js/sije/store.js` · `daily-schedule.html`)

**Files:** Modify `js/sije/store.js`, `daily-schedule.html` · Test `tools/sije_web/tests/test_doc_pages.py`

**Interfaces:**
- Consumes: Task 2 의 `staffView` · `staffSummary` · `staffRowText` · `unknownText`.
- `watchConfirm(id, cb, onError)` — 셋째로 `opens` 중 `sid == id` 를 `onSnapshot` 으로 읽어 `cb({ at, names, marks, opens: [{ dev, name, at }] })`. 셋 다 받은 뒤에만 cb. 어느 것이든 오류면 지금처럼 `onError` 한 번.
- `dropOldMarks(key, keep)` — `marks` 와 `opens` 둘 다 `keep` 에 없는 `sid` 를 지운다(이름은 그대로 둬도 됨).
- daily-schedule.html `drawConfirm()` — `.day-confirm` 자리에 요약 한 줄 + 이름마다 한 줄 + 이름 모르는 휴대폰 줄(그림 ①-B, 설계서 4절). 오류 한 줄은 지금 그대로. serialize 는 지금처럼 비운다.
- `showConfirm(info)` 가 null 이 아닌 것(정보 · 오류)을 받으면 `localStorage.setItem('foodbell-owner-device', '1')`(try/catch).

- [ ] Step 1: 시험 먼저:
  - `test_daily_confirm_line_updates_live` 를 새 모양으로 — 확인 기록 → 그 사람 줄 `확인 HH:MM`, 이름 있는 열어본 기록 → `열어 봄 HH:MM · 이름 안 누름`, `''` 기록 → `이름 모르는 휴대폰 1대 · HH:MM 열어 봄`, 요약 줄, 사장님이 고친 뒤 → `고친 뒤 안 봄 (…)`. 새로 고침 없이.
  - `test_daily_confirm_line_only_on_screen` · `test_daily_confirm_error_line_only_on_screen` — 새 칸도 사진 · 인쇄 · 저장 HTML · 복사 글에 없음.
  - `test_daily_confirm_read_error_shows_line` — opens 읽기만 거절돼도 `직원 확인 기록을 읽지 못했습니다 (permission-denied)`.
  - `test_daily_board_prunes_old_marks` — 지난 칸을 치울 때 그 일정표의 `opens` 도 지워지고 남은 일정표 것은 남음.
  - `test_daily_owner_flag_set_for_owner_only` — 주인으로 열면 `foodbell-owner-device == '1'`, 보기 명단 계정이면 없음(`test_body_role_marks_owner_and_viewer` 의 로그인 방법).
  - `test_daily_confirm_rows_fit_phone` — 이름 7개(세 글자) + 이름 모르는 휴대폰 줄, 320 · 360 · 390 에서 넘침 0, 글자 14px 이상.
- [ ] Step 2: 새 · 바꾼 시험 FAIL 확인.
- [ ] Step 3: 구현.
- [ ] Step 4: `store.js` 는 여러 화면이 같이 쓴다 → `test_doc_pages.py` 전체 + `test_list_page.py` + `test_sheet_page.py` 통과.

### Task 5: 링크 바꾸기 (`tools/sije_web/share_link.py`)

**Files:** Modify `tools/sije_web/share_link.py` · Test `tools/sije_web/tests/test_share_link.py`

- [ ] `new_key` 가 `marks` 처럼 `opens` 도 새 게시판으로 옮기고 옛 것을 지운다. 시험 `test_new_moves_marks_and_removes_old` 에 opens 를 더한다(먼저 FAIL → 통과). 머리 주석 한 줄.

### Task 6: 캐시 번호 · 글 · 전체 확인

**Files:** `today.html` · `sije-view.html` · `daily-schedule.html` · `js/docs/doc-page.js` · `js/sije/list-page.js` · `js/sije/sheet-page.js` · 그 js 를 부르는 html · `tools/sije_web/tests/test_sheet_page.py` · `sw.js` · `js/docs/cards.js` · `tools/sije_web/js-tests/cards.test.mjs` · `docs/클로드-참고.md`

- [ ] 캐시 번호(foodbell-site-dev 1절 · CLAUDE.md): `share-store.js?v=3 → 4`(today.html · sije-view.html 같이), `confirm.js?v=1 → 2`(today.html · daily-schedule.html),
  `store.js?v=6 → 7`(doc-page.js · list-page.js · sheet-page.js · test_sheet_page.py 같이), 그렇게 바뀐 js 를 `?v=` 로 부르는 html 도 한 칸씩(`git grep -n "doc-page.js?v=\|list-page.js?v=\|sheet-page.js?v="`), `sw.js` `CACHE` `foodbell-v43 → v44`.
  `js-tests/doc-page-imports.test.mjs` 통과로 주소가 안 갈렸는지 본다.
- [ ] 주석의 '밤 9시' → '밤 8시'(`js/docs/cards.js` 5줄 · `js-tests/cards.test.mjs` 42줄). 사람에게 보이는 글에는 9시가 없다(`git grep -n "9시"` 로 확인).
- [ ] `docs/클로드-참고.md` 의 today.html 줄 묶음에 11-30 한 덩어리(설계서 경로 · 열어본 기록 · 사장님 표시 · 밤 8시 · 알림 글 안 넣음 · 지난 기록 안 남김), daily-schedule.html 줄에 ①-B 한 줄.
- [ ] 마지막: JS 시험 전체 · `test_rules_live.py` · `test_today_page.py` · `test_doc_pages.py` · `test_sije_view_page.py` · `test_list_page.py` · `test_sheet_page.py` · `test_share_link.py` 를 차례로(동시에 말고), 실패 이름 남김(`-rf`).
- [ ] `git status --porcelain` 에 계획 밖 파일(사진 · `.playwright-mcp/` 등)이 없는지.

### Task 7 (메인): 올리기 · 확인

- [ ] 실제 규칙 올리기 — 사장님 허락을 시험 결과와 함께 받은 뒤 `--project default`. **화면 코드보다 먼저**(설계서 5절). 올리기 전 실제 규칙 = 저장소의 옛 판인지 견줌.
- [ ] 차례 끝 → 자동 저장 → 다음 차례에 서버 대조(`today.html` 에 `share-store.js?v=4`, `daily-schedule.html` 에 `confirm.js?v=2`, `sw.js` v44).
- [ ] 실제 사이트(허락 뒤): 사장님 표시 있는 크롬 → 문서 안 생김, 표시 없는 브라우저 → 사장님 화면에 '이름 모르는 휴대폰 1대'.
- [ ] n8n: 사장님 게시 확인(`n8n export:workflow` 의 `activeVersionId` = 새 판, 시작 20시), `~/.n8n/staff-confirm-alert.json` 을 새 판으로.
- [ ] 진행중.md · 기록장.
