/* 서류 다섯 장(시제 견적서 · 행사 견적서 · 작업지시서 · 거래명세서 · 알바비 지급내역서)과 일일 일정표가 같이 쓰는 도우미 (정리 E, 2026-12-15).
   전에는 장마다 똑같이 복사해 들고 있었다. 화면 스크립트보다 먼저 일반 스크립트로 불러 window.DocTools 로 내놓는다.
   wire() 는 칸 입력 · 편집 · 인쇄 · 복사 · 보내기 · 파일로 저장 단추를 잇는다 — 장마다 다른 점만 설정으로 받는다 */
(function () {
  "use strict";
  function fmt(n) { return (n || 0).toLocaleString("ko-KR"); }
  function money(n) { return n ? fmt(n) : ""; }
  function raw(el) { return el ? (parseInt(el.getAttribute("data-raw"), 10) || 0) : 0; }
  function each(list, fn) { Array.prototype.forEach.call(list, fn); }
  function pad2(n) { return (n < 10 ? "0" : "") + n; }
  function fmtDateKR(d) { return d.getFullYear() + "년 " + (d.getMonth() + 1) + "월 " + d.getDate() + "일"; }
  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }
  function sheet() { return document.querySelector(".sheet"); }
  function setCE(on) {
    each(sheet().querySelectorAll("[data-edit]"), function (e) { e.contentEditable = on ? "true" : "false"; });
  }
  /* 저장은 공통 부품(js/docs/doc-page.js)이 웹 저장소로 한다 — 화면은 "바뀌었다"고만 알린다 */
  function save() { var D = window.FoodbellDoc; if (D && D.onSave) D.onSave(); }
  function kText(k) {
    var n = sheet().querySelector('[data-k="' + k + '"]');
    return n ? n.textContent.trim() : "";
  }

  /* ---------- 토스트 / 복사 / 다운로드 ---------- */
  var toastT;
  function toast(msg, ms) {
    var t = document.getElementById("toast");
    t.textContent = msg; t.hidden = false;
    clearTimeout(toastT); toastT = setTimeout(function () { t.hidden = true; }, ms || 3200);
  }
  /* 사진을 클립보드에 넣는다 — PC 카카오톡 대화창에서 Ctrl+V 로 바로 붙는다 */
  function copyImage(blob) {
    if (!(navigator.clipboard && navigator.clipboard.write && window.ClipboardItem)) return Promise.resolve(false);
    return navigator.clipboard.write([new ClipboardItem({ "image/png": blob })])
      .then(function () { return true; }, function () { return false; });
  }
  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).catch(function () { copyFallback(text); });
    }
    copyFallback(text); return Promise.resolve();
  }
  function copyFallback(text) {
    var ta = el("textarea"); ta.value = text;
    ta.style.position = "fixed"; ta.style.top = "-9999px";
    document.body.appendChild(ta); ta.focus(); ta.select();
    try { document.execCommand("copy"); } catch (e) { window.prompt("아래 내용을 복사하세요", text); }
    document.body.removeChild(ta);
  }
  function downloadBlob(blob, name) {
    var a = el("a"); a.href = URL.createObjectURL(blob); a.download = name;
    document.body.appendChild(a); a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
  }

  /* ---------- 서류 한 장을 사진(PNG blob)으로 — 못 찍으면 null ----------
     휴대폰에서도 같은 폭(800)으로 그린다 — 종이(A4) 모양 한 장. 휴대폰 폭 그대로면 세로가 가로의 4.7~5.6배로 길쭉했고,
     PC 화면 폭(1280)이면 카톡에서 글자가 작아 800 (사장님 2026-10-26 고름 — 701 이상이면 PC 모양 그대로).
     tall: 아주 긴 서류(3200 넘음)는 캔버스 한계를 피해 축소 · clean(doc): 찍기 전에 베낀 화면을 손본다(거래명세서).
     사진에서는 숫자 폭 맞춤을 끈다 — html2canvas 가 자리는 맞춘 폭, 글자는 보통 폭으로 그려 "FB-20261026 -1054" 처럼 틈이 생겼다 */
  function renderImage(tall, clean) {
    if (typeof html2canvas !== "function") return Promise.resolve(null);
    var sh = sheet();
    var ready = (document.fonts && document.fonts.ready) ? document.fonts.ready : Promise.resolve();
    return ready.then(function () {
      return html2canvas(sh, {
        backgroundColor: "#FFFDF8", scale: tall && sh.scrollHeight > 3200 ? 1.3 : 1.7,
        useCORS: true, logging: false, windowWidth: 800,
        onclone: function (doc) {
          if (clean) clean(doc);
          var s = doc.createElement("style"); s.textContent = "*{font-variant-numeric:normal !important}"; doc.head.appendChild(s);
        }
      });
    }).then(function (canvas) {
      return new Promise(function (res) { canvas.toBlob(function (b) { res(b); }, "image/png"); });
    }).catch(function () { return null; });
  }

  /* ---------- 칸 입력 · 단추 잇기 ----------
     cfg: addControls · removeControls — 편집할 때 붙였다 떼는 단추
          onNum(t, n) — 숫자 칸을 읽은 뒤 / onInput(t) — 칸마다 입력 뒤 / numText(t) — 숫자 칸을 떠날 때 글자(없으면 money) / onNumOut(t) — 그 뒤
          anyCell — 참이면 Enter 는 모든 칸을 끝내고, 글 칸을 비우고 떠나면 남은 <br> 을 지운다(거래명세서 · 알바비). 거짓이면 Enter 는 td · li · p 밖에서만
          fileBase() · buildText() · title() — 파일 이름(확장자 없이) · 요약 글 · 휴대폰 공유창 제목 / shot() — 사진 한 장 Promise(blob 또는 null)
          empty() · emptyAsk — 금액이 비었으면 묻는다('공급가액(금액)을' …) / confirmSend() — 보내기 전 확인 한 번 더(알바비)
          label — 알림 글의 서류 이름 / say — 알림 글이 아예 다른 장(알바비): { copied(name), notCopied, saved(name) }
          doneAfterCopy — 보내기 단추를 사진 복사가 끝난 뒤에 되돌린다(거래명세서 · 알바비가 전부터 그랬다) */
  function wire(cfg) {
    var sh = sheet(), body = document.body, btnEdit = document.getElementById("btn-edit");
    var say = cfg.say || {
      copied: function () { return cfg.label + " 사진을 복사했습니다. 카톡 대화창에서 Ctrl+V 로 붙여넣으세요. (다운로드 폴더에도 저장됨)"; },
      notCopied: cfg.label + " 이미지를 저장하고 요약 문구를 복사했습니다. 카톡·문자로 보내세요.",
      saved: function () { return cfg.label + "를 파일로 저장했습니다. (다운로드 폴더에서 확인하세요)"; }
    };

    function setEditing(on) {
      body.classList.toggle("editing", on);
      btnEdit.setAttribute("aria-pressed", String(on));
      btnEdit.textContent = on ? "편집 완료" : "편집";
      if (on) { cfg.addControls(); setCE(true); }
      else    { cfg.removeControls(); setCE(false); save(); }
    }

    /* 이벤트 위임 (새로 추가한 줄까지) */
    sh.addEventListener("focusin", function (e) {
      var t = e.target.closest && e.target.closest('[data-edit][data-t="num"]');
      if (!t) return;
      var r = t.getAttribute("data-raw");
      t.textContent = (r && r !== "0") ? r : "";
    });
    sh.addEventListener("input", function (e) {
      var t = e.target.closest && e.target.closest("[data-edit]");
      if (!t) return;
      if (t.getAttribute("data-t") === "num") {
        // '15만' · '1만5천' · '150,000' 을 일정표의 단가처럼 숫자로 읽는다(js/docs/amount.js) — 사장님 2026-10-30. 못 읽으면 전처럼 숫자만
        var n = window.readNumber ? window.readNumber(t.textContent) : null;
        if (n == null) n = parseInt(t.textContent.replace(/[^0-9]/g, ""), 10) || 0;
        n = Math.round(n);
        t.setAttribute("data-raw", String(n));
        if (cfg.onNum) cfg.onNum(t, n);
      }
      if (cfg.onInput) cfg.onInput(t);
      save();
    });
    sh.addEventListener("focusout", function (e) {
      var t = e.target.closest && e.target.closest(cfg.anyCell ? "[data-edit]" : '[data-edit][data-t="num"]');
      if (!t) return;
      if (t.getAttribute("data-t") !== "num") {
        // 글자를 다 지운 칸에는 브라우저가 <br> 을 남긴다 — 그러면 :empty 가 안 맞아 입금 계좌 · 인수일 · 비고(거래명세서),
        // 지급일 · 전달 메모 · 계좌(알바비) 줄이 빈 채로 보인다 (일일 일정표와 같이)
        if (!t.textContent.trim() && t.innerHTML) { t.textContent = ""; save(); }
        return;
      }
      t.textContent = cfg.numText ? cfg.numText(t) : money(raw(t));
      if (cfg.onNumOut) cfg.onNumOut(t);
      save();
    });
    sh.addEventListener("keydown", function (e) {
      if (e.key !== "Enter") return;
      var t = e.target.closest && e.target.closest(cfg.anyCell ? "[data-edit]" : "[data-edit]:not(td):not(li):not(p)");
      if (t) { e.preventDefault(); t.blur(); }
    });

    function askEmpty(verb) {
      return !(cfg.empty && cfg.empty()) || window.confirm(cfg.emptyAsk + " 아직 안 넣으셨습니다. 그래도 " + verb);
    }

    /* 인쇄 · PDF: 저장 창에 뜨는 파일 이름이 문서 제목을 따르므로, 그동안만 제목을 파일 이름으로 바꾼다 */
    var pageTitle = document.title;
    window.addEventListener("afterprint", function () { document.title = pageTitle; });
    document.getElementById("btn-print").addEventListener("click", function () {
      setEditing(false);
      document.title = cfg.fileBase();
      window.print();
      setTimeout(function () { document.title = pageTitle; }, 1500);
    });

    document.getElementById("btn-copy").addEventListener("click", function () {
      var btn = this, old = btn.textContent;
      copyText(cfg.buildText()).then(function () {
        btn.textContent = "복사됨"; setTimeout(function () { btn.textContent = old; }, 1400);
      });
    });

    document.getElementById("btn-send").addEventListener("click", function () {
      if (!askEmpty("보낼까요?")) return;
      if (cfg.confirmSend && !cfg.confirmSend()) return;
      var btn = this, old = btn.textContent;
      btn.disabled = true; btn.textContent = "준비 중…";
      setEditing(false);
      var fname = cfg.fileBase() + ".png";
      var title = cfg.title();
      var text = cfg.buildText();
      function done() { btn.disabled = false; btn.textContent = old; }
      // PC: 사진 파일을 내려받고 클립보드에도 넣어 둔다 — 카톡 PC 대화창에서 Ctrl+V 하면 바로 붙는다. 클립보드가 막히면 요약 문구를 복사한다
      function fallback(blob) {
        if (!blob) { copyText(text); toast("요약 문구를 복사했습니다. 이미지가 필요하면 ‘인쇄 · PDF’를 이용하세요."); return done(); }
        downloadBlob(blob, fname);
        copyImage(blob).then(function (ok) {
          if (ok) toast(say.copied(fname), 8000);
          else { copyText(text); toast(say.notCopied); }
          if (cfg.doneAfterCopy) done();
        });
        if (!cfg.doneAfterCopy) done();
      }

      cfg.shot().then(function (blob) {
        var file = blob ? new File([blob], fname, { type: "image/png" }) : null;
        // 휴대폰: 공유창(카톡·문자·메일)으로 사진을 넘긴다. PC(윈도우 크롬·엣지) 공유 창에는 카카오톡 PC 가 안 나와서 쓰지 않는다
        if (file && matchMedia("(pointer: coarse)").matches && navigator.canShare && navigator.canShare({ files: [file] })) {
          navigator.share({ files: [file], title: title, text: text }).then(done, function (e) {
            if (e && e.name === "AbortError") return done();
            fallback(blob);
          });
          return;
        }
        fallback(blob);
      }, function () { copyText(text); toast("요약 문구를 복사했습니다."); done(); });
    });

    /* 기록용 파일(이미지)로 내려받기 */
    document.getElementById("btn-save-file").addEventListener("click", function () {
      if (!askEmpty("저장할까요?")) return;
      var btn = this, old = btn.textContent;
      btn.disabled = true; btn.textContent = "저장 중…";
      setEditing(false);
      var fname = cfg.fileBase() + ".png";
      function fail() {
        btn.disabled = false; btn.textContent = old;
        toast("저장에 실패했습니다. 인터넷 연결을 확인하고 다시 시도해 주세요.");
      }
      cfg.shot().then(function (blob) {
        if (!blob) return fail();
        btn.disabled = false; btn.textContent = old;
        downloadBlob(blob, fname);
        toast(say.saved(fname));
      }, fail);
    });

    btnEdit.addEventListener("click", function () {
      setEditing(!body.classList.contains("editing"));
    });
  }

  /* ---------- 공급가액 → 부가세(10% 별도) · 합계 자동 (견적서 둘 · 작업지시서) ---------- */
  function recalc() {
    var sh = sheet();
    var supply = raw(sh.querySelector('[data-k="supply"]'));
    var vat = Math.round(supply * 0.1);
    var vatEl = sh.querySelector('[data-k="vat"]'), totEl = sh.querySelector('[data-k="total"]');
    if (vatEl) vatEl.textContent = money(vat);
    if (totEl) totEl.textContent = supply ? fmt(supply + vat) : "";
  }

  /* ---------- 표 편집 단추 — 시제 견적서 · 행사 견적서 · 작업지시서 (정리 F, 2026-12-15) ----------
     줄 · 구분 · 진설 태그를 더하고 지우는 단추를 편집할 때 붙였다 떼고, 그 단추 누르기를 맡는다(전에는 세 장이 같은 코드를 따로 들었다).
     cfg: cols — 표 칸 수(3: 품목 · 세부 구성 · 수량 / 2: 행사 견적서 — 세부 구성 · 수량)
          jitems — 참이면 진설 태그 줄(.jitems)에 '추가' 단추
          more() · ctl — 그 장만의 단추를 더 붙인다 · 그 단추를 떼는 선택자(작업지시서의 음식 구성 줄)
          click(b) — 그 장만의 단추를 먼저 본다, 맡았으면 true(고임 규격 · 음식 구성 줄). 어느 단추든 누른 뒤에는 저장 알림
     돌려준다: addControls · removeControls(wire 에 넘긴다) · serialize(단추 · 편집 표시를 뺀 시트 글 — 저장용) */
  function editTable(cfg) {
    var sh = sheet();
    var ROW_HTML = (cfg.cols === 3 ? '<td class="item-name" data-edit data-t="text">품목</td>' : "") +
      '<td class="item-detail" data-edit data-t="text">세부 구성</td>' +
      '<td class="n" data-label="수량"><span data-edit data-t="text">수량</span></td>';
    var CTL = ".rowctl, tr.addrow, .addgroup, .grouprow .btn-del" + (cfg.jitems ? ", .jitems .btn-add" : "") + (cfg.ctl ? ", " + cfg.ctl : "");

    function nextGroupLabel() {
      var ko = "가나다라마바사아자차카타파하";
      var n = sh.querySelectorAll("tbody[data-group]").length;
      return (ko[n] || (n + 1)) + ". 새 구분";
    }
    function selectAll(n) { try { document.getSelection().selectAllChildren(n); } catch (x) {} }

    function addControls() {
      each(sh.querySelectorAll("tbody[data-group]"), function (g) {
        // 항목별 삭제 버튼
        each(g.querySelectorAll("tr.item"), function (tr) {
          if (tr.querySelector(".rowctl")) return;
          var qc = tr.querySelector('td[data-label="수량"]');
          var box = el("span", "rowctl");
          var d = el("button", "btn-mini btn-del", "삭제"); d.type = "button"; d.title = "이 항목 삭제";
          box.appendChild(d); qc.appendChild(box);
        });
        // 구분 삭제 버튼
        var gth = g.querySelector(".grouprow th");
        if (gth && !gth.querySelector(".btn-del")) {
          var gd = el("button", "btn-mini btn-del", "구분 삭제"); gd.type = "button";
          gth.appendChild(gd);
        }
        // 항목 추가 행
        if (!g.querySelector("tr.addrow")) {
          var ar = el("tr", "addrow");
          var td = el("td"); td.colSpan = cfg.cols;
          var ab = el("button", "btn-mini", "항목 추가"); ab.type = "button";
          td.appendChild(ab); ar.appendChild(td); g.appendChild(ar);
        }
      });
      // 구분 추가 버튼
      var qw = sh.querySelector(".qwrap");
      if (qw && !(qw.nextElementSibling && qw.nextElementSibling.matches(".addgroup"))) {
        var wrap = el("div", "addgroup");
        var gb = el("button", "btn-mini", "새 구분 추가"); gb.type = "button";
        wrap.appendChild(gb); qw.parentNode.insertBefore(wrap, qw.nextSibling);
      }
      // 진설 태그 추가 버튼
      if (cfg.jitems) each(sh.querySelectorAll(".jitems"), function (ji) {
        if (ji.querySelector(".btn-add")) return;
        var b = el("button", "btn-mini btn-add", "추가"); b.type = "button"; b.title = "품목 추가";
        ji.appendChild(b);
      });
      if (cfg.more) cfg.more();
    }
    function strip(root) { each(root.querySelectorAll(CTL), function (n) { n.remove(); }); }
    function removeControls() { strip(sh); }
    function serialize() {
      var c = sh.cloneNode(true);
      strip(c);
      each(c.querySelectorAll("[contenteditable]"), function (n) { n.removeAttribute("contenteditable"); });
      return c.innerHTML;
    }

    function press(b) {
      var addRow = b.closest("tr.addrow");
      var addGrp = b.closest(".addgroup");
      if (cfg.jitems && b.classList.contains("btn-add")) {           // 진설 태그 추가
        var span = el("span", null, "품목");
        span.setAttribute("data-edit", ""); span.setAttribute("data-t", "text");
        b.parentElement.insertBefore(span, b);
        span.contentEditable = "true"; span.focus();
        selectAll(span);
      } else if (b.classList.contains("btn-del")) {
        if (b.closest(".grouprow")) {                              // 구분 전체 삭제
          var g = b.closest("tbody[data-group]");
          if (g && window.confirm("이 구분을 통째로 삭제할까요?")) g.remove();
        } else {                                                    // 항목 한 줄 삭제
          var row = b.closest("tr.item");
          if (row && window.confirm("이 항목을 삭제할까요?")) row.remove();   // 묻지 않으면 두 번 누를 때 올라온 아랫줄까지 지워졌다
        }
      } else if (addRow) {                                          // 항목 추가
        var g2 = addRow.closest("tbody[data-group]");
        var tr = el("tr", "item"); tr.innerHTML = ROW_HTML;
        g2.insertBefore(tr, addRow);
        addControls(); setCE(true);
        var nm = tr.querySelector("td");                            // 첫 칸 — 품목(행사 견적서는 세부 구성)
        if (nm) { nm.focus(); selectAll(nm); }
      } else if (addGrp) {                                          // 구분 추가
        var tb = el("tbody"); tb.setAttribute("data-group", "");
        tb.innerHTML = '<tr class="grouprow"><th colspan="' + cfg.cols + '" scope="colgroup" data-edit data-t="text">' +
                       nextGroupLabel() + '</th></tr><tr class="item">' + ROW_HTML + '</tr>';
        sh.querySelector("table.quote").appendChild(tb);
        addControls(); setCE(true);
        var gh = tb.querySelector(".grouprow th"); if (gh) gh.focus();
      }
    }
    sh.addEventListener("click", function (e) {
      var b = e.target.closest && e.target.closest("button.btn-mini");
      if (!b) return;
      e.preventDefault();
      if (!(cfg.click && cfg.click(b))) press(b);
      save();
    });

    return { addControls: addControls, removeControls: removeControls, serialize: serialize };
  }

  window.DocTools = {
    fmt: fmt, money: money, raw: raw, each: each, pad2: pad2, fmtDateKR: fmtDateKR, el: el,
    setCE: setCE, save: save, kText: kText,
    toast: toast, copyImage: copyImage, copyText: copyText, copyFallback: copyFallback, downloadBlob: downloadBlob,
    renderImage: renderImage, wire: wire, recalc: recalc, editTable: editTable
  };
})();
