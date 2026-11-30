// 직원 '확인' 단추 · 열어본 기록 — 담당 칸 이름 나누기 · 확인 판단 · 사장님 화면 사람마다 한 줄 (설계 2026-11-04 3-1 · 3-4, 2026-11-30 4절). 이름은 모두 가짜
import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as confirm from '../../../js/docs/confirm.js';

const { staffNames, confirmState, staffView, staffSummary, staffRowText, unknownText } = confirm;

const A = '가나다', B = '라마바', C = '사아자', D = '차카타';
const at = (h, m) => Date.UTC(2026, 10, 5, h, m);                    // 시험용 시각(ms)
const hhmm = (ms) => new Date(ms).toISOString().slice(11, 16);         // 시험용 'HH:MM' (UTC 로 고정)

test('나누는 글자 — 점 · 빗금 · 빈칸 · nbsp · 가운뎃점 · 、 · + · 쉼표', () => {
  for (const s of [`${A}.${B}`, `${A}/${B}`, `${A} ${B}`, `${A} ${B}`, `${A}·${B}`, `${A}、${B}`, `${A}+${B}`, `${A},${B}`]) {
    assert.deepEqual(staffNames(s), [A, B], s);
  }
});

test('나누는 글자가 여럿 붙거나 앞뒤에 있어도 빈 조각은 버린다', () => {
  assert.deepEqual(staffNames(` ${A} , ${B} ·· ${C}. `), [A, B, C]);
  assert.deepEqual(staffNames(` ${A}  / ${B}`), [A, B]);
});

test('괄호 안은 뺀다 — 반각 · 전각 · 닫지 않은 괄호(끝까지)', () => {
  assert.deepEqual(staffNames(`${A}(보조) ${B}`), [A, B]);
  assert.deepEqual(staffNames(`${A}(보조)${B}`), [A, B], '괄호 자리에서도 나뉜다');
  assert.deepEqual(staffNames(`${A}（보조）${B}`), [A, B]);
  assert.deepEqual(staffNames(`${A} ${B}(${C}. ${D}`), [A, B], '닫는 괄호가 없으면 끝까지 뺀다');
  assert.deepEqual(staffNames(`${A}(1차) ${B}(2차) ${C}`), [A, B, C], '괄호가 여럿');
});

test('같은 이름은 처음 하나만, 나온 순서대로', () => {
  assert.deepEqual(staffNames(`${A}.${B}.${A}`), [A, B]);
  assert.deepEqual(staffNames(`${D} ${A} ${D}/${B}`), [D, A, B]);
});

test('비었거나 이름이 없으면 빈 목록', () => {
  for (const s of ['', '   ', ' ', '(보조)', ' . / ', null, undefined]) {
    assert.deepEqual(staffNames(s), [], String(s));
  }
});

test('확인 판단 — 확인함 · 아직 · 고친 뒤 안 봄 · 아직 안 올라감, 목록에 없는 이름은 무시', () => {
  const entry = { at: at(7, 0), names: [A, B, C, D] };
  const marks = [
    { name: C, at: null },                // 눌렀는데 아직 서버에 안 감
    { name: B, at: at(6, 30) },           // 사장님이 고치기(7:00) 전에 봄
    { name: '파하가', at: at(7, 40) },     // 사장님이 담당에서 뺀 사람
    { name: A, at: at(7, 12) },
  ];
  assert.deepEqual(confirmState(entry, marks), {
    done: [{ name: A, at: at(7, 12) }],
    waiting: [D],
    stale: [B],
    pending: [C],
  });
});

test('확인함은 기록 순서가 아니라 이름 목록 순서', () => {
  const entry = { at: at(7, 0), names: [A, B] };
  const s = confirmState(entry, [{ name: B, at: at(7, 30) }, { name: A, at: at(7, 12) }]);
  assert.deepEqual(s.done, [{ name: A, at: at(7, 12) }, { name: B, at: at(7, 30) }]);
});

test('고친 시각과 같은 때 본 것은 확인함', () => {
  const s = confirmState({ at: at(7, 0), names: [A] }, [{ name: A, at: at(7, 0) }]);
  assert.deepEqual(s, { done: [{ name: A, at: at(7, 0) }], waiting: [], stale: [], pending: [] });
});

test('일정표 시각(entry.at)이 없으면 고친 뒤 안 봄은 없다', () => {
  const s = confirmState({ at: null, names: [A, B] }, [{ name: A, at: at(1, 0) }]);
  assert.deepEqual(s, { done: [{ name: A, at: at(1, 0) }], waiting: [B], stale: [], pending: [] });
});

test('이름 목록이 비었거나 일정표가 없으면 모두 빈 목록', () => {
  const empty = { done: [], waiting: [], stale: [], pending: [] };
  assert.deepEqual(confirmState({ at: at(7, 0), names: [] }, [{ name: A, at: at(7, 12) }]), empty);
  assert.deepEqual(confirmState({ at: at(7, 0) }, []), empty);
  assert.deepEqual(confirmState(null, null), empty);
});

// 열어본 기록까지 사람마다 한 줄 (설계 2026-11-30 4절). 휴대폰표(dev)도 가짜
const none = { count: 0, at: null };

test('사람마다 판정 — 확인 · 열어 봄 · 고친 뒤 안 봄 · 아직, 이름 목록 순서', () => {
  const entry = { at: at(19, 0), names: [A, B, C, D] };
  const marks = [{ name: C, at: at(18, 5) }, { name: A, at: at(19, 12) }];
  const opens = [
    { dev: 'devC0001', name: C, at: at(18, 30) },   // 고치기 전에만 봄
    { dev: 'devB0001', name: B, at: at(20, 10) },   // 열기만 하고 이름은 안 누름
    { dev: 'devA0001', name: A, at: at(19, 10) },
  ];
  assert.deepEqual(staffView(entry, marks, opens), {
    rows: [
      { name: A, kind: 'done', at: at(19, 12), markAt: at(19, 12), openAt: at(19, 10) },
      { name: B, kind: 'open', at: at(20, 10), markAt: null, openAt: at(20, 10) },
      { name: C, kind: 'stale', at: null, markAt: at(18, 5), openAt: at(18, 30) },
      { name: D, kind: 'waiting', at: null, markAt: null, openAt: null },
    ],
    unknown: none,
  });
});

test('고친 시각과 같은 때 확인 · 열어 본 것은 봄', () => {
  const E = at(19, 0);
  const v = staffView({ at: E, names: [A, B] }, [{ name: A, at: E }], [{ dev: 'devB0001', name: B, at: E }]);
  assert.deepEqual(v.rows.map((r) => [r.kind, r.at]), [['done', E], ['open', E]]);
});

test('고친 시각(entry.at)이 없으면 고친 뒤 안 봄은 없다', () => {
  for (const entry of [{ at: null, names: [A, B, C] }, { names: [A, B, C] }]) {
    const v = staffView(entry, [{ name: A, at: at(1, 0) }], [{ dev: 'devB0001', name: B, at: at(0, 30) }]);
    assert.deepEqual(v.rows.map((r) => r.kind), ['done', 'open', 'waiting'], JSON.stringify(entry));
  }
});

test('같은 이름이 휴대폰 두 대로 열면 늦은 시각', () => {
  const opens = [
    { dev: 'devB0002', name: B, at: at(21, 40) },
    { dev: 'devB0001', name: B, at: at(20, 10) },
  ];
  const [row] = staffView({ at: at(19, 0), names: [B] }, [], opens).rows;
  assert.deepEqual(row, { name: B, kind: 'open', at: at(21, 40), markAt: null, openAt: at(21, 40) });
});

test('확인 시각이 없으면(보내는 중) 확인 없음으로 친다', () => {
  const entry = { at: at(19, 0), names: [A, B, C] };
  const marks = [{ name: A, at: null }, { name: B, at: null }, { name: C, at: null }];
  const opens = [{ dev: 'devA0001', name: A, at: at(20, 10) }, { dev: 'devC0001', name: C, at: at(18, 30) }];
  assert.deepEqual(staffView(entry, marks, opens).rows, [
    { name: A, kind: 'open', at: at(20, 10), markAt: null, openAt: at(20, 10) },
    { name: B, kind: 'waiting', at: null, markAt: null, openAt: null },
    { name: C, kind: 'stale', at: null, markAt: null, openAt: at(18, 30) },
  ]);
});

test('staffView ignores names not in list', () => {
  const marks = [{ name: '파하가', at: at(20, 0) }];                       // 사장님이 담당에서 뺀 사람
  const opens = [{ dev: 'devX0001', name: '파하가', at: at(20, 5) }];
  assert.deepEqual(staffView({ at: at(19, 0), names: [A] }, marks, opens), {
    rows: [{ name: A, kind: 'waiting', at: null, markAt: null, openAt: null }],
    unknown: none,
  });
});

test('이름 모르는 휴대폰 — 서로 다른 휴대폰 수와 가장 늦은 시각, 같은 휴대폰 두 번은 1대', () => {
  const entry = { at: at(19, 0), names: [A] };
  const same = [{ dev: 'devU0001', name: '', at: at(20, 30) }, { dev: 'devU0001', name: '', at: at(21, 5) }];
  assert.deepEqual(staffView(entry, [], same).unknown, { count: 1, at: at(21, 5) });
  const v = staffView(entry, [], [...same, { dev: 'devU0002', name: '', at: at(20, 50) }]);
  assert.deepEqual(v.unknown, { count: 2, at: at(21, 5) });
  assert.equal(v.rows[0].kind, 'waiting', '이름 모르는 기록은 사람 줄에 안 들어간다');
});

test('이름 목록이 비었거나 일정표가 없으면 빈 줄', () => {
  const empty = { rows: [], unknown: none };
  assert.deepEqual(staffView(null, null, null), empty);
  assert.deepEqual(staffView({ at: at(19, 0) }, [], []), empty);
  assert.deepEqual(staffView({ at: at(19, 0), names: [] }, [{ name: A, at: at(19, 12) }], []), empty);
});

const viewOf = (...kinds) => ({ rows: kinds.map((kind) => ({ name: A, kind, at: null, markAt: null, openAt: null })), unknown: none });

test('요약 한 줄 — 설계 4절 그대로, 아직 = 고친 뒤 안 봄 + 아직', () => {
  assert.equal(staffSummary(viewOf('done', 'done', 'done', 'open', 'stale', 'stale', 'waiting')), '직원 확인 3/7 · 열어 봄 1 · 아직 3');
});

test('요약 한 줄 — 0 인 묶음은 빼고 직원 확인 n/m 은 늘, 줄이 없으면 빈 글자', () => {
  assert.equal(staffSummary(viewOf('done', 'done')), '직원 확인 2/2');
  assert.equal(staffSummary(viewOf('done', 'waiting')), '직원 확인 1/2 · 아직 1');
  assert.equal(staffSummary(viewOf('open', 'open')), '직원 확인 0/2 · 열어 봄 2');
  assert.equal(staffSummary(viewOf()), '');
  assert.equal(staffSummary(staffView(null, null, null)), '');
});

test('사람마다 한 줄 글자 — 설계 4절 그대로', () => {
  const edited = at(22, 30);
  const row = (kind, rowAt, markAt, openAt) => ({ name: A, kind, at: rowAt, markAt, openAt });
  assert.equal(staffRowText(row('done', at(19, 12), at(19, 12), null), hhmm, edited), '확인 19:12');
  assert.equal(staffRowText(row('open', at(20, 10), null, at(20, 10)), hhmm, edited), '열어 봄 20:10 · 이름 안 누름');
  assert.equal(staffRowText(row('stale', null, at(19, 5), at(20, 10)), hhmm, edited), '고친 뒤 안 봄 (19:05 확인 · 22:30 고침)',
    '확인이 있으면 확인 시각');
  assert.equal(staffRowText(row('stale', null, null, at(20, 10)), hhmm, edited), '고친 뒤 안 봄 (20:10 열어 봄 · 22:30 고침)',
    '확인이 없으면 열어 본 시각');
  assert.equal(staffRowText(row('waiting', null, null, null), hhmm, edited), '아직');
});

test('이름 모르는 휴대폰 줄 — 설계 4절 그대로, 한 대도 없으면 빈 글자', () => {
  assert.equal(unknownText({ count: 2, at: at(21, 5) }, hhmm), '이름 모르는 휴대폰 2대 · 21:05 열어 봄');
  assert.equal(unknownText(none, hhmm), '');
});
