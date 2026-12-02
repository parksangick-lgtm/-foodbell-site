// js/docs/staff-car.js 시험 — 일정표 담당 · 차량 ↔ 내역서 '담당·차량' 한 칸, '인쇄함' 판정 (설계 2026-12-01 3절 3 · 4번)
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { splitCar, joinCar, isPrinted, staffCarPatch } from '../../../js/docs/staff-car.js';

const T = (s, n) => ({ seconds: s, nanoseconds: n });

test('joinCar — 앞뒤 빈칸 떼고 빈 쪽 빼고 \' · \' 로 잇는다', () => {
  assert.equal(joinCar('가 · 나', '1호차'), '가 · 나 · 1호차');
  assert.equal(joinCar(' 가 ', ''), '가');
  assert.equal(joinCar('', '1호차'), '1호차');
  assert.equal(joinCar('', ''), '');
});

test('splitCar 와 joinCar 왕복 — 처음 글자 그대로', () => {
  for (const x of ['가짜담당 · 1호차', '가 · 나 · 2호차', '가', '1호차', '']) {
    assert.equal(joinCar(...splitCar(x)), x);
  }
});

test('splitCar — 지금 일정표 동작 그대로', () => {
  assert.deepEqual(splitCar('가짜담당 · 1호차'), ['가짜담당', '1호차']);
  assert.deepEqual(splitCar('가, 나/3 호 차'), ['가 · 나', '3 호 차']);
});

test('isPrinted — printedAt 이 있고 updatedAt 이 없거나 그보다 늦지 않음 (초 · 나노초까지)', () => {
  assert.equal(isPrinted({}), false);
  assert.equal(isPrinted({ printedAt: T(5, 0), updatedAt: T(5, 0) }), true);
  assert.equal(isPrinted({ printedAt: T(5, 0), updatedAt: T(5, 1) }), false);          // 1 나노초 늦음
  assert.equal(isPrinted({ printedAt: T(5, 0) }), true);
  assert.equal(isPrinted({ printedAt: T(5, 999000), updatedAt: T(5, 999500) }), false); // 같은 밀리초 안
});

test('staffCarPatch — 인쇄함이면 printedAt 과 updatedAt 을 같은 시각으로', () => {
  const now = { stamp: 'now' };
  const p = staffCarPatch({ printedAt: T(5, 0), updatedAt: T(5, 0) }, '가 · 1호차', now);
  assert.deepEqual(Object.keys(p).sort(), ['printedAt', 'staffCar', 'updatedAt']);
  assert.equal(p.staffCar, '가 · 1호차');
  assert.equal(p.printedAt, now);
  assert.equal(p.updatedAt, now);
});

test('staffCarPatch — 인쇄 전이면 printedAt 을 건드리지 않는다', () => {
  const now = { stamp: 'now' };
  const p = staffCarPatch({ printedAt: T(5, 0), updatedAt: T(5, 1) }, '', now);
  assert.equal('printedAt' in p, false);
  assert.equal(p.staffCar, '');
  assert.equal(p.updatedAt, now);
  assert.equal('printedAt' in staffCarPatch({}, '가', now), false);
});
