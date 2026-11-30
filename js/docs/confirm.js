/* 직원 '확인' 단추 · 열어본 기록 — 담당 칸 이름 나누기 · 확인 판단 · 사장님 화면 사람마다 한 줄 (설계 2026-11-04 3-1 · 3-4, 2026-11-30 4절).
   사장님 화면(daily-schedule.html) · 직원 화면(today.html) · 시험이 같이 쓴다. 화면 · 저장소는 건드리지 않는다.
   n8n 밤 8시 알림은 이 파일을 못 불러와 같은 규칙(확인 기록 · 열어본 기록 판정)을 옮겨 적는다(설계 3-5 · 2026-11-30 설계 7절) — 규칙을 바꾸면 그쪽도 같이.
   옛 아이폰(사파리 16.4 전)에서도 열리게 뒤보기(lookbehind)는 쓰지 않는다 */
const PAREN = /[(（][^)）]*(?:[)）]|$)/g;     // 괄호 안('(보조)' · '（1차）'), 닫지 않았으면 끝까지
const SPLIT = /[.,·/、+\s]+/;                // \s 는 nbsp(&nbsp;)도 포함

/* 담당 칸 글 → 이름 목록. 빈 조각은 버리고 같은 이름은 처음 하나만, 나온 순서대로 */
export function staffNames(text) {
  const parts = String(text || '').replace(PAREN, ' ').split(SPLIT);
  return [...new Set(parts.filter(Boolean))];
}

/* 게시판 한 장 { at, names } + 확인 기록 [{ name, at }] → 이름 목록 순서대로 네 묶음.
   기록 없음 = waiting · 기록 시각 없음(눌렀는데 아직 서버에 안 감) = pending ·
   일정표를 고친 시각(entry.at)보다 앞 = stale(고친 뒤 안 봄) · 그 밖 = done. 목록에 없는 이름의 기록은 무시(담당을 바꾼 경우) */
export function confirmState(entry, marks) {
  const byName = new Map((marks || []).map((m) => [m.name, m]));
  const edited = entry && entry.at != null ? entry.at : null;
  const out = { done: [], waiting: [], stale: [], pending: [] };
  for (const name of (entry && entry.names) || []) {
    const m = byName.get(name);
    if (!m) out.waiting.push(name);
    else if (m.at == null) out.pending.push(name);
    else if (edited != null && m.at < edited) out.stale.push(name);
    else out.done.push({ name, at: m.at });
  }
  return out;
}

/* 열어본 기록까지 사람마다 한 줄 (설계 2026-11-30 4절). 시각은 ms 숫자 또는 null.
   게시판 한 장 { at, names } + 확인 기록 [{ name, at }] + 열어본 기록 [{ dev, name, at }] →
   { rows: 이름 목록 순서로 [{ name, kind, at, markAt, openAt }], unknown: { count, at } }.
   고친 시각 E = entry.at(없으면 '고친 뒤' 는 늘 참): 확인 ≥ E → done · 아니고 그 이름 열어본 기록 중 가장 늦은 것 ≥ E → open ·
   아니고 고치기 전 기록만 → stale · 아무것도 없음 → waiting. 시각 없는 기록(보내는 중)은 없는 것으로 친다.
   unknown = 이름 없는('') 열어본 기록의 서로 다른 휴대폰 수 · 가장 늦은 시각. 목록에 없는 이름의 기록은 어디에도 안 셈 */
export function staffView(entry, marks, opens) {
  const edited = entry && entry.at != null ? entry.at : null;
  const latest = (list, name) => (list || []).reduce(
    (t, r) => (r.name === name && r.at != null && (t == null || r.at > t) ? r.at : t), null);
  const after = (t) => t != null && (edited == null || t >= edited);
  const rows = ((entry && entry.names) || []).map((name) => {
    const markAt = latest(marks, name), openAt = latest(opens, name);
    const kind = after(markAt) ? 'done' : after(openAt) ? 'open'
      : markAt != null || openAt != null ? 'stale' : 'waiting';
    return { name, kind, at: kind === 'done' ? markAt : kind === 'open' ? openAt : null, markAt, openAt };
  });
  const devs = new Set((opens || []).filter((o) => o.name === '' && o.at != null).map((o) => o.dev));
  return { rows, unknown: { count: devs.size, at: latest(opens, '') } };
}

/* 요약 한 줄 — '직원 확인 3/7 · 열어 봄 1 · 아직 3'(아직 = stale + waiting). 0 인 묶음은 빼고 '직원 확인 n/m' 은 늘, 줄이 없으면 빈 글자 */
export function staffSummary(view) {
  const rows = (view && view.rows) || [];
  if (!rows.length) return '';
  const n = (kind) => rows.filter((r) => r.kind === kind).length;
  const open = n('open'), rest = n('stale') + n('waiting');
  return [`직원 확인 ${n('done')}/${rows.length}`, open && `열어 봄 ${open}`, rest && `아직 ${rest}`].filter(Boolean).join(' · ');
}

/* 사람마다 한 줄의 상태 글자(이름은 화면이 따로 그림). hhmm 은 (ms) → 'HH:MM', edited = 고친 시각(ms).
   고친 뒤 안 봄은 확인이 있으면 확인 시각, 없으면 열어 본 시각 */
export function staffRowText(row, hhmm, edited) {
  if (row.kind === 'done') return `확인 ${hhmm(row.at)}`;
  if (row.kind === 'open') return `열어 봄 ${hhmm(row.at)} · 이름 안 누름`;
  if (row.kind === 'stale') {
    const seen = row.markAt != null ? `${hhmm(row.markAt)} 확인` : `${hhmm(row.openAt)} 열어 봄`;
    return `고친 뒤 안 봄 (${seen} · ${hhmm(edited)} 고침)`;
  }
  return '아직';
}

/* 맨 끝 줄 — '이름 모르는 휴대폰 2대 · 21:05 열어 봄', 한 대도 없으면 빈 글자 */
export function unknownText(unknown, hhmm) {
  return unknown && unknown.count ? `이름 모르는 휴대폰 ${unknown.count}대 · ${hhmm(unknown.at)} 열어 봄` : '';
}
