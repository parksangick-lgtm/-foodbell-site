// 서류 화면의 '‹ 푸드벨' 단추 — '푸드벨 업무' 앱 창에서 연 서류에만 보이고, 누르면 큰 틀(app.html)로 돌아간다
// (설계 docs/superpowers/specs/2026-12-10-foodbell-app-frame-design.md 3-4 · 3-5).
// app.html 이 열릴 때 sessionStorage 'foodbell-app' = '1' 을 적는다 — 그 창(앱 창 · 탭) 하나에만 남는다.
// 표시가 없으면(브라우저 · 예전 아이콘으로 연 경우) 아무것도 그리지 않는다 — 지금 화면과 똑같다.
// 화면 맨 위 보통 흐름에 둔다(고정 아님) — PC 의 오른쪽 위 도구막대 · 휴대폰의 아래 고정 막대를 가리지 않게.
// body 맨 앞에 넣고, 서류 공통 부품(js/docs/doc-page.js)이 나중에 로그인 상자 · 목록을 끼워도 늘 그 위에 남게 한다(아래 draw 끝).
// 인쇄에서 숨기고, 사진 저장(html2canvas)에는 data-html2canvas-ignore 로 빠진다.
(function () {
  var on = false;
  try { on = sessionStorage.getItem('foodbell-app') === '1'; } catch (e) {}
  if (!on) return;

  // 값은 css/style.css 의 :root — --color-primary · --color-white · --color-border · --color-cream-deep · --font-body ·
  // --text-caption(16px) · --weight-medium · --radius-xs · --space-3(12px). 서류 화면은 style.css 를 부르지 않아 값을 그대로 적는다.
  var CSS =
    '#app-back{max-width:880px; margin:0 auto 12px}' +
    '#app-back button{display:inline-flex; align-items:center; min-height:44px; min-width:44px; margin:0; padding:0 16px;' +
    " font-family:'Pretendard', -apple-system, BlinkMacSystemFont, 'Malgun Gothic', sans-serif; font-size:16px; font-weight:600;" +
    ' line-height:1; color:#6E1E2B; background:#FFFFFF; border:1px solid #E2D6BF; border-radius:2px; cursor:pointer}' +
    '#app-back button:hover{background:#EDE4D3}' +
    '@media print{#app-back{display:none !important}}';

  function draw() {
    if (document.getElementById('app-back')) return;
    var style = document.createElement('style');
    style.textContent = CSS;
    document.head.appendChild(style);

    var bar = document.createElement('div');
    bar.id = 'app-back';
    bar.setAttribute('data-html2canvas-ignore', '');
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = '‹ 푸드벨';
    // 앱(app.html)에서 바로 왔으면 '뒤로' — 방문 기록이 앱 → 서류 → 앱 → 서류 로 쌓이지 않게(휴대폰 '뒤로' 가 방금 본 서류로 안 감).
    // 서류 안에서 옮겨 왔으면(목록 → 서류) 기록을 늘리지 않고 지금 칸을 앱으로 바꿔 넣는다
    btn.addEventListener('click', function () {
      var from = null;
      try { from = new URL(document.referrer); } catch (e) {}
      if (from && from.origin === location.origin && /\/app\.html$/.test(from.pathname) && history.length > 1) history.back();
      else location.replace('app.html');
    });
    bar.appendChild(btn);
    document.body.prepend(bar);
    // doc-page.js 는 store.js 의 맨 위 기다림(await) 때문에 DOMContentLoaded 뒤에 로그인 상자 · 목록을 body 맨 앞에 끼운다 —
    // 그때 단추가 목록 아래로 밀리지 않게 늘 맨 앞으로 되돌린다
    new MutationObserver(function () {
      if (document.body.firstElementChild !== bar) document.body.prepend(bar);
    }).observe(document.body, { childList: true });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', draw);
  else draw();
})();
