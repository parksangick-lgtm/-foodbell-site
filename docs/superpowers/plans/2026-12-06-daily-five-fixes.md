# 일일 일정표 · 직원 화면 네 가지(①③④⑤) Implementation Plan

> **For agentic workers:** 이 계획은 푸드벨 관리자(`.claude/agents/foodbell-manager.md`)가 일꾼에게 나눠 실행한다(사장님 12-06 "관리자를 불러서 해줘").
> Steps use checkbox (`- [ ]`) syntax for tracking. 커밋 단계는 없다 — 답이 끝날 때 자동 저장이 올린다(직접 `git commit` · `push` 하지 않는다).

**Goal:** 사장님 일정표 화면에 줄 단추 '더보기'(①)와 보낸 뒤 고친 줄 표시(⑤)를, 직원 화면에 아래쪽 이름 확인 칸(③)과 '내 일만' 보기(④)를 넣는다.

**Architecture:** 두 화면 파일 안의 글(html · css · js)만 고친다 — `daily-schedule.html`(①⑤) · `today.html`(③④). 바깥 js · css · 저장소 · 보안 규칙은 안 건드린다.
②(같은 날짜는 한 장만)는 **이번에 만들지 않는다**(설계서 10-1절). 집 PC 라 서류 시험(pytest)을 못 돌린다 — 확인은 가짜 저장소를 끼운 실제 화면 돌려 보기 + JS 시험.

**Tech Stack:** 빌드 없는 HTML/CSS/JS(ES module) · Playwright(파이썬) · node 시험.

**Spec:** `docs/superpowers/specs/2026-12-06-daily-five-fixes-design.md` — 실행하는 쪽은 이 계획과 설계서를 둘 다 읽는다. 그림(바뀔 모양): `%TEMP%\foodbell-mock\20261206-040029\`(`d1b-더보기-단추.png` · `d5-고친줄표시-보기-한화면.png` · `t3-이름단추-아래에도.png` · `t4-내일만보기.png`) — 먼저 본다.

## Global Constraints

- **이 PC(집, `방학동집박상익`)에는 시험 열쇠가 없다** — `python -m pytest tools/sije_web/tests`(서류 시험) · `휴대폰캡처.py` · `서류최종점검.py` 를 **돌리지 않는다**(로그인에서 멈춘다).
  여기서 돌리는 것은 넷뿐: ① JS 시험 `node --test tools/sije_web/js-tests/*.test.mjs` ② `python -X utf8 -m pytest tools/sije_web/tests/test_selector_trap.py -q`(파일만 읽는다)
  ③ 고친 시험 파일 `python -X utf8 -m py_compile <파일>` ④ 아래 '돌려 보기'(가짜 저장소).
- **돌려 보기 = 고치지 않은 실제 화면 + 가짜 저장소 부품**. 미리보기 서버는 `http://127.0.0.1:8123/`(이미 켜져 있음 — 확인함: `curl` 200, 12-06 05시).
  본보기(읽고 베껴 쓴다, 고치지 않는다): `C:/dev/vibe-study/skill-observations/evidence/2026-12-06-daily-five-mock/`(`mock_daily.py` 의 `open_doc` · `FILL`, `mock_today.py`, `fake_share.js`)
  와 `…/evidence/2026-11-28-fake-store-harness/fake_store.js`(확인함 — 이 파일에 `writeStaffCar` 가 없어 `export function writeStaffCar() { return Promise.resolve(); }` 한 줄을 덧붙여야 화면이 실린다).
  `browser.new_context(service_workers='block', is_mobile=True, has_touch=True)` · 127.0.0.1 밖 요청은 끊는다 · 폭은 320 · 360 · 390, 되읽은 `clientWidth` 를 찍는다.
  스크롤은 `behavior:'instant'`. 스크립트 · 사진은 **저장소 밖** `%TEMP%\foodbell-check\<날짜-시각>\` 에 둔다(작업 폴더에 두면 사이트에 공개된다).
- 가짜 자료에 손님 이름 · 번호를 쓰지 않는다(가짜김 · 가짜동 1 · 010-0000-0001).
- 화면 글 · 주석 · 보고는 한국어. 이모지 · 특수문자 아이콘 금지. 색 · 크기는 그 파일에 이미 있는 값에서. 누르는 자리 44px 이상, 글자 14px 이상.
- 새 글 상자 · 새 단추에는 `word-break:keep-all`(+ 필요하면 `overflow-wrap:anywhere`) — 숫자 검사는 낱말 중간 끊김을 못 본다, **320 사진을 눈으로 본다**(기록장 #158).
- `display:flex` · `grid` 를 준 요소를 `hidden` 속성으로 숨기려면 `[hidden]{display:none}` 규칙을 같이 넣는다(안 그러면 안 숨는다).
- 바깥 js · css 를 고치지 않으므로 캐시 번호(`?v=`)는 그대로다. `today.html` 이 `staffNames` 를 더 불러오지만 `confirm.js?v=2` 에 이미 있는 이름이다
  (확인함 — `staffNames` 는 11-05 커밋 d927b94 부터, `?v=2` 는 11-30 부터). **주소를 바꾸지 않는다.**
- 기존 시험 파일은 **'더보기' 를 먼저 열게 하는 것과 새 시험 더하기만** 고친다. 못 돌려 본 시험이라는 것을 보고서에 적는다.
- `CLAUDE.md` · `.claude/` · 훅 · 도우미 설명서는 **메인이 한다 — 하지 말 것**(이번에는 고칠 것이 없다).

## Review Focus

설계서가 말하지만 놓치기 쉬운 다섯 — 줄마다 아래 과제의 돌려 보기에 확인을 넣었다.

1. **`rowsData()` 가 내는 줄의 모양(칸 이름 · 순서 · 값)이 한 글자도 안 바뀐다** — 바뀌면 게시판 한 장이 '달라짐' 으로 읽혀 모든 일정표의 고친 시각이 새로 찍히고 직원 확인이 전부 낡는다 → 과제 2 돌려 보기 ㉮.
2. **이 기능 전에 보낸 옛 일정표(보낸 횟수 1 이상 · `data-sent` 없음)에는 표시가 하나도 없다** — 줄마다 '새 일' 이 붙으면 안 된다 → 과제 2 ㉰.
3. **표시 글자가 저장 HTML · 인쇄에 안 들어간다** — 화면에 표시가 보이는 바로 그때 저장된 글에는 없어야 한다(같은 실행에서 양쪽을 본다) → 과제 2 ㉱.
4. **'내 일만' 으로 보는 중에 사장님이 고치면** '전체' 로 돌아가고 단추가 숨으며, '바뀜' 이 맞는 카드에 붙는다(숨긴 카드 때문에 줄이 밀리지 않는다) → 과제 3 ㉲.
5. **이름이 다른 이름에 들어 있을 때**(가짜김 · 가짜김수) '내 일만' 이 글자 포함이 아니라 `staffNames` 로 나눈 이름으로 맞춘다 → 과제 3 ㉯.

---

### Task 1: ① 줄 단추를 '더보기' 하나로 — `daily-schedule.html`

**Files:**
- Modify: `daily-schedule.html` — css 156 · 353줄 근처, `addControls()`(736줄~), 눌림 처리(925줄~ `sheet.addEventListener('click'`)
- Modify: `tools/sije_web/tests/test_doc_pages.py` — 도우미 하나 더하고 줄 단추를 누르는 곳에서 부르기, 새 시험 하나
- 돌려 보기: `%TEMP%\foodbell-check\…\check_daily.py`(새로, 저장소 밖)

**Interfaces:**
- Produces: `.rowctl` 맨 앞 자식 `button.btn-mini.btn-more`(글자 `더보기` ↔ `단추 닫기`, `aria-expanded="false"|"true"`), 열림 표시 = `.rowctl.open`.
  시험 도우미 `open_more(page)`(아래). 과제 2 의 돌려 보기가 줄 단추를 누를 때 이 단추를 먼저 누른다.

- [ ] **Step 1: 돌려 보기를 먼저 쓴다(빨간 것 확인)** — `check_daily.py`: 가짜 저장소로 새 일정표를 열고 [편집] → 줄 3개를 채운다(`mock_daily.py` 의 `open_doc` · `FILL` 그대로). 확인:
  - ㉮ 줄마다 `.rowctl` 안에 **보이는** 단추가 `더보기` 하나뿐(3줄 → 보이는 단추 3개, 글자 전부 `더보기`, `aria-expanded="false"`).
  - ㉯ 1번 줄 `더보기` 를 누르면 그 줄에 위로 · 아래로 · 연기 · 취소 · 문자 붙여넣기 · 줄 삭제가 보이고 글자가 `단추 닫기` · `aria-expanded="true"`. 2 · 3번 줄은 그대로 닫힘.
  - ㉰ 열린 채 [아래로] 를 누르면 줄이 옮겨지고 **그 줄은 열린 채**다. [연기] 를 누르면 번호 아래 `연기` 표시. [줄 삭제] 는 묻는다(dialog 를 dismiss → 줄 수 그대로, accept → 하나 줄어듦).
  - ㉱ `더보기` 를 눌렀을 때 저장이 안 일어난다 — 가짜 저장소의 저장 횟수(가짜 `saveDoc` 에 세는 줄을 덧붙인다)가 누르기 전후 같다. **대조**: 같은 실행에서 [연기] 를 누르면 횟수가 는다.
  - ㉲ [줄 추가] 로 생긴 줄은 닫혀 있고, 열어 둔 줄은 그대로 열려 있다. [편집 완료] → 다시 [편집] 하면 전부 닫혀 있다.
  - ㉳ 폭 320 · 360 · 390 마다: `clientWidth` 되읽기, `.sheet *` 중 오른쪽 넘친 요소 수(고치기 전 기준: 표 머리 `tr` · `th` 2개가 원래 넘침으로 잡힌다 — **고치기 전 수와 같아야** 한다, 기준을 같은 스크립트로 먼저 잰다),
    `더보기` · `단추 닫기` 단추 높이 · 폭 ≥ 44, 글자 크기 ≥ 14, 화면 오류(pageerror) 0. 넓은 폭 1280 에서도 `더보기` 높이 ≥ 44.
  - 사진: 320 에서 닫힌 줄 · 열린 줄이 보이게 한 장씩.
- [ ] **Step 2: 고치기 전에 돌려 ㉮가 빨간지 본다** — 기대: 보이는 단추가 줄마다 6개(더보기 0개)라 ㉮ 실패. ㉳의 '원래 넘침 수' 를 적어 둔다.
- [ ] **Step 3: 고친다**
  - `addControls()`: `box` 맨 앞에 `button.btn-mini.btn-more`(`type="button"`, 글자 `더보기`, `aria-expanded="false"`)를 넣는다. 다른 단추의 순서 · class 는 그대로.
  - css: `.rowctl:not(.open) > .btn-mini:not(.btn-more){display:none}`. 353줄 규칙(`.rowctl .btn-move, .staff-pick .btn-name{min-height:44px; min-width:44px}`)에 `.rowctl .btn-more` 를 더한다. 단추 글에 `word-break:keep-all`.
  - 눌림 처리: `btn-open` 가지 옆에 `btn-more` 가지 — `.rowctl` 의 `open` 을 뒤집고 `aria-expanded` · 글자를 맞춘 뒤 **`return`**(아래 `moveState(); recalc(); save();` 에 닿지 않게).
  - `serialize()` · `removeControls()` · 인쇄 규칙은 `.rowctl` 을 통째로 다루므로 그대로 둔다.
- [ ] **Step 4: 돌려 보기 전부 초록** — ㉮~㉳, 사진 두 장을 **열어 본다**(낱말 중간 끊김 · 단추가 카드 밖으로 나가는지).
- [ ] **Step 5: 기존 시험을 '더보기' 에 맞춘다(못 돌림 — 글로만)** — `test_doc_pages.py` 에:
  ```python
  def open_more(page):
      """일정표 편집 중 줄 단추는 '더보기' 뒤에 있다(2026-12-06). 닫힌 것을 모두 연다 — 다른 서류에는 없어 아무 일도 안 한다."""
      page.evaluate("() => document.querySelectorAll('.rowctl:not(.open) .btn-more').forEach((b) => b.click())")
  ```
  `mark()` · `move()` 도우미 첫 줄, 그리고 일정표의 줄 단추를 바로 누르거나 크기 · 보임을 재는 곳 앞에서 부른다
  (`grep -n "btn-del\|btn-move\|btn-state\|btn-paste\|btn-contacts" tools/sije_web/tests/test_doc_pages.py` 로 찾는다 — 12-06 기준 374 · 1006 · 1226 · 2042 · 2645~2650 · 2783 · 3049 · 3622줄 근처.
  671줄은 시제견적서라 그대로. 줄을 더한 뒤에 누르는 곳은 더한 뒤에 다시 부른다). 단추가 **없어야** 한다는 확인(2035 · 2049 · 2798~2810줄)은 그대로 맞는지 읽어 본다.
  새 시험 `test_daily_row_buttons_behind_more(pc, …)` — 같은 파일의 일정표 시험 하나(예 `test_daily_row_state_marks_row_and_leaves_total`)의 여는 법을 따라 Step 1 의 ㉮㉯㉲를 옮긴다.
- [ ] **Step 6:** `python -X utf8 -m py_compile tools/sije_web/tests/test_doc_pages.py` · `python -X utf8 -m pytest tools/sije_web/tests/test_selector_trap.py -q`(통과) · JS 시험(통과 수를 적는다).

### Task 2: ⑤ 보낸 뒤 고친 줄에 '바뀜' · '새 일' — `daily-schedule.html` (Task 1 뒤에, 같은 담당)

**Files:**
- Modify: `daily-schedule.html` — css 344줄 근처(`.state` 옆), `recalc()`(596줄~), `rowsData()`(669줄~), `serialize()`(715줄~), 보내기의 `bump`(1462줄)
- Modify: `tools/sije_web/tests/test_doc_pages.py` — 새 시험 하나
- 돌려 보기: 같은 `check_daily.py` 에 더한다

**Interfaces:**
- Consumes: Task 1 의 `button.btn-more`(줄 단추를 누르기 전에 연다).
- Produces(화면 안에서만 쓰는 이름):
  - `rowOut(tr, i)` → 지금 `rowsData()` 가 줄마다 만드는 객체 **그대로**(칸 이름 · 순서 · 값 같게 — `no: i + 1` … `state`). `rowsData()` 는 `filled(tr)` 인 줄에 이것을 쓴다.
  - `sentSig(tr, i)` → `JSON.stringify(rowOut(tr, i))` 의 짧은 해시 글자(32비트 해시를 36진수로 — 암호용이 아니다).
  - `stampSent()` → 채운 줄마다 `tr.dataset.sent = sentSig(tr, i)`, 빈 줄은 `delete tr.dataset.sent`.
  - 표시 = 번호 칸(`[data-k="no"]`) 안 `span.chg`, 글자 `바뀜` 또는 `새 일`(직원 화면과 같은 말).

- [ ] **Step 1: 돌려 보기를 먼저 쓴다** — 보내기는 진짜 [직원에게 보내기] 단추로 한다: `add_init_script` 로 `navigator.canShare = () => true; navigator.share = () => Promise.resolve();` 와
  `window.html2canvas = () => Promise.resolve(Object.assign(document.createElement('canvas'), { width: 4, height: 4 }))` 를 넣는다(바깥 요청을 끊어 CDN 것이 덮지 않게). 누른 뒤 보낸 횟수 칸(`[data-k="sent"]`)이 1 이 될 때까지 기다린다.
  - ㉮ **`rowsData()` 모양 그대로**: 고치기 **전에** 3줄을 채우고 `JSON.stringify(window.FoodbellDoc.rowsData())` 를 파일로 떠 둔다 → 고친 뒤 같은 입력으로 뜬 글과 **글자까지 같다**.
  - ㉯ 보내기 전: `.chg` 0개. 보낸 직후: 채운 줄마다 `data-sent` 가 있고 `.chg` 0개.
  - ㉰ **옛 일정표 흉내**: 보낸 뒤 모든 `tr.item` 의 `data-sent` 를 지우고 `recalc()` 가 다시 돌게(아무 칸에 `input`) → `.chg` 0개. (대조: ㉱에서 같은 화면이 표시를 그릴 수 있음을 본다.)
  - ㉱ 다시 보낸 뒤: 1번 줄 장소 칸을 고친다 → 1번에만 `바뀜`. [줄 추가] 로 새 줄을 채운다 → 그 줄에 `새 일`. 3번 줄 [연기] → 3번에 `연기` 와 `바뀜` 둘 다.
    **그 순간** 저장된 글(가짜 저장소가 마지막으로 받은 html)에는 `chg` 글자가 없고 `data-sent` 는 있다. `rowsData()` 의 줄에는 표시 글자가 없다.
  - ㉲ 1번 줄을 원래 글자로 되돌리면 `바뀜` 이 사라진다. [위로] · [아래로] 로 두 줄을 바꾸면 두 줄 다 `바뀜`(번호가 바뀜 — 설계서 4절 ⑤).
  - ㉳ 보낸 뒤 칸을 다 비운 줄에는 표시가 없다.
  - ㉴ 다시 [직원에게 보내기] → `.chg` 0개.
  - ㉵ [편집 완료] 한 보기 화면에서도 ㉱의 표시가 보인다. 인쇄 흉내(`page.emulate_media(media='print')`)에서 `.chg` 가 안 보인다(`display:none`), `.state` 는 보인다(대조).
  - ㉶ 320 · 360 · 390: `clientWidth`, 넘친 요소 수가 Task 1 의 기준과 같음, `.chg` 글자 크기 ≥ 14, pageerror 0. 320 사진(표시가 붙은 줄이 보이게) — **눈으로**: `새 일` 이 옆 칸 글자를 덮지 않는지.
- [ ] **Step 2: 고치기 전에 돌려 빨간 줄을 본다** — 기대: ㉯의 `data-sent` 없음 · ㉱의 `바뀜` 없음으로 실패. ㉮의 '고치기 전 글' 은 이때 떠 둔다.
- [ ] **Step 3: 고친다**
  - `rowsData()` 의 줄 만들기를 `rowOut(tr, i)` 로 빼고 `rowsData()` 가 쓴다(값 · 순서 그대로). `recalc()` 가 `rowsData()` 를 부르지 않게 — 반대로는 이미 부른다.
  - `recalc()`: 줄마다 **금액 글자를 쓴 뒤**(줄 처리의 끝)에 표시를 그린다 — 조건: `sentCount() > 0` 이고 `data-sent` 가 한 줄에라도 있고 `filled(tr)` 일 때,
    `data-sent` 가 없으면 `새 일`, 있고 `sentSig(tr, i)` 와 다르면 `바뀜`. 번호 칸에 `연기` · `취소` 표시 **뒤에** 붙인다(번호 칸 글자는 줄 처리 첫머리에서 다시 쓰이므로 옛 표시는 저절로 지워진다).
  - `bump`: `() => { stampSent(); setSent(sentCount() + 1); recalc(); }` — 표시해 둔 뒤 저장 한 번(`setSent` 안의 `save()`), 화면의 표시를 바로 지운다. '파일로 저장' 에는 넣지 않는다.
  - `serialize()`: 사본에서 `.chg` 를 뗀다(첫 줄의 지우는 목록에 더한다).
  - css: `table.stmt.day-table td.c .chg` — `.state` 와 같은 자리 · 크기에 **테두리만**(테두리 · 글자 `var(--seal)`, 바탕 `var(--paper)`), 14px 이상, `white-space:nowrap`. `@media print` 에서 `display:none !important`.
- [ ] **Step 4: 돌려 보기 전부 초록**, 320 사진을 열어 본다.
- [ ] **Step 5: 새 시험(못 돌림 — 글로만)** `test_daily_marks_rows_changed_since_send` — 같은 파일에서 보내기를 누르는 기존 시험의 방법을 찾아 따라 쓰고(`grep -n "btn-send" tools/sije_web/tests/test_doc_pages.py`), ㉯㉱㉴와 '옛 일정표에는 표시 없음'(㉰)을 옮긴다. 기존 `badges()` 도우미는 `.state` 만 읽으므로 그대로다(확인함 — 2209줄).
- [ ] **Step 6:** py_compile · `test_selector_trap.py` · JS 시험.

### Task 3: ③ 아래쪽 이름 확인 칸 + ④ 내 일만 보기 — `today.html` (Task 1 · 2 와 파일이 안 겹친다 — 다른 담당이 동시에)

**Files:**
- Modify: `today.html` — css 38~48줄 근처, html 86~87줄, import(100줄), `render()`(197줄~)의 날짜 단추, `press()`(296줄~), `renderConfirm()`(311줄~)
- Modify: `tools/sije_web/tests/test_today_page.py` — 새 시험 둘(기존 시험은 안 고친다)
- 돌려 보기: `%TEMP%\foodbell-check\…\check_today.py` + 가짜 게시판 `fake_share.js` 사본(저장소 밖)

**Interfaces:**
- Produces: `<div id="mine" hidden>`(`#confirm` 과 `#cards` 사이), `<div id="confirm-below" hidden>`(`#cards` 바로 아래). 단추 `button.mine-btn`(글자 `전체 N` · `내 일만 M`, `aria-pressed`) —
  **`day-btn` class 를 쓰지 않는다**(기존 시험이 `button.day-btn` 을 세고 순서로 누른다). 모양 규칙은 `button.day-btn` 것을 같이 쓰게 선택자를 더한다. 상태 `let mineOnly = false`.

- [ ] **Step 1: 돌려 보기를 먼저 쓴다** — 가짜 게시판을 넓힌다(사본에서): `confirmMark(key, sid, name)` 가 `{ sid, name, at: Date.now(), pending: false }` 를 기록에 더하고 `watchMarks` 의 콜백을 다시 부른다(진짜 `watchMarks` 가 넘기는 모양 — `js/sije/share-store.js`).
  `window.__pushShare(entries)` 로 게시판을 새로 밀어 넣을 수 있게(사장님이 고친 흉내 — `at` 을 지금으로). 가짜 일정표 한 장: 줄 4개, 담당 `가짜김 가짜이` / `가짜박` / `가짜김` / `가짜김수`, `names` 는 넷 다.
  - ㉮ **③**: 이름을 안 고른 처음 — `#confirm` 과 `#confirm-below` 둘 다 보이고 이름 단추가 같은 순서로 4개씩. `#confirm-below` 는 `#cards` 바로 아래(DOM 순서 + 화면 y 좌표가 마지막 카드보다 아래).
    **아래 칸**의 `가짜김` 을 누르면 두 칸 모두 `확인함 · HH:MM`. '다른 이름' 을 아래에서 눌러도 두 칸 모두 이름 단추로.
  - ㉯ **④ 단추와 세기**: `가짜김` 으로 확인한 뒤 `#mine` 에 `전체 4` · `내 일만 2`(가짜김수 줄은 안 센다 — Review Focus 5). `내 일만` 을 누르면 보이는 카드가 1번 · 3번 둘, 나머지는 `hidden`(DOM 에는 4장 그대로), `aria-pressed` 가 바뀐다. `전체` 를 누르면 4장.
  - ㉰ **안 보이는 때**: 이름을 안 골랐을 때 · '다른 이름' 을 눌러 고르는 중 · `가짜박`(1줄뿐이어도 N 과 다르면 보인다 → `전체 4` · `내 일만 1`) / 모든 줄이 내 일인 일정표(줄 2개 다 가짜김)에서는 단추 없음 · 담당 이름이 그 일정표에 없는 이름으로 기억돼 있을 때 단추 없음.
  - ㉱ **기억 안 함**: `내 일만` 인 채 새로 열면(`page.reload()`) `전체`. 날짜가 다른 일정표를 하나 더 넣고 날짜 단추를 누르면 `전체` 로.
  - ㉲ **Review Focus 4**: `내 일만` 인 채 `__pushShare` 로 2번 줄(가짜박)의 장소만 바꿔 민다 → '일정이 바뀌었습니다 —' 가 **두 칸 모두**에, `#mine` 은 숨고 카드 4장이 다 보이며, `바뀜` 표시가 **2번 카드에만**.
    `다시 확인` 을 누르면 표시가 사라지고 `#mine` 이 `전체` 로 돌아온다. 사장님이 고쳤지만 확인이 낡지 않는 경우는 없다(고치면 늘 낡는다) — 대신 **같은 내용 · 같은 `at`** 으로 다시 밀면 `내 일만` 이 그대로인지 본다.
  - ㉳ 이름 목록 없는 옛 게시판(`names` 없음): 두 확인 칸 · `#mine` 다 숨음, 카드는 전부.
  - ㉴ 320 · 360 · 390: `clientWidth`, `main *` 중 넘친 요소 0, `button.mine-btn` · 아래 칸 단추 높이 ≥ 44 · 글자 ≥ 14, pageerror 0. 320 전체 사진 두 장(이름 고르기 전 · `내 일만` 누른 뒤) — **눈으로**.
- [ ] **Step 2: 고치기 전에 돌려 빨간 줄을 본다** — 기대: `#confirm-below` · `#mine` 이 없어 ㉮㉯ 실패.
- [ ] **Step 3: 고친다**
  - html: `#mine` · `#confirm-below` 두 칸. import 에 `staffNames` 를 더한다(주소 `./js/docs/confirm.js?v=2` 그대로).
  - css: `#confirm` 에만 걸린 규칙(38 · 39 · 47 · 48줄)이 `#confirm-below` 에도 걸리게 선택자를 더하고, 아래 칸은 위 여백 20px. `#mine{display:flex; flex-wrap:wrap; gap:8px; margin:12px 0 0}` + `#mine[hidden]{display:none}`.
    `button.day-btn` 두 규칙(31 · 32줄)에 `button.mine-btn` 을 더하고 `word-break:keep-all`.
  - `renderConfirm()`: 칸 안에 넣을 것을 만드는 부분을 한 번 부를 때마다 **새 요소**를 내는 안쪽 함수로 빼서 두 칸에 한 번씩 채운다(요소 하나를 두 곳에 넣을 수 없다). 숨는 조건 · 실패 줄 · 2초 기다림(`late` — `??=` 라 두 번 불러도 타이머는 하나)은 그대로.
    끝에서 `drawMine(…)` 을 부른다.
  - `drawMine`: 보이는 조건 = 확인 칸이 보임 · `myName` 이 `e.names` 에 있음 · 고르는 중(`choosing`) 아님 · 내 확인이 낡지 않음(`st.stale` 에 없음) · `0 < M < N`.
    아니면 `mineOnly = false`(낡음 · 고르는 중일 때) 로 두고 `#mine` 을 숨기고 카드를 다 보인다. 보이면 단추 둘을 그리고, `mineOnly` 면 `staffNames(r.staff).includes(myName)` 이 아닌 카드에 `hidden`.
    카드는 `$('cards').children[i]` ↔ `rows[i]` 순서 그대로(지우지 않는다 — `showChanges` 가 같은 순서를 쓴다).
  - `mineOnly = false` 로 돌리는 곳: 날짜 단추 눌림 · `press(name)` 에서 이름이 바뀔 때 · '다른 이름' 눌림 · 위 `drawMine` 의 낡음.
  - `render()` 가 카드를 새로 그린 뒤 `renderConfirm()` 을 부르므로 걸러 보기는 그 안에서 다시 걸린다 — 따로 부를 곳을 더하지 않는다. `watchMarks` 가 올 때도 `renderConfirm()` 이 돈다.
- [ ] **Step 4: 돌려 보기 전부 초록**, 320 사진 두 장을 열어 본다.
- [ ] **Step 5: 새 시험 둘(못 돌림 — 글로만)** `test_today_page.py` 끝에 — `confirm_box` · `name_button` · `entry(..., names=[…])` 를 쓰는 기존 확인 시험(340줄 근처)을 따라:
  `test_today_confirm_below_mirrors_top`(㉮) · `test_today_mine_only_filters_and_resets_when_changed`(㉯㉲ — 낡게 만드는 법은 370~379줄의 기존 시험과 같게 게시판을 다시 `put`).
  기존 시험은 `#confirm` 안에서만 찾으므로(311줄 `confirm_box`) 고치지 않는다 — `grep -n "cf-done\|cf-err\|cf-wait" tools/sije_web/tests/test_today_page.py` 로 `box.` · `confirm_box(` 없이 찾는 줄이 있는지만 보고, 있으면 보고서에 줄 번호를 적는다(고치지는 않는다).
- [ ] **Step 6:** py_compile · `test_selector_trap.py` · JS 시험.

### Task 4: 문서 한 곳 — `docs/클로드-참고.md` (Task 1~3 뒤)

- [ ] `daily-schedule.html` 줄(190줄~)과 `today.html` 줄(220줄~) 끝에 한 줄씩: "2026-12-06 ① 줄 단추 '더보기' · ⑤ 보낸 뒤 고친 줄 '바뀜' · '새 일'(`data-sent` 지문, 화면에서만)" /
  "2026-12-06 ③ 아래쪽 확인 칸(`#confirm-below`) · ④ 내 일만 보기(`#mine`, 기억 안 함 · 일정이 바뀌면 전체로)". 설계서 경로를 붙인다. 다른 줄은 건드리지 않는다.

### 마지막 확인 (관리자 4번 — 이 PC 에서 되는 것만)

- [ ] JS 시험 전체 · `test_selector_trap.py` · 고친 시험 파일 둘 py_compile.
- [ ] 두 돌려 보기(`check_daily.py` · `check_today.py`)를 **고친 담당이 아닌 일꾼**이 처음부터 다시 돌려 숫자를 적는다(폭마다 `clientWidth` · 넘침 · 44px · 14px · pageerror), 320 사진을 열어 본다.
- [ ] 코드 규칙 검토(바뀐 두 화면 + 시험 파일 둘 + 문서) — `git diff` 로.
- [ ] `git status --short` 에 바뀐 파일이 이 여섯뿐인지: `daily-schedule.html` · `today.html` · `tools/sije_web/tests/test_doc_pages.py` · `tools/sije_web/tests/test_today_page.py` · `docs/클로드-참고.md` · (이미 있던) `docs/superpowers/` 문서 둘. 작업 폴더에 사진 · 스크립트가 없는지.
- [ ] 보고서 4칸(확인 못 한 것)에 그대로 적는다: 서류 시험(pytest)을 못 돌림 — 고친 시험 줄과 새 시험 넷이 한 번도 안 돌았다, `휴대폰캡처.py` · `서류최종점검.py` 못 돌림, 실제 휴대폰 확인 없음.
