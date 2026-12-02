/* 일일 일정표 담당 · 차량 ↔ 내역서 '담당·차량' 한 칸(staffCar), 그리고 '인쇄함' 판정 (설계 2026-12-01 3절 3 · 4번)
   저장소를 만지지 않는 순수 함수만 — 시험 js-tests/staff-car.test.mjs */

/* 내역서의 담당·차량 한 칸 → [담당, 차량]. '·' · ',' · '/' 로 나눈 조각 중 '1호차' 꼴만 차량, 나머지는 담당(직원 확인 이름이 된다) */
export function splitCar(text) {
  const parts = text.split(/\s*[·,/]\s*/).filter(Boolean);
  const car = (p) => /^\d+\s*호\s*차$/.test(p);
  return [parts.filter((p) => !car(p)).join(' · '), parts.filter(car).join(' · ')];
}

/* 일정표 담당 칸 + 차량 칸 → 내역서 한 칸. 앞뒤 빈칸 떼고 빈 쪽은 빼고 ' · ' 로. 둘 다 비면 '' (splitCar 의 반대) */
export function joinCar(staff, car) {
  return [staff, car].map((t) => String(t || '').trim()).filter(Boolean).join(' · ');
}

/* 시각 a 가 b 보다 늦지 않나 — {seconds, nanoseconds}(Firestore Timestamp) 를 초 · 나노초까지 맞댄다(밀리초로 자르지 않는다) */
const notAfter = (a, b) => a.seconds < b.seconds || (a.seconds === b.seconds && a.nanoseconds <= b.nanoseconds);

/* '인쇄함' — printedAt 이 있고 updatedAt 이 없거나 그보다 늦지 않음 (사무실 프로그램 pdf_sync.printed 와 같은 판정) */
export function isPrinted(ev) {
  const at = ev && ev.printedAt;
  const up = ev && ev.updatedAt;
  return !!at && (!up || notAfter(up, at));
}

/* 내역서에 적을 것 — 그 순간 '인쇄함'이면 printedAt 과 updatedAt 을 같은 시각(now)으로 써서 '인쇄함' 을 지키고,
   아니면 updatedAt 만(printedAt 은 건드리지 않음) */
export function staffCarPatch(ev, text, now) {
  return isPrinted(ev) ? { staffCar: text, printedAt: now, updatedAt: now } : { staffCar: text, updatedAt: now };
}
