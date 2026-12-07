"""웹 서류 5종 화면 시험 (2단계) — 시험 프로젝트의 docs 에 가짜 서류를 넣거나 화면으로 만들고, 끝나면 지운다.
PC 창(1280px)과 휴대폰 창(390px)을 같이 띄워 같은 서류를 고친다. 손님 정보는 전부 가짜."""
import base64
import datetime
import io
import json
import re
import threading
import time
import urllib.parse
import uuid

import pytest
from conftest import fake_jpeg
from google.cloud import firestore

ALLOWED = 'docs-allowed@example.com'
DENIED = 'docs-denied@example.com'
VIEWER = 'docs-viewer@example.com'   # 보기 명단(직원) — 일일 일정표만 읽는다

# (종류, 파일, 이름, 목록 제목, 보내기 버튼 글자, 새 서류의 구분값(None = 오늘 작성일), 휴대폰에서 고칠 글자 칸)
PAGES = [
    pytest.param('sije-quote', 'sije-quote.html', '견적서', '시제 견적서', '고객에게 보내기',
                 '○○ 김씨 문중 종친회', '.brief-row dd span[data-edit]', id='sije-quote'),
    pytest.param('event-quote', 'event-quote.html', '견적서', '행사 견적서', '고객에게 보내기',
                 '○○ 단체', '.brief-row dd span[data-edit]', id='event-quote'),
    pytest.param('sije-worksheet', 'sije-worksheet.html', '작업지시서', '시제 작업지시서', '보내기',
                 '무제', '.brief-row:has(dt:text-is("봉행 장소")) dd', id='sije-worksheet'),
    pytest.param('statement', 'statement.html', '거래명세서', '거래명세서', '고객에게 보내기',
                 '○○ 문중 종친회', '[data-k="cust"]', id='statement'),
    pytest.param('staff-pay', 'staff-pay.html', '지급내역서', '알바비 지급내역서', '직원에게 보내기',
                 None, '[data-k="memo"]', id='staff-pay'),
    # 일일 일정표 — 새 일정표의 구분값은 내일 날짜(요일)
    pytest.param('daily-schedule', 'daily-schedule.html', '일정표', '일일 일정표', '직원에게 보내기',
                 'TOMORROW', '[data-k="memo"]', id='daily-schedule'),
]
PAGE_ARGS = 'kind,file,noun,title,send,label,edit_sel'


def today_kr():
    d = datetime.date.today()
    return f'{d.year}년 {d.month}월 {d.day}일'


WEEK = '월화수목금토일'


def day_label(d):
    """'2026년 10월 21일 (수)' — 일정표의 날짜(요일)."""
    return f'{d.year}년 {d.month}월 {d.day}일 ({WEEK[d.weekday()]})'


def expected_label(label):
    if label == 'TOMORROW':
        return day_label(datetime.date.today() + datetime.timedelta(days=1))
    return label or today_kr()


@pytest.fixture
def made(test_db):
    """시험이 만든 서류 id 를 모았다가 끝나면 지운다."""
    ids = []
    yield ids
    for i in ids:
        test_db.collection('docs').document(i).delete()


def new_ctx(browser, phone=False):
    opts = dict(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True) if phone \
        else dict(viewport={'width': 1280, 'height': 900})
    ctx = browser.new_context(**opts)
    pg = ctx.new_page()
    pg.errors = []
    pg.on('pageerror', lambda e: pg.errors.append(str(e)))
    return ctx, pg


@pytest.fixture
def pc(browser):
    ctx, pg = new_ctx(browser)
    yield pg
    errors = pg.errors
    ctx.close()
    assert errors == [], errors


@pytest.fixture
def phone(browser):
    ctx, pg = new_ctx(browser, phone=True)
    yield pg
    errors = pg.errors
    ctx.close()
    assert errors == [], errors


def wait_view(page, name, timeout=20_000):
    page.wait_for_function(f'document.body.dataset.docView === {name!r}', timeout=timeout)


# 화면 틀(domcontentloaded)까지만 기다리고 나머지는 화면 준비 신호(wait_view)로 — 'load' 는 바깥 글꼴 · cdnjs 까지 기다려서
# 그쪽이 늦으면 화면은 멀쩡한데 30초 시간 초과로 실패했다 (노트북 10-24 · 사무실 10-27, 기록장 #61)
def open_list(page, repo_url, file, token):
    page.goto(f'{repo_url}{file}?testToken={token}', wait_until='domcontentloaded')
    wait_view(page, 'list')


def open_doc(page, repo_url, file, doc_id, token=None):
    page.goto(f'{repo_url}{file}?id={doc_id}' + (f'&testToken={token}' if token else ''), wait_until='domcontentloaded')
    wait_view(page, 'doc')


def new_doc(page, made):
    """목록에서 '새 서류' → 열린 서류의 id. 일일 일정표가 '같은 날짜 일정표가 이미 있습니다'를 물으면 '그래도 새로 만들기'(확인) —
    시험 프로젝트에 같은 날짜 일정표가 남아 있어도 늘 새 서류를 만든다 (그 물음 자체는 test_daily_new_asks_when_same_date_exists)."""
    def make_anyway(d):
        d.accept()
    page.on('dialog', make_anyway)
    try:
        page.click('#doc-new')
        page.wait_for_url('**?id=*', timeout=20_000)
        wait_view(page, 'doc')
    finally:
        page.remove_listener('dialog', make_anyway)
    doc_id = page.evaluate("new URLSearchParams(location.search).get('id')")
    made.append(doc_id)
    return doc_id


def wait_db(ref, check, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = ref.get()
        if check(snap):
            return snap
        time.sleep(0.5)
    raise AssertionError('저장소에 기대한 값이 안 들어왔다')


def unfold_if_folded(page, selector):
    """일정표의 장례 칸이 접혀 있으면(10-24 검토 반영) 사람이 하듯 '장례 칸 펼치기'를 먼저 누른다. 다른 서류에는 해당 없음."""
    # Playwright 선택자(:text-is 등)도 받아야 하므로 브라우저 querySelector 가 아니라 locator 로 찾는다
    page.locator(selector).first.evaluate("""(e) => { const td = e.closest('td.meet.folded'); if (td) td.querySelector('.btn-open').click(); }""")


def open_more(page):
    """일정표 편집 중 줄 단추는 '더보기' 뒤에 있다(2026-12-06). 닫힌 것을 모두 연다 — 다른 서류에는 없어 아무 일도 안 한다."""
    page.evaluate("() => document.querySelectorAll('.rowctl:not(.open) .btn-more').forEach((b) => b.click())")


def set_text(page, selector, text):
    """편집 중인 칸 하나의 글자를 통째로 바꾼다 (사람이 누르고 지우고 치는 것처럼)."""
    unfold_if_folded(page, selector)
    page.click(selector)
    page.keyboard.press('Control+A')
    page.keyboard.type(text)


def _bg(page, selector):
    return page.locator(selector).first.evaluate('e => getComputedStyle(e).backgroundColor')


@pytest.mark.parametrize(PAGE_ARGS, PAGES)
def test_focused_cell_keeps_its_background(pc, repo_url, custom_token, made, kind, file, noun, title, send, label, edit_sel):
    # 누르면 바탕색이 바뀌지 않고 테두리만 — 사장님 2026-10-29 "어느 칸이든 · 전체 다"
    open_list(pc, repo_url, file, custom_token(ALLOWED, allowed=True))
    new_doc(pc, made)
    pc.click('#btn-edit')
    unfold_if_folded(pc, edit_sel)
    before = _bg(pc, edit_sel)
    pc.click(edit_sel)
    assert _bg(pc, edit_sel) == before, f'누르니 바탕색이 {before} → {_bg(pc, edit_sel)}'


@pytest.mark.parametrize(PAGE_ARGS, PAGES)
def test_digits_only_phone_gets_dashes_on_leave(pc, repo_url, custom_token, made, kind, file, noun, title, send, label, edit_sel):
    # 숫자만 친 전화번호는 칸을 떠날 때 010-1234-5678 로 — 어느 서류의 어느 글자 칸이든 (사장님 2026-10-29 "전체 다")
    open_list(pc, repo_url, file, custom_token(ALLOWED, allowed=True))
    new_doc(pc, made)
    pc.click('#btn-edit')
    set_text(pc, edit_sel, '담당 01012345678')
    pc.keyboard.press('Tab')
    cell = pc.locator(edit_sel).first   # Playwright 선택자(:text-is)는 querySelector 에서 깨진다 — locator 로만 (기록장 #54)
    deadline = time.time() + 3
    while '010-1234-5678' not in cell.text_content() and time.time() < deadline:
        time.sleep(0.2)
    assert '010-1234-5678' in cell.text_content(), f'작대기가 안 붙음: {cell.text_content()!r}'


def test_account_number_is_not_dashed(pc, repo_url, custom_token, made):
    # 알바비 계좌번호는 전화 모양(0 으로 시작하는 10~11자리)이어도 작대기를 안 붙인다
    open_list(pc, repo_url, 'staff-pay.html', custom_token(ALLOWED, allowed=True))
    new_doc(pc, made)
    pc.click('#btn-edit')
    set_text(pc, '[data-f="acct"]', '01012345678')
    pc.keyboard.press('Tab')
    pc.wait_for_timeout(500)
    assert pc.locator('[data-f="acct"]').first.text_content() == '01012345678'


# ---------- 다섯 종류 공통 ----------

@pytest.mark.parametrize(PAGE_ARGS, PAGES)
def test_denied_account_sees_no_permission_message(pc, repo_url, custom_token, kind, file, noun, title, send, label,
                                                   edit_sel):
    pc.goto(f'{repo_url}{file}?testToken={custom_token(DENIED, allowed=False)}')
    pc.get_by_text('권한이 없습니다').wait_for(timeout=20_000)
    assert pc.locator('#doc-rows .doc-row').count() == 0
    assert pc.locator('.sheet').is_hidden()


@pytest.mark.parametrize(PAGE_ARGS, PAGES)
def test_icon_opens_list_sorted_by_updated(pc, repo_url, custom_token, test_db, made, kind, file, noun, title, send,
                                           label, edit_sel):
    utc = datetime.timezone.utc
    other = 'statement' if kind != 'statement' else 'sije-quote'
    seeds = {
        'old': dict(kind=kind, html='<p>가짜</p>', label='가짜동 옛 문중', issue='2026년 10월 15일', total='1,000',
                    count='1명', updatedAt=datetime.datetime(2026, 10, 15, 5, tzinfo=utc)),
        'new': dict(kind=kind, html='<p>가짜</p>', label='가짜동 새 문중', issue='2026년 10월 16일', total='2,000',
                    count='2명', updatedAt=datetime.datetime(2026, 10, 16, 5, tzinfo=utc)),
        'other': dict(kind=other, html='<p>가짜</p>', label='다른 종류', issue='', total='',
                      updatedAt=datetime.datetime(2026, 10, 17, 5, tzinfo=utc)),
    }
    ids = {}
    for name, data in seeds.items():
        ids[name] = 'docs-' + uuid.uuid4().hex[:8]
        test_db.collection('docs').document(ids[name]).set(data)
        made.append(ids[name])
    open_list(pc, repo_url, file, custom_token(ALLOWED, allowed=True))
    pc.locator(f'#doc-rows .doc-row[data-id="{ids["old"]}"]').wait_for(timeout=20_000)
    assert pc.inner_text('#doc-list h1') == f'{title} 목록'
    assert pc.inner_text('#doc-new') == f'새 {noun}'
    shown = [i for i in pc.eval_on_selector_all('#doc-rows .doc-row', 'els => els.map(e => e.dataset.id)')
             if i in ids.values()]
    assert shown == [ids['new'], ids['old']]                    # 최근 고친 것이 위, 다른 종류는 없음
    row = pc.inner_text(f'#doc-rows .doc-row[data-id="{ids["new"]}"]')
    if kind == 'daily-schedule':                                # 일정표 줄 = 날짜(요일) · 건수 (금액 없음)
        assert '가짜동 새 문중' in row and '2명' in row and '10월 16일 고침' in row
        return
    assert '2026년 10월 16일' in row and '2,000원' in row and '10월 16일 고침' in row
    assert ('2명' if kind == 'staff-pay' else '가짜동 새 문중') in row


def test_daily_list_sorted_by_schedule_date(pc, repo_url, custom_token, test_db, made):
    """일정표 목록만 일정 날짜 순 — 늦은 날짜가 위, 날짜를 못 읽는 것은 맨 위, 같은 날짜면 최근에 고친 것이 위 (2026-11-18 보완 6번).
    전에는 고친 순이라 지난주 일정표를 고치면 맨 위로 왔다. 다른 서류 목록이 고친 순 그대로인 것은 test_icon_opens_list_sorted_by_updated."""
    utc = datetime.timezone.utc
    seeds = {                                                       # (구분값, 고친 시각) — 고친 순이면 nov10 · nov19b · nov19a · nodate
        'nov10': ('2026년 11월 10일 (화)', datetime.datetime(2026, 11, 17, 5, tzinfo=utc)),
        'nov19a': ('2026년 11월 19일 (목)', datetime.datetime(2026, 11, 15, 5, tzinfo=utc)),
        'nov19b': ('2026년 11월 19일 (목)', datetime.datetime(2026, 11, 16, 5, tzinfo=utc)),
        'nodate': ('날짜 미정', datetime.datetime(2026, 11, 1, 5, tzinfo=utc)),
    }
    ids = {}
    for name, (lab, upd) in seeds.items():
        ids[name] = 'docs-' + uuid.uuid4().hex[:8]
        test_db.collection('docs').document(ids[name]).set(dict(kind='daily-schedule', html='<p>가짜</p>', label=lab, issue=lab,
                                                                 total='', count='1건', updatedAt=upd))
        made.append(ids[name])
    open_list(pc, repo_url, DAILY, custom_token(ALLOWED, allowed=True))
    for i in ids.values():
        pc.locator(f'#doc-rows .doc-row[data-id="{i}"]').wait_for(timeout=20_000)
    shown = [i for i in pc.eval_on_selector_all('#doc-rows .doc-row', 'els => els.map(e => e.dataset.id)') if i in ids.values()]
    assert shown == [ids['nodate'], ids['nov19b'], ids['nov19a'], ids['nov10']]


@pytest.mark.parametrize(PAGE_ARGS, PAGES)
def test_new_doc_creates_one_and_opens_it(pc, repo_url, custom_token, test_db, made, kind, file, noun, title, send,
                                          label, edit_sel):
    open_list(pc, repo_url, file, custom_token(ALLOWED, allowed=True))
    doc_id = new_doc(pc, made)
    snap = wait_db(test_db.collection('docs').document(doc_id), lambda s: s.exists)
    doc = snap.to_dict()
    assert doc['kind'] == kind
    assert doc['label'] == expected_label(label)
    if kind == 'daily-schedule':
        assert doc['issue'] == doc['label']                     # 일정표는 일정 날짜가 곧 발행일 칸
    else:
        assert doc['issue'] == ('' if kind == 'sije-worksheet' else today_kr())   # 작업지시서는 발행일 칸이 없다 → 봉행 일시(빈 칸)
    assert len(doc['html']) > 1000 and doc['createdAt'] is not None
    assert pc.locator('.sheet').is_visible()


@pytest.mark.parametrize(PAGE_ARGS, PAGES)
def test_untouched_new_doc_is_removed_on_list(pc, repo_url, custom_token, test_db, made, kind, file, noun, title, send,
                                              label, edit_sel):
    """'새 서류' 만 누르고 한 글자도 안 고친 채 목록으로 가면 그 빈 서류는 지운다
    (사장님 10-26: 열었다 닫기만 해도 빈 알바비 지급내역서가 목록에 남음)."""
    open_list(pc, repo_url, file, custom_token(ALLOWED, allowed=True))
    ref = test_db.collection('docs').document(new_doc(pc, made))
    wait_db(ref, lambda s: s.exists)
    pc.click('#btn-list')
    wait_view(pc, 'list')
    wait_db(ref, lambda s: not s.exists)


def test_edited_new_doc_is_kept_on_list(pc, repo_url, custom_token, test_db, made):
    """한 글자라도 고쳤으면 목록으로 가도 남는다."""
    open_list(pc, repo_url, 'staff-pay.html', custom_token(ALLOWED, allowed=True))
    ref = test_db.collection('docs').document(new_doc(pc, made))
    pc.click('#btn-edit')
    set_text(pc, '[data-k="memo"]', '가짜 전달 메모')
    pc.click('#btn-list')
    wait_view(pc, 'list')
    wait_db(ref, lambda s: s.exists and '가짜 전달 메모' in s.get('html'))
    time.sleep(2)
    assert ref.get().exists


def test_untouched_new_doc_is_removed_when_page_closes(pc, repo_url, custom_token, test_db, made):
    """창을 닫아도(목록 단추 없이 떠남) 빈 새 서류는 지운다 — 지우기가 기기에 남았다가 다음에 열 때 올라가도 된다."""
    token = custom_token(ALLOWED, allowed=True)
    open_list(pc, repo_url, 'staff-pay.html', token)
    ref = test_db.collection('docs').document(new_doc(pc, made))
    wait_db(ref, lambda s: s.exists)
    pc.goto('about:blank')                                   # 떠남 (pagehide)
    open_list(pc, repo_url, 'staff-pay.html', token)         # 다음에 목록을 연다
    wait_db(ref, lambda s: not s.exists)


@pytest.mark.parametrize(PAGE_ARGS, PAGES)
def test_edit_on_phone_appears_on_pc_without_reload(pc, phone, repo_url, custom_token, test_db, made, kind, file, noun,
                                                    title, send, label, edit_sel):
    token = custom_token(ALLOWED, allowed=True)
    open_list(pc, repo_url, file, token)
    doc_id = new_doc(pc, made)
    open_doc(phone, repo_url, file, doc_id, token)
    phone.click('#btn-edit')
    set_text(phone, edit_sel, '가짜동 고친 문중')
    phone.click('#btn-edit')                                    # 편집 완료
    pc.locator(edit_sel, has_text='가짜동 고친 문중').wait_for(timeout=15_000)
    wait_db(test_db.collection('docs').document(doc_id), lambda s: '가짜동 고친 문중' in s.get('html'))


@pytest.mark.parametrize(PAGE_ARGS, PAGES)
def test_toolbar_has_list_instead_of_reset(pc, repo_url, custom_token, made, kind, file, noun, title, send, label,
                                           edit_sel):
    open_list(pc, repo_url, file, custom_token(ALLOWED, allowed=True))
    new_doc(pc, made)
    labels = [t.strip() for t in pc.locator('.toolbar button:visible').all_inner_texts()]
    assert labels == ['편집', '파일로 저장', send, '복사', '인쇄 · PDF', '목록']
    pc.click('#btn-list')
    wait_view(pc, 'list')
    assert 'id=' not in pc.url


@pytest.mark.parametrize(PAGE_ARGS, PAGES)
def test_delete_asks_then_removes_and_returns_to_list(pc, repo_url, custom_token, test_db, made, kind, file, noun,
                                                      title, send, label, edit_sel):
    open_list(pc, repo_url, file, custom_token(ALLOWED, allowed=True))
    doc_id = new_doc(pc, made)
    ref = test_db.collection('docs').document(doc_id)
    wait_db(ref, lambda s: s.exists)
    asked = []

    def answer(d, ok):
        asked.append(d.message)
        d.accept() if ok else d.dismiss()

    pc.once('dialog', lambda d: answer(d, False))
    pc.click('#doc-del')
    assert asked == [f'정말 지울까요? 지운 {noun}는 되살릴 수 없습니다.']
    assert pc.evaluate('document.body.dataset.docView') == 'doc' and ref.get().exists
    pc.once('dialog', lambda d: answer(d, True))
    pc.click('#doc-del')
    wait_view(pc, 'list')
    wait_db(ref, lambda s: not s.exists)


@pytest.mark.parametrize(PAGE_ARGS, PAGES)
def test_row_delete_asks_first(pc, repo_url, custom_token, made, kind, file, noun, title, send, label, edit_sel):
    """줄 ✕ · '줄 삭제' 는 묻고 지운다 — 묻지 않을 때 첫 줄 ✕ 를 두 번 누르면 올라온 아랫줄까지 지워졌다
    (사장님 10-24, 시제견적서 과실 · 조과와 포 · 혜 · 나물이 함께 사라짐). 일일 일정표도 같다 — 처음 고칠 때 빠졌었다(10-24 저녁)."""
    open_list(pc, repo_url, file, custom_token(ALLOWED, allowed=True))
    new_doc(pc, made)
    pc.click('#btn-edit')
    open_more(pc)
    tested = []
    for sel, msg in (('tr.item', '이 항목을 삭제할까요?'), ('.jrow', '이 줄을 삭제할까요?')):
        x = pc.locator(f'{sel} .btn-del')
        if x.count() == 0:
            continue
        rows = pc.locator(sel).count()
        asked = []

        def answer(d, ok):
            asked.append(d.message)
            d.accept() if ok else d.dismiss()

        pc.once('dialog', lambda d: answer(d, False))
        x.first.click()
        assert asked == [msg] and pc.locator(sel).count() == rows          # 아니오 → 그대로
        pc.once('dialog', lambda d: answer(d, True))
        x.first.click()
        assert pc.locator(sel).count() == rows - 1                         # 예 → 한 줄만
        tested.append(sel)
    assert tested[:1] == ['tr.item']      # 음식 구성 줄(.jrow)은 옛 행사견적서 · 작업지시서에만 있어 새 서류에서는 건너뛴다


@pytest.mark.parametrize(PAGE_ARGS, PAGES)
def test_missing_doc_shows_not_found_with_list_button(pc, repo_url, custom_token, kind, file, noun, title, send, label,
                                                      edit_sel):
    pc.goto(f'{repo_url}{file}?id=docs-none-{uuid.uuid4().hex[:6]}&testToken={custom_token(ALLOWED, allowed=True)}')
    wait_view(pc, 'missing')
    assert pc.get_by_text('서류를 찾을 수 없습니다').is_visible()
    pc.click('#doc-back')
    wait_view(pc, 'list')


@pytest.mark.parametrize(PAGE_ARGS, PAGES)
def test_page_works_when_font_and_cdn_servers_never_answer(pc, kind, file, noun, title, send, label, edit_sel,
                                                           repo_url):
    """신호가 약해 글꼴(구글 · jsdelivr) · 사진 만들기 부품(cdnjs)이 안 와도 화면은 떠야 한다 (검토 I1, 1단계 I4 와 같은 종류)."""
    for host in ('**/fonts.googleapis.com/**', '**/fonts.gstatic.com/**', '**/cdn.jsdelivr.net/**',
                 '**/cdnjs.cloudflare.com/**'):
        pc.route(host, lambda route: None)                      # 답을 영영 안 준다
    pc.goto(f'{repo_url}{file}', wait_until='commit')
    pc.get_by_role('button', name='구글로 로그인').wait_for(timeout=8_000)


# ---------- 종류별 합계 ----------

def test_statement_qty_price_updates_total_summary(pc, repo_url, custom_token, test_db, made):
    open_list(pc, repo_url, 'statement.html', custom_token(ALLOWED, allowed=True))
    doc_id = new_doc(pc, made)
    pc.click('#btn-edit')
    set_text(pc, '[data-k="qty"]', '2')
    set_text(pc, '[data-k="price"]', '50000')
    pc.click('#btn-edit')
    wait_db(test_db.collection('docs').document(doc_id), lambda s: s.get('total') == '110,000')   # 100,000 + 세액 10%


def test_worksheet_list_date_is_bonghaeng_ilsi(pc, repo_url, custom_token, test_db, made):
    """작업지시서에는 발행일이 없다 — 목록 날짜 자리에 봉행 일시를 쓴다."""
    open_list(pc, repo_url, 'sije-worksheet.html', custom_token(ALLOWED, allowed=True))
    doc_id = new_doc(pc, made)
    pc.click('#btn-edit')
    set_text(pc, '.brief-row:has(dt:text-is("봉행 일시")) dd', '2026년 11월 21일 (토) 오전 10시')
    pc.click('#btn-edit')
    wait_db(test_db.collection('docs').document(doc_id), lambda s: s.get('issue') == '2026년 11월 21일 (토) 오전 10시')


def test_staff_pay_row_updates_count_and_total_summary(pc, repo_url, custom_token, test_db, made):
    open_list(pc, repo_url, 'staff-pay.html', custom_token(ALLOWED, allowed=True))
    doc_id = new_doc(pc, made)
    pc.click('#btn-edit')
    set_text(pc, '[data-k="pay"]', '150000')
    pc.click('#btn-edit')
    wait_db(test_db.collection('docs').document(doc_id),
            lambda s: s.get('count') == '1명' and s.get('total') == '150,000')


def test_staff_pay_paydate_is_first_and_big(pc, repo_url, custom_token, made):
    """지급일은 서류 맨 위 첫 줄에 크게 — 새 지급내역서는 오늘 날짜(요일)로 채워 둔다 (사장님 2026-10-25)."""
    open_list(pc, repo_url, 'staff-pay.html', custom_token(ALLOWED, allowed=True))
    new_doc(pc, made)
    assert pc.evaluate("document.querySelector('article.sheet').firstElementChild.className") == 'pay-date'
    assert pc.text_content('[data-k="paydate"]').strip() == day_label(datetime.date.today())
    size = pc.evaluate("""parseFloat(getComputedStyle(document.querySelector('[data-k="paydate"]')).fontSize)""")
    title = pc.evaluate("parseFloat(getComputedStyle(document.querySelector('.doc-title')).fontSize)")
    assert size > title                                    # 제목 '알바비 지급내역서' 보다 크게


def test_staff_pay_add_row_puts_cursor_in_name(phone, repo_url, custom_token, made):
    """'줄 추가' 를 누르면 새 줄의 이름 칸에 커서 — 휴대폰은 이름 칸이 맨 위라, 날짜 칸으로 가면 밑으로 내려갔다 (사장님 2026-10-26)."""
    open_list(phone, repo_url, 'staff-pay.html', custom_token(ALLOWED, allowed=True))
    new_doc(phone, made)
    phone.click('#btn-edit')
    phone.click('tr.addrow button')
    assert phone.evaluate("""(() => { const a = document.activeElement, rows = document.querySelectorAll('tr.item');
        return [a.dataset.f || a.tagName, a.closest('tr.item') === rows[rows.length - 1]]; })()""") == ['name', True]


def pay_fill(page, n):
    """알바비 편집 중: 줄을 n 개로 늘려 가짜 사람으로 채운다 — 일당은 150,000, 마지막 사람만 110,000."""
    while page.evaluate("document.querySelectorAll('tr.item').length") < n:
        page.click('tr.addrow button')
    page.evaluate("""(n) => document.querySelectorAll('tr.item').forEach((tr, i) => {
        const k = String(i + 1).padStart(4, '0');
        const v = { name: '가짜' + (i + 1), tel: '010-0000-' + k, date: '10/31 (금)', event: '가짜시 시제 출장',
                    acct: '가짜은행 000-0000-' + k, pay: i === n - 1 ? '110000' : '150000' };
        for (const [f, t] of Object.entries(v)) {
            const e = tr.querySelector(f === 'pay' ? '[data-k="pay"]' : `[data-f="${f}"]`);
            e.textContent = t;
            e.dispatchEvent(new Event('input', { bubbles: true }));
            e.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));
        }
    })""", n)


def test_staff_pay_photo_is_phone_cards(pc, repo_url, custom_token, made, tmp_path):
    """사진은 일일 일정표처럼 휴대폰 카드 묶음 — 폭 1080 · 9:16 안, 첫 장에 제목 · 지급일, 사람마다 카드, 끝에 인원 · 총 지급액.
    상호 · 도장 · 문서번호 · 작성일자는 넣지 않는다 (사장님 2026-10-26 — 휴대폰 폭 그대로 찍은 한 장이 카톡에서 길쭉했다)."""
    open_list(pc, repo_url, 'staff-pay.html', custom_token(ALLOWED, allowed=True))
    new_doc(pc, made)
    pc.click('#btn-edit')
    pay_fill(pc, 3)
    pc.click('#btn-edit')
    watch_shots(pc, 'root.innerText')
    names, shots, sizes = save_pages(pc, tmp_path)
    assert names == [f'알바비지급내역서_{datetime.date.today():%Y-%m-%d}.png'], names
    assert shots == [[1, 2, 3]], shots
    assert sizes[0][0] == 1080 and sizes[0][1] / sizes[0][0] <= 16 / 9 * 1.03, sizes
    text = pc.evaluate('window.__shots[0]')
    for s in ('푸드벨 알바비 지급내역서', day_label(datetime.date.today()), '1번 · 가짜1 · 150,000원', '010-0000-0001',
              '10/31 (금) 가짜시 시제 출장', '가짜은행 000-0000-0001', '3번 · 가짜3 · 110,000원', '인원 3명', '410,000원', '모두 계좌이체'):
        assert s in text, s
    for s in ('010-5353-3477', '전통 제례', '문서번호', '작성일자'):
        assert s not in text, s


def test_staff_pay_many_people_split_into_pages(phone, repo_url, custom_token, made, tmp_path):
    """열 명이면 사진이 장마다 나뉜다 — 어느 장도 9:16 보다 길지 않고, 한 사람이 두 장에 갈리지 않는다.
    제목은 첫 장에만, 인원 · 총 지급액은 마지막 장에만. 휴대폰에서 보내도 폭 1080 (전에는 휴대폰 폭 그대로 한 장)."""
    open_list(phone, repo_url, 'staff-pay.html', custom_token(ALLOWED, allowed=True))
    new_doc(phone, made)
    phone.click('#btn-edit')
    pay_fill(phone, 10)
    phone.click('#btn-edit')
    watch_shots(phone, 'root.innerText')
    names, shots, sizes = save_pages(phone, tmp_path)
    assert len(names) >= 2 and names[0].endswith('_1.png') and names[1].endswith('_2.png'), names
    assert sum(shots, []) == list(range(1, 11)), shots
    for w, h in sizes:
        assert w == 1080 and h / w <= 16 / 9 * 1.03, sizes
    texts = phone.evaluate('window.__shots')
    assert '푸드벨 알바비 지급내역서' in texts[0] and all('푸드벨 알바비 지급내역서' not in t for t in texts[1:]), texts
    assert '총 지급액 1,460,000원' in texts[-1] and all('총 지급액' not in t for t in texts[:-1]), texts
    assert all(f'{i + 1}/{len(names)}' in t for i, t in enumerate(texts)), texts


def test_staff_pay_send_asks_about_private_info(pc, repo_url, custom_token, made):
    """'직원에게 보내기'는 사진을 만들기 전에 전화번호 · 계좌가 담긴다고 한 번 묻는다 — 아니오면 사진을 만들지 않고 단추가 돌아온다
    (사장님 2026-11-01, 보완 알바비 2). 일당이 비었을 때의 물음이 먼저고 이 물음은 그 뒤다."""
    open_list(pc, repo_url, 'staff-pay.html', custom_token(ALLOWED, allowed=True))
    new_doc(pc, made)
    pc.click('#btn-edit')
    pay_fill(pc, 1)                                                                       # 일당이 있으니 일당 물음은 안 뜬다
    pc.click('#btn-edit')
    asked = []
    pc.once('dialog', lambda d: (asked.append(d.message), d.dismiss()))
    pc.click('#btn-send')
    pc.wait_for_timeout(800)
    assert len(asked) == 1 and '전화번호·계좌가 담깁니다' in asked[0], asked   # 앞에 '지급일 … 로 보냅니다' 한 줄이 붙어도(1단계) 물음은 하나
    assert pc.locator('#btn-send').inner_text() == '직원에게 보내기' and pc.locator('#btn-send').is_enabled()


def test_list_search_filters_loaded_rows(pc, repo_url, custom_token, test_db, made):
    """목록 검색 글상자 — 이미 읽어 온 줄 안에서 손님 · 날짜 글자로 거른다(서버에 다시 묻지 않음), 공백은 무시, 비우면 전부
    (사장님 2026-11-01, 공통 11). 글상자는 누르는 자리 44px 이상."""
    utc = datetime.timezone.utc
    seeds = {
        'a': dict(kind='statement', html='<p>가짜</p>', label='가짜동 매화 문중', issue='2026년 10월 15일', total='1,000',
                  updatedAt=datetime.datetime(2026, 10, 15, 5, tzinfo=utc)),
        'b': dict(kind='statement', html='<p>가짜</p>', label='가짜동 소나무 문중', issue='2026년 10월 16일', total='2,000',
                  updatedAt=datetime.datetime(2026, 10, 16, 5, tzinfo=utc)),
    }
    ids = {}
    for name, data in seeds.items():
        ids[name] = 'docs-' + uuid.uuid4().hex[:8]
        test_db.collection('docs').document(ids[name]).set(data)
        made.append(ids[name])
    open_list(pc, repo_url, 'statement.html', custom_token(ALLOWED, allowed=True))
    pc.locator(f'#doc-rows .doc-row[data-id="{ids["a"]}"]').wait_for(timeout=20_000)
    assert pc.locator('#doc-search').bounding_box()['height'] >= 44

    def shown():
        return [i for i in pc.eval_on_selector_all('#doc-rows .doc-row', 'els => els.map(e => e.dataset.id)') if i in ids.values()]

    pc.fill('#doc-search', '매화')
    assert shown() == [ids['a']]
    pc.fill('#doc-search', '2026년10월16일')                                   # 공백 무시 — 날짜로도
    assert shown() == [ids['b']]
    pc.fill('#doc-search', '없는 손님')
    assert shown() == [] and pc.locator('#doc-empty').is_visible()
    pc.fill('#doc-search', '')
    assert shown() == [ids['b'], ids['a']]                                       # 비우면 전부, 최근 고친 순 그대로


# ---------- 시제 견적서 ----------

QUOTE = dict(file='sije-quote.html', sel='.brief-row dd span[data-edit]')


def test_supply_updates_total_summary(pc, repo_url, custom_token, test_db, made):
    open_list(pc, repo_url, QUOTE['file'], custom_token(ALLOWED, allowed=True))
    doc_id = new_doc(pc, made)
    pc.click('#btn-edit')
    set_text(pc, '[data-k="supply"]', '1000000')
    pc.click('#btn-edit')
    wait_db(test_db.collection('docs').document(doc_id), lambda s: s.get('total') == '1,100,000')


@pytest.mark.parametrize('file, sel, typed, shown', [
    ('staff-pay.html', 'tr.item [data-k="pay"]', '15만', '150,000'),
    ('statement.html', 'tr.item [data-k="price"]', '1만5천', '15,000'),
    ('sije-quote.html', '[data-k="supply"]', '35만', '350,000'),
    ('event-quote.html', '[data-k="supply"]', '120만', '1,200,000'),
    ('sije-quote.html', '[data-k="supply"]', '350,000', '350,000'),    # 쉼표 숫자는 그대로 — 바뀌면 안 되는 쪽(음성 대조군)
    ('staff-pay.html', 'tr.item [data-k="pay"]', '150000', '150,000'),
])
def test_num_cell_reads_man_unit_like_daily_schedule(pc, repo_url, custom_token, made, file, sel, typed, shown):
    """금액 칸에 '15만' · '1만5천' 을 치면 칸을 떠날 때 150,000 · 15,000 — 일정표 단가 읽기(js/docs/amount.js)와 같게 (사장님 2026-10-30).
    전에는 숫자만 남겨 '15만' 이 15 가 됐다. 알바비는 총 지급액도 그 값."""
    open_list(pc, repo_url, file, custom_token(ALLOWED, allowed=True))
    new_doc(pc, made)
    pc.click('#btn-edit')
    set_text(pc, sel, typed)
    pc.keyboard.press('Tab')
    assert text_of(pc, sel) == shown
    assert pc.get_attribute(sel, 'data-raw') == shown.replace(',', '')
    if file == 'staff-pay.html':
        assert text_of(pc, '[data-k="total"]') == shown


def save_photo(page, tmp_path, where):
    """'파일로 저장' 사진을 tmp_path/<where>.png 로 받아 그 경로."""
    page.wait_for_function("typeof html2canvas === 'function'", timeout=20_000)
    page.once('dialog', lambda d: d.accept())                  # 금액이 비어 있어도 저장
    with page.expect_download(timeout=60_000) as d:
        page.click('#btn-save-file')
    path = tmp_path / f'{where}.png'
    d.value.save_as(path)
    return path


PAPER_DOCS = ['sije-quote.html', 'event-quote.html', 'statement.html', 'sije-worksheet.html']   # 사진이 종이(A4) 모양인 서류


def tabular_in_photo(page):
    """'파일로 저장' 사진을 그리는 사본(html2canvas)에 숫자 폭 맞춤(tabular-nums)이 남은 요소 수."""
    page.wait_for_function("typeof html2canvas === 'function'", timeout=20_000)
    page.evaluate("""() => { window.__tabular = null; const o = window.html2canvas;
        window.html2canvas = (el, opt) => o(el, { ...opt, onclone: async (d, ref) => { if (opt.onclone) await opt.onclone(d, ref);
            const w = d.defaultView;
            window.__tabular = [...d.querySelectorAll('*')].filter((e) => w.getComputedStyle(e).fontVariantNumeric.includes('tabular')).length; } }); }""")
    page.once('dialog', lambda d: d.accept())                  # 금액이 비어 있어도 저장
    with page.expect_download(timeout=60_000):
        page.click('#btn-save-file')
    return page.evaluate('window.__tabular')


@pytest.mark.parametrize('file', PAPER_DOCS)
def test_doc_photo_draws_numbers_without_tabular_gaps(pc, repo_url, custom_token, made, file):
    """사진에서는 숫자 폭 맞춤(tabular-nums)을 끈다 — html2canvas 가 자리는 맞춘 폭으로 잡고 글자는 보통 폭으로 그려
    'FB-20261026 -1054', '2026년 10 월 26일' 처럼 숫자 사이에 틈이 생겼다 (사장님 2026-10-26). 화면 · 인쇄는 그대로."""
    open_list(pc, repo_url, file, custom_token(ALLOWED, allowed=True))
    new_doc(pc, made)
    assert pc.evaluate("[...document.querySelectorAll('*')].some((e) => getComputedStyle(e).fontVariantNumeric.includes('tabular'))")   # 화면은 그대로 (대조)
    assert tabular_in_photo(pc) == 0


@pytest.mark.parametrize('file', PAPER_DOCS)
def test_doc_photo_on_phone_is_paper_like_pc(pc, phone, repo_url, custom_token, made, tmp_path, file):
    """같은 서류를 PC 와 휴대폰에서 사진으로 — 휴대폰 사진도 PC 와 똑같은 종이(A4) 모양 한 장.
    전에는 휴대폰 폭 그대로 찍혀 세로가 가로의 5배쯤으로 길쭉했고(사장님 2026-10-26), 거래명세서는 PC 폭으로 그려도
    휴대폰 표의 칸 이름(::before)이 끼어 표가 깨졌다 — 그래서 크기만이 아니라 그림이 같은지 본다."""
    from PIL import Image, ImageChops
    open_list(pc, repo_url, file, custom_token(ALLOWED, allowed=True))
    doc_id = new_doc(pc, made)
    a = Image.open(save_photo(pc, tmp_path, 'pc')).convert('RGB')
    open_doc(phone, repo_url, file, doc_id, custom_token(ALLOWED, allowed=True))
    b = Image.open(save_photo(phone, tmp_path, 'phone')).convert('RGB')
    assert a.height / a.width < 2, a.size                      # 종이 모양 (행사견적서는 양식이 길어 조금 더 길다)
    assert a.width == 1278, a.size                             # 폭 800 으로 그림 = 서류 칸 752 × 1.7배 — 휴대폰에서 글자가 1280 폭(1496)보다 1.2배 크게 (사장님 10-26)
    assert b.size == a.size, (b.size, a.size)
    assert ImageChops.difference(a, b).getbbox() is None, ImageChops.difference(a, b).getbbox()


def test_tier_fills_rows_by_name_even_after_a_row_is_deleted(pc, repo_url, custom_token, made):
    """수량 단추는 줄 이름으로 채운다 — 윗줄부터 차례로 채우면 지운 줄이 있을 때 한 칸씩 밀렸다
    (사장님 10-24: 탕 3종에 '3개', 적 · 전에 '500g'). 없는 줄은 알림에 적는다."""
    open_list(pc, repo_url, QUOTE['file'], custom_token(ALLOWED, allowed=True))
    new_doc(pc, made)
    pc.click('#btn-edit')
    pc.once('dialog', lambda d: d.accept())
    pc.locator('tbody[data-group] tr.item .btn-del').first.click()              # 과실 · 조과 지움
    pc.click('.tier-btn[data-tier="basic"]')
    qty = pc.evaluate("""() => Object.fromEntries([...document.querySelector('tbody[data-group]').querySelectorAll('tr.item')]
        .map(r => [r.querySelector('.item-name').textContent.trim(),
                   r.querySelector('td[data-label="수량"] span[data-edit]').textContent.trim()]))""")
    assert qty == {'포 · 혜 · 나물': '500g', '탕 3종': '1식', '적 · 전': '6개', '반 · 갱 · 면': '1'}
    assert '과실 · 조과' in pc.text_content('#toast')


@pytest.mark.parametrize(PAGE_ARGS, PAGES)
def test_remote_change_shows_at_once_while_editing(pc, repo_url, custom_token, test_db, made, kind, file, noun, title,
                                                   send, label, edit_sel):
    """편집을 켜 둔 채라도 이 기기에 안 올린 글자가 없으면 다른 기기 고침이 바로 보이고, 편집을 이어 할 수 있다
    (사장님 결정 2026-10-17 — 전에는 편집을 끝낼 때까지 기다려서, 켜 둔 채 치면 다른 기기 고침을 덮었다)."""
    open_list(pc, repo_url, file, custom_token(ALLOWED, allowed=True))
    doc_id = new_doc(pc, made)
    ref = test_db.collection('docs').document(doc_id)
    pc.click('#btn-edit')
    set_text(pc, edit_sel, 'PC 첫 글자')
    html = wait_db(ref, lambda s: 'PC 첫 글자' in s.get('html')).get('html')       # 다 올라갔다
    ref.update({'html': html.replace('PC 첫 글자', '다른기기 고침'), 'updatedAt': firestore.SERVER_TIMESTAMP})
    pc.locator(edit_sel, has_text='다른기기 고침').wait_for(timeout=10_000)
    assert pc.evaluate("document.body.classList.contains('editing')")            # 편집은 켜진 그대로
    set_text(pc, edit_sel, '이어서 고침')                                          # 칸이 다시 고칠 수 있어야 들어간다
    pc.click('#btn-edit')
    wait_db(ref, lambda s: '이어서 고침' in s.get('html') and '다른기기 고침' not in s.get('html'))


def test_remote_change_does_not_erase_text_being_typed(pc, repo_url, custom_token, test_db, made):
    """Review Focus 1 — 한창 치는 중(아직 안 올라간 글자가 있음)에 다른 기기 고침이 와도 치던 글자는 안 지워지고 이 기기 것이 남는다."""
    open_list(pc, repo_url, QUOTE['file'], custom_token(ALLOWED, allowed=True))
    doc_id = new_doc(pc, made)
    ref = test_db.collection('docs').document(doc_id)
    sel = QUOTE['sel']
    pc.click('#btn-edit')
    set_text(pc, sel, '시작')
    html = wait_db(ref, lambda s: '시작' in s.get('html')).get('html')

    def other_device():
        time.sleep(1.0)
        ref.update({'html': html.replace('시작', '다른기기 고침'), 'updatedAt': firestore.SERVER_TIMESTAMP})

    t = threading.Thread(target=other_device)
    t.start()
    pc.keyboard.type(' 가나다라마바사아자차카타파하', delay=150)   # 0.8초보다 촘촘히 치는 동안 다른 기기 고침이 온다
    t.join()
    pc.click('#btn-edit')
    assert pc.inner_text(sel) == '시작 가나다라마바사아자차카타파하'
    wait_db(ref, lambda s: '시작 가나다라마바사아자차카타파하' in s.get('html') and '다른기기 고침' not in s.get('html'))


def test_edit_done_saves_at_once(pc, repo_url, custom_token, test_db, made):
    """편집 완료를 누르면 모으지 않고 바로 올린다 — 그 0.8초 사이에 다른 기기 고침이 오면 마지막 글자가 사라졌다 (검토 M1)."""
    open_list(pc, repo_url, QUOTE['file'], custom_token(ALLOWED, allowed=True))
    doc_id = new_doc(pc, made)
    ref = test_db.collection('docs').document(doc_id)
    pc.click('#btn-edit')
    set_text(pc, QUOTE['sel'], '바로 올라갈 글자')
    start = time.time()
    pc.click('#btn-edit')
    wait_db(ref, lambda s: '바로 올라갈 글자' in s.get('html'), timeout=5)
    assert time.time() - start < 0.75, f'{time.time() - start:.2f}초 — 모아 올리기(0.8초)를 기다렸다'


def test_delete_does_not_flash_missing(pc, repo_url, custom_token, test_db, made):
    """지우기를 확인하면 바로 목록으로 — '서류를 찾을 수 없습니다' 가 잠깐도 뜨지 않는다 (검토 M2)."""
    open_list(pc, repo_url, QUOTE['file'], custom_token(ALLOWED, allowed=True))
    doc_id = new_doc(pc, made)
    wait_db(test_db.collection('docs').document(doc_id), lambda s: s.exists)
    pc.evaluate("""() => new MutationObserver(() => sessionStorage.setItem('views',
        (sessionStorage.getItem('views') || '') + ' ' + document.body.dataset.docView))
        .observe(document.body, { attributes: true, attributeFilter: ['data-doc-view'] })""")
    pc.once('dialog', lambda d: d.accept())
    pc.click('#doc-del')
    wait_view(pc, 'list')
    assert 'missing' not in (pc.evaluate("sessionStorage.getItem('views')") or '')


def test_typing_then_leaving_page_saves(pc, repo_url, custom_token, test_db, made):
    """Review Focus 2 — 치자마자(모아 올리기 전) 화면을 끄거나 앱을 바꿔도 저장된다.
    화면은 살아 있고 '숨김' 신호만 온다 — 1단계 내역서 시험(test_leaving_the_page_saves_the_field_being_typed)과 같은 방법."""
    open_list(pc, repo_url, QUOTE['file'], custom_token(ALLOWED, allowed=True))
    doc_id = new_doc(pc, made)
    pc.click('#btn-edit')
    set_text(pc, QUOTE['sel'], '떠나기 직전 글자')
    pc.evaluate("window.dispatchEvent(new Event('pagehide'))")
    wait_db(test_db.collection('docs').document(doc_id), lambda s: '떠나기 직전 글자' in s.get('html'), timeout=5)


def test_typing_then_list_button_saves(pc, repo_url, custom_token, test_db, made):
    """치자마자 '목록' 을 누르면 화면이 바뀌기 전에 올라가야 한다 (페이지가 넘어가면 보내던 것이 끊긴다)."""
    open_list(pc, repo_url, QUOTE['file'], custom_token(ALLOWED, allowed=True))
    doc_id = new_doc(pc, made)
    pc.click('#btn-edit')
    set_text(pc, QUOTE['sel'], '목록 누르기 직전')
    pc.click('#btn-list')
    wait_view(pc, 'list')
    pc.goto('about:blank')                                      # 목록 화면도 바로 닫는다
    wait_db(test_db.collection('docs').document(doc_id), lambda s: '목록 누르기 직전' in s.get('html'))


def test_old_local_draft_ignored_and_kept(pc, repo_url, custom_token, test_db, made):
    """Review Focus 3 — 기기에 남은 옛 '쓰던 한 장'은 안 섞이고, 지워지지도 않는다."""
    token = custom_token(ALLOWED, allowed=True)
    pc.goto(f'{repo_url}{QUOTE["file"]}')
    pc.evaluate("localStorage.setItem('foodbell-sije-quote-v4', '<p>옛초안글자</p>')")
    open_list(pc, repo_url, QUOTE['file'], token)
    doc_id = new_doc(pc, made)
    html = wait_db(test_db.collection('docs').document(doc_id), lambda s: s.exists).get('html')
    assert '옛초안글자' not in html
    assert pc.evaluate("localStorage.getItem('foodbell-sije-quote-v4')") == '<p>옛초안글자</p>'


def test_deleted_elsewhere_shows_missing_and_does_not_recreate(pc, repo_url, custom_token, test_db, made):
    """Review Focus 5 — 열어 둔 서류를 다른 기기에서 지우면 '찾을 수 없습니다', 이 기기 저장이 다시 만들지 않는다."""
    open_list(pc, repo_url, QUOTE['file'], custom_token(ALLOWED, allowed=True))
    doc_id = new_doc(pc, made)
    ref = test_db.collection('docs').document(doc_id)
    pc.click('#btn-edit')
    set_text(pc, QUOTE['sel'], '지워질 서류')
    wait_db(ref, lambda s: s.exists and '지워질 서류' in s.get('html'))
    pc.keyboard.type(' 마지막')                                 # 올리기 전에 지워진다
    ref.delete()
    wait_view(pc, 'missing', timeout=10_000)
    pc.goto('about:blank')
    time.sleep(5)
    assert not ref.get().exists


# ---------- 보기 명단(직원) — 일일 일정표 계획 Task 2 ----------

def test_viewer_sees_denied_on_other_kinds(pc, repo_url, custom_token):
    pc.goto(f'{repo_url}staff-pay.html?testToken={custom_token(VIEWER, allowed=False, viewer=True)}')
    pc.get_by_text('권한이 없습니다').wait_for(timeout=20_000)
    assert pc.locator('#doc-rows .doc-row').count() == 0


def test_body_role_marks_owner_and_viewer(pc, browser, repo_url, custom_token):
    """화면이 로그인한 사람의 자리를 안다 — 주인(allow)이면 owner, 보기 명단이면 viewer."""
    open_list(pc, repo_url, 'staff-pay.html', custom_token(ALLOWED, allowed=True))
    pc.wait_for_function("document.body.dataset.role === 'owner'", timeout=10_000)
    ctx, other = new_ctx(browser)
    try:
        other.goto(f'{repo_url}staff-pay.html?testToken={custom_token(VIEWER, allowed=False, viewer=True)}')
        other.wait_for_function("document.body.dataset.role === 'viewer'", timeout=20_000)
    finally:
        ctx.close()


# ---------- 일일 일정표 전용 (계획 Task 3) ----------

DAILY = 'daily-schedule.html'
DEFAULT_MEMO = ('추모공원(협력업체)은 회사에서 출발 전에 전화 · 화장은 시작 5분 후 전화 · 매장은 발인 5분 전에 팀장에게 전화'
                ' · 상주(직접주문)에게는 가게 출발 전에 전화')


def text_of(page, selector):
    return page.locator(selector).first.inner_text().strip()


def daily_new(page, repo_url, token, made):
    open_list(page, repo_url, DAILY, token)
    return new_doc(page, made)


def edit_cell(page, selector, text):
    """편집 중에 칸 하나를 바꾸고 칸을 떠난다 (빈 글자면 지운다)."""
    if text:
        set_text(page, selector, text)
    else:
        unfold_if_folded(page, selector)
        page.click(selector)
        page.keyboard.press('Control+A')
        page.keyboard.press('Backspace')
    page.keyboard.press('Tab')


@pytest.mark.parametrize('file,cell,box', [
    pytest.param('staff-pay.html', '[data-k="paydate"]', '.pay-date', id='staff-pay-paydate'),
    pytest.param('staff-pay.html', 'p.memo [data-k="memo"]', 'p.memo', id='staff-pay-memo'),
    pytest.param('staff-pay.html', 'tr.item td.acct', 'tr.item td.acct', id='staff-pay-acct'),             # 휴대폰에서만 숨김
    pytest.param('statement.html', '.closing-row [data-k="acct"]', '.closing-row:has([data-k="acct"])', id='statement-acct'),
    pytest.param('statement.html', 'tr.item td[data-label="비고"] span[data-edit]', 'tr.item td[data-label="비고"]',
                 id='statement-note'),                                                                    # 휴대폰에서만 숨김
])
def test_cleared_cell_hides_its_label(phone, repo_url, custom_token, made, file, cell, box):
    """쳤다가 다 지운 칸에 크롬이 <br> 을 남겨 :empty 가 안 맞았다 — 비면 숨는 줄이 보기 화면 · 사진 · 인쇄에 빈 채로 남고
    저장본에도 남았다 (일일 일정표 2026-10-21 에 고친 것과 같은 고장, 기록장 #39 · #82-3). 처음부터 빈 칸이 아니라 쳤다가 지운 칸으로 본다."""
    open_list(phone, repo_url, file, custom_token(ALLOWED, allowed=True))
    new_doc(phone, made)
    assert phone.evaluate('document.documentElement.clientWidth') == 390
    phone.click('#btn-edit')
    edit_cell(phone, cell, '가짜12')
    edit_cell(phone, cell, '')
    assert phone.locator(cell).first.evaluate('e => e.innerHTML') == ''
    phone.click('#btn-edit')
    assert phone.locator(box).first.is_hidden()


@pytest.fixture
def no_daily(test_db):
    """시험 프로젝트에 일정표가 하나도 없게 (이어받을 것이 없는 '맨 처음')."""
    for d in test_db.collection('docs').where('kind', '==', 'daily-schedule').stream():
        d.reference.delete()


def test_daily_weekday_follows_date(pc, repo_url, custom_token, test_db, made):
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="date"]', '2026년 10월 21일')
    assert text_of(pc, '[data-k="dow"]') == '(수)'
    edit_cell(pc, '[data-k="date"]', '2026년 2월 30일')            # 없는 날
    assert text_of(pc, '[data-k="dow"]') == ''
    edit_cell(pc, '[data-k="date"]', '날짜 미정')                  # 못 읽는 날짜 (연도 없는 날짜는 11-18 부터 읽는다 — test_daily_date_without_year_reads_nearest_day)
    assert text_of(pc, '[data-k="dow"]') == ''
    pc.click('#btn-edit')
    wait_db(test_db.collection('docs').document(doc_id), lambda s: s.get('label') == '날짜 미정')   # 목록 이름은 적힌 그대로


def test_daily_lunar_follows_date(pc, repo_url, custom_token, made):
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="date"]', '2026년 10월 21일')
    assert text_of(pc, '[data-k="lunar"]') == '음력 9월 11일'
    edit_cell(pc, '[data-k="date"]', '2026년 2월 30일')
    assert text_of(pc, '[data-k="lunar"]') == ''


def test_daily_fresh_date_rolls_over_year(pc, repo_url, custom_token, made):
    pc.clock.set_fixed_time(datetime.datetime(2026, 12, 31, 20, 0))
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    assert text_of(pc, '[data-k="date"]') == '2027년 1월 1일'
    assert text_of(pc, '[data-k="dow"]') == '(금)'


def test_daily_first_doc_gets_default_memo(pc, repo_url, custom_token, made, no_daily):
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    assert text_of(pc, '[data-k="memo"]') == DEFAULT_MEMO
    assert text_of(pc, '[data-k="order"]') == ''


def test_daily_new_doc_inherits_order_and_memo(pc, repo_url, custom_token, test_db, made, no_daily):
    token = custom_token(ALLOWED, allowed=True)
    first = daily_new(pc, repo_url, token, made)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="order"]', '가짜일 · 가짜이')
    edit_cell(pc, '[data-k="memo"]', '가짜 메모')
    pc.click('#btn-edit')
    wait_db(test_db.collection('docs').document(first), lambda s: '가짜 메모' in s.get('html'))
    pc.click('#btn-list')
    wait_view(pc, 'list')
    pc.locator(f'#doc-rows .doc-row[data-id="{first}"]').wait_for(timeout=15_000)
    new_doc(pc, made)
    assert text_of(pc, '[data-k="order"]') == '가짜일 · 가짜이'
    assert text_of(pc, '[data-k="memo"]') == '가짜 메모'
    assert text_of(pc, '[data-k="date"]') + ' ' + text_of(pc, '[data-k="dow"]') == expected_label('TOMORROW')


def test_daily_amount_from_typed_numbers(pc, repo_url, custom_token, made):
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="people"]', '60명')
    edit_cell(pc, 'tr.item [data-f="price"]', '15,000원')
    assert text_of(pc, 'tr.item [data-k="amt"]') == '60명 × 15,000원 = 900,000원'
    edit_cell(pc, 'tr.item [data-f="price"]', '')
    assert pc.locator('tr.item [data-k="amt"]').first.inner_text().strip() == ''
    assert pc.locator('tr.item [data-k="amt"]').first.is_hidden()


def test_daily_amount_reads_man_and_skips_ranges(pc, repo_url, custom_token, made):
    """설계서: 실제 주문은 단가를 ○만 으로 쓴다. 범위 · 숫자 둘은 금액을 만들지 않는다 (검토 I2)."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="people"]', '60명')
    edit_cell(pc, 'tr.item [data-f="price"]', '2만')
    assert text_of(pc, 'tr.item [data-k="amt"]') == '60명 × 20,000원 = 1,200,000원'
    edit_cell(pc, 'tr.item [data-f="people"]', '60~70명')
    assert text_of(pc, 'tr.item [data-k="amt"]') == '20,000원'   # 인원이 애매하면 곱하지 않고 단가만 (사장님 결정 2026-10-20)


def test_daily_bare_number_price_asks_for_unit(pc, repo_url, custom_token, test_db, made):
    """단가 칸에 단위(만 · 천 · 원) 없이 숫자만 적으면 금액을 짐작하지 않는다. 사장님이 '250' · '300' 을 25만 · 30만 뜻으로
    손으로 쳤는데 250원 · 300원으로 읽혀 직원 단톡방 사진에 나갔다(2026-10-21, 실제 값). 화면에는 빨간 글씨로 단위를 적으라고
    알리고, 사진 · 요약 글(옵시디언 사본)에는 넣지 않는다 — 사장님 결정 2026-10-21."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="work"]', '삼우제')
    amt = pc.locator('tr.item [data-k="amt"]').first
    for bare in ('250', '300', '15000'):
        edit_cell(pc, 'tr.item [data-f="price"]', bare)
        assert amt.inner_text().strip() == '단위를 적어 주세요(예: 25만)', bare
        assert 'warn' in (amt.get_attribute('class') or ''), bare
    edit_cell(pc, 'tr.item [data-f="people"]', '60명')              # 인원이 있어도 곱하지 않는다
    assert amt.inner_text().strip() == '단위를 적어 주세요(예: 25만)'
    # 직원 사진(카드) · 게시판은 rowsData() 의 글자로 만든다 — 거기에는 알림이 없다 (10-24 검토 반영: 사진은 카드, html.shot 없음)
    assert pc.evaluate("window.FoodbellDoc.rowsData().map((r) => r.amt)") == ['']
    pc.click('#btn-edit')
    ref = test_db.collection('docs').document(doc_id)
    wait_db(ref, lambda s: '삼우제' in (s.to_dict() or {}).get('text', ''))
    text = ref.get().to_dict()['text']
    assert '15,000원' not in text and '단위' not in text, text
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="people"]', '')
    edit_cell(pc, 'tr.item [data-f="price"]', '25만')                # 단위를 적으면 전처럼
    assert amt.inner_text().strip() == '250,000원'
    assert 'warn' not in (amt.get_attribute('class') or '')


def test_daily_comma_number_price_is_won(pc, repo_url, custom_token, made):
    """천 단위 쉼표를 찍은 숫자('350,000')는 원이 분명하다 — 사장님이 단가에 '350,000' 을 쳤는데 '단위를 적어 주세요' 가 되어
    사진 · 인쇄에 금액이 빠졌다(2026-10-21 실제 일정표). 쉼표 없는 숫자('250' · '15000')는 전처럼 단위를 묻는다 (대조)."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="work"]', '49재')
    amt = pc.locator('tr.item [data-k="amt"]').first
    for typed, want in (('350,000', '350,000원'), ('1,200,000', '1,200,000원')):
        edit_cell(pc, 'tr.item [data-f="price"]', typed)
        assert amt.inner_text().strip() == want, typed
        assert 'warn' not in (amt.get_attribute('class') or ''), typed
    for typed in ('250', '15000', '35,0000'):                     # 쉼표 없거나 쉼표 자리가 틀리면 단위를 묻는다
        edit_cell(pc, 'tr.item [data-f="price"]', typed)
        assert amt.inner_text().strip() == '단위를 적어 주세요(예: 25만)', typed
    edit_cell(pc, 'tr.item [data-f="people"]', '60명')
    edit_cell(pc, 'tr.item [data-f="price"]', '15,000')
    assert amt.inner_text().strip() == '60명 × 15,000원 = 900,000원'


def test_daily_paste_order_fills_empty_cells_only(pc, repo_url, custom_token, made):
    """'문자 붙여넣기' — 비어 있는 시간 · 단가만 채우고 이미 적힌 연락처는 그대로, 인원은 안 뽑고, 원문은 메모 끝에.
    단가만 있으면 사진의 금액 자리에 단가가 보인다 (사장님 결정 2026-10-20 · 표본 tools/sije_web/js-tests/fixtures/order-samples.json)."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="tel"]', '010-0000-9999')
    edit_cell(pc, 'tr.item [data-f="memo"]', '먼저 쓴 메모')
    order = '가짜상조\n가짜팔팀장 입니다 제사상 부탁드립니다\n08시20분 화장\n선산 도착시간\n약 11시\n가격은 35만\n상주 010-0000-0005'
    open_more(pc)
    pc.click('tr.item .btn-paste')
    pc.fill('#paste-text', order)
    pc.click('#paste-ok')
    assert text_of(pc, 'tr.item [data-f="tel"]') == '010-0000-9999'
    assert text_of(pc, 'tr.item [data-f="time"]') == '11시'
    assert text_of(pc, 'tr.item [data-f="price"]') == '350,000원'
    assert text_of(pc, 'tr.item [data-f="people"]') == ''
    memo = pc.locator('tr.item [data-f="memo"]').first.text_content()
    assert memo == '먼저 쓴 메모\n' + order, memo
    pc.click('#btn-edit')
    assert text_of(pc, 'tr.item [data-k="amt"]') == '350,000원'
    assert pc.locator('#paste-dlg').is_hidden()


def test_daily_doc_hooks_give_token_and_recent(pc, repo_url, custom_token, test_db, made):
    """'사진으로 채우기'(2026-11-03)가 쓰는 연결 고리 — 로그인 표(서버 기능이 주인인지 본다)와
    최근에 고친 일정표들(담당 · 장소 이름 목록). 최근에 고친 것이 먼저 온다."""
    token = custom_token(ALLOWED, allowed=True)
    ids = []
    for staff in ('가짜담당1', '가짜담당2'):
        doc_id = daily_new(pc, repo_url, token, made)
        pc.click('#btn-edit')
        edit_cell(pc, 'tr.item [data-f="staff"]', staff)
        pc.click('#btn-edit')
        wait_db(test_db.collection('docs').document(doc_id),
                lambda s, staff=staff: staff in (s.to_dict() or {}).get('html', ''))
        ids.append(doc_id)
    daily_new(pc, repo_url, token, made)                            # 새 일정표를 연 화면에서
    assert pc.evaluate('window.FoodbellDoc.idToken()') != ''
    recent = pc.evaluate('window.FoodbellDoc.recentDocs(20).then((r) => r.map((x) => ({ id: x.id, html: x.doc.html })))')
    got = [r['id'] for r in recent]
    assert len(recent) >= 2, got
    assert got.index(ids[1]) < got.index(ids[0]), got              # 가짜담당2 를 나중에 고쳤다
    assert '가짜담당2' in recent[got.index(ids[1])]['html']


def test_daily_two_phone_numbers_stay_in_their_cell(pc, repo_url, custom_token, made):
    """연락처 칸은 상주 · 담당자 전화 — 번호 둘이 흔하다. 칸 밖으로 넘치지 않고, 번호 하나가 두 줄로 갈리지 않는다 (검토 I4)."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    for f in ('tel', 'lead-tel', 'guide-tel'):
        edit_cell(pc, f'tr.item [data-f="{f}"]', '010-0000-0000, 010-0000-0001')
    pc.click('#btn-edit')
    bad = pc.evaluate(r"""() => [...document.querySelectorAll('tr.item [data-f$="tel"]')].flatMap((e) => {
        const out = [];
        const td = e.closest('td').getBoundingClientRect();
        const all = document.createRange();
        all.selectNodeContents(e);
        if (all.getBoundingClientRect().right > td.right + 0.5) out.push(e.dataset.f + ' 칸 넘침');
        const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
        for (let t; (t = w.nextNode());) {
            for (const m of t.textContent.matchAll(/\d{2,3}-\d{3,4}-\d{4}/g)) {
                const r = document.createRange();
                r.setStart(t, m.index);
                r.setEnd(t, m.index + m[0].length);
                if (new Set([...r.getClientRects()].map((q) => Math.round(q.top))).size > 1) out.push(e.dataset.f + ' 번호 갈림');
            }
        }
        return out;
    })""")
    assert bad == []
    assert text_of(pc, 'tr.item [data-f="lead-tel"]') == '010-0000-0000, 010-0000-0001'   # 글자는 그대로
    saved = pc.evaluate('window.FoodbellDoc.serialize()')
    assert '010-0000-0000, 010-0000-0001' in saved and 'tel1' not in saved                 # 저장은 묶음 표시 없이


def test_daily_phone_numbers_get_dashes(pc, repo_url, custom_token, made):
    """전화번호 칸에 숫자만 치면 칸을 떠날 때 작대기가 들어간다 — 01000001234 → 010-0000-1234 (사장님 2026-10-21).
    지역번호 · 070 · 대표번호도. 전화번호 모양이 아닌 숫자 · 이미 작대기가 있는 번호 · 번호 앞뒤 글자는 그대로."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    cases = [
        ('01000001234', '010-0000-1234'),
        ('0110001234', '011-000-1234'),
        ('0200001234', '02-0000-1234'),
        ('020001234', '02-000-1234'),
        ('03100001234', '031-0000-1234'),
        ('0310001234', '031-000-1234'),
        ('07000001234', '070-0000-1234'),
        ('15880000', '1588-0000'),
        ('상주 01000001234, 01000005678', '상주 010-0000-1234, 010-0000-5678'),
        ('010-0000-1234', '010-0000-1234'),        # 이미 작대기
        ('1234567', '1234567'),                    # 너무 짧다
        ('010000012345', '010000012345'),          # 너무 길다
        ('20261022', '20261022'),                  # 날짜 같은 숫자
    ]
    for typed, want in cases:
        edit_cell(pc, 'tr.item [data-f="tel"]', typed)
        assert text_of(pc, 'tr.item [data-f="tel"]') == want, typed
    for f in ('lead-tel', 'guide-tel'):
        edit_cell(pc, f'tr.item [data-f="{f}"]', '01000002000')
        assert text_of(pc, f'tr.item [data-f="{f}"]') == '010-0000-2000', f
    edit_cell(pc, 'tr.item [data-f="place"]', '01000003000')      # 전화번호 칸이 아니어도 전화 모양이면 작대기 (사장님 2026-10-29 "전체 다" — 10-21 의 '칸만' 규칙을 넓힘)
    assert text_of(pc, 'tr.item [data-f="place"]') == '010-0000-3000'
    set_text(pc, 'tr.item [data-f="tel"]', '01000009999')        # 칸을 안 떠나고 바로 '편집 완료'
    pc.click('#btn-edit')
    assert text_of(pc, 'tr.item [data-f="tel"]') == '010-0000-9999'


def stub_share(page, cancel=False):
    """휴대폰 공유창 대신 넘긴 것(사진 수 · 글)을 모은다 — 시험 브라우저에는 카톡 공유창이 없다. cancel 이면 사장님이 공유창을 닫은 것."""
    page.evaluate("""(cancel) => {
        window.__shared = [];
        Object.defineProperty(navigator, 'canShare', { configurable: true, value: () => true });
        Object.defineProperty(navigator, 'share', { configurable: true, value: (d) => {
            window.__shared.push({ files: (d.files || []).length, text: d.text });
            return cancel ? Promise.reject(new DOMException('닫음', 'AbortError')) : Promise.resolve();
        } });
    }""", cancel)


def shared(page, n):
    page.wait_for_function(f'window.__shared.length >= {n}', timeout=60_000)
    return page.evaluate(f'window.__shared[{n - 1}]')


PHOTO_TEXT = '푸드벨 일일 일정표 (2026년 10월 22일 (목))\nhttps://foodbell.kr/daily-schedule.html'


def fill_phone_numbers(page):
    """세 줄 일정 — 1번 줄은 연락처 · 팀장, 2번 줄은 번호 없음, 3번 줄은 연락처 둘 · 안내 (편집 중에 부른다)."""
    page.click('tr.addrow button')
    page.click('tr.addrow button')
    edit_cell(page, 'tr.item:nth-child(1) [data-f="tel"]', '01000001234')     # 작대기 없이 친 번호도
    edit_cell(page, 'tr.item:nth-child(1) [data-f="lead-tel"]', '010-0000-2000')
    edit_cell(page, 'tr.item:nth-child(3) [data-f="tel"]', '010-0000-3000, 010-0000-3001')
    edit_cell(page, 'tr.item:nth-child(3) [data-f="guide-tel"]', '02-000-4000')


def test_daily_send_has_no_second_window(phone, repo_url, custom_token, made):
    """사진만 보낸다 — 전화 · 지도는 단톡방 공지의 고정 링크(today.html)가 맡아서 사진 뒤 두 번째 창은 없다
    (사장님 2026-10-21: 매일 두 번 보내기가 불편). 번호가 있는 일정이어도 공유는 한 번."""
    daily_new(phone, repo_url, custom_token(ALLOWED, allowed=True), made)
    stub_share(phone)
    phone.click('#btn-edit')
    edit_cell(phone, '[data-k="date"]', '2026년 10월 22일')
    fill_phone_numbers(phone)
    phone.click('#btn-send')
    photos = shared(phone, 1)
    assert photos['files'] >= 1 and photos['text'] == PHOTO_TEXT
    phone.locator('#btn-send', has_text='직원에게 보내기').wait_for(timeout=10_000)
    phone.wait_for_timeout(800)
    assert phone.evaluate('window.__shared.length') == 1
    assert phone.locator('#call-dlg').count() == 0


def test_daily_pc_send_has_no_second_window(pc, repo_url, custom_token, made):
    """PC: 사진을 클립보드에 넣고 끝 — 링크를 복사하라는 두 번째 창은 없다."""
    pc.context.grant_permissions(['clipboard-read', 'clipboard-write'])
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="date"]', '2026년 10월 22일')
    fill_phone_numbers(pc)
    # 시험 브라우저의 사진 복사는 될 때도 안 될 때도 있다 — '사진 복사됨' 으로 정해 둔다
    pc.evaluate("() => Object.defineProperty(navigator.clipboard, 'write', { configurable: true, value: () => Promise.resolve() })")
    pc.click('#btn-send')
    pc.get_by_text('일정표 사진을 복사했습니다').wait_for(timeout=60_000)
    assert pc.locator('#call-dlg').count() == 0


def test_daily_cancelled_send_resets_button(phone, repo_url, custom_token, made):
    """사장님이 사진 공유창을 닫으면(안 보냄) 버튼이 원래대로 돌아온다."""
    daily_new(phone, repo_url, custom_token(ALLOWED, allowed=True), made)
    stub_share(phone, cancel=True)
    phone.click('#btn-edit')
    fill_phone_numbers(phone)
    phone.click('#btn-send')
    shared(phone, 1)
    phone.locator('#btn-send', has_text='직원에게 보내기').wait_for(timeout=10_000)


def test_daily_files_are_named_by_date(pc, repo_url, custom_token, made):
    """파일 이름은 일정표 날짜만 — 2026-10-22.png, 인쇄 · PDF 저장 창도 2026-10-22 (사장님 2026-10-21 '일일 일정표는 없어도 돼')."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="date"]', '2026년 10월 22일')
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜동 상차림')
    pc.click('#btn-edit')
    pc.wait_for_function("typeof html2canvas === 'function'", timeout=20_000)
    with pc.expect_download(timeout=60_000) as d:
        pc.click('#btn-save-file')
    assert d.value.suggested_filename == '2026-10-22.png'
    pc.evaluate("() => { window.__titles = []; window.print = () => window.__titles.push(document.title); }")
    pc.click('#btn-print')
    assert pc.evaluate('window.__titles') == ['2026-10-22']


def test_daily_funeral_hall_and_times(pc, phone, repo_url, custom_token, test_db, made):
    """팀장 칸에 장례식장(화장장) · 발인 시간 · 화장 시간 (사장님 2026-10-21). 빈 것은 보기 · 사진에서 '발인' 글자까지 숨기고,
    요약 글(옵시디언 사본)에도 들어간다. 휴대폰 카드는 팀장 · 안내인이 비어도 장례식장 · 화장이 있으면 칸을 보여 준다."""
    token = custom_token(ALLOWED, allowed=True)
    doc_id = daily_new(pc, repo_url, token, made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜동 평토상')
    pc.click('tr.item td.meet button.btn-open')                    # 장례 칸은 접혀 있다 — 사람도 먼저 편다 (10-24 검토 반영)
    edit_cell(pc, 'tr.item [data-f="hall"]', '가짜병원장례식장')
    edit_cell(pc, 'tr.item [data-f="cremate"]', '08시20분')
    pc.click('#btn-edit')
    assert text_of(pc, 'tr.item [data-f="hall"]') == '가짜병원장례식장'
    assert pc.locator('tr.item .rite:has([data-f="depart"])').first.is_hidden()       # 비면 '발인' 글자도 숨김
    assert text_of(pc, 'tr.item .rite:has([data-f="cremate"])') == '화장 08시20분'
    ref = test_db.collection('docs').document(doc_id)
    wait_db(ref, lambda s: '화장 08시20분' in (s.to_dict() or {}).get('text', ''))
    assert '가짜병원장례식장 · 화장 08시20분' in ref.get().to_dict()['text']
    open_doc(phone, repo_url, DAILY, doc_id, token)
    phone.locator('tr.item [data-f="hall"]', has_text='가짜병원').wait_for(timeout=15_000)
    assert phone.locator('tr.item td.meet').first.is_visible()
    pc.click('#btn-edit')                                          # 다 비우면 발인 · 화장 줄도 숨김 (대조)
    edit_cell(pc, 'tr.item [data-f="hall"]', '')
    edit_cell(pc, 'tr.item [data-f="cremate"]', '')
    pc.click('#btn-edit')
    assert pc.locator('tr.item .rites').first.is_hidden()


def test_daily_paste_fills_funeral_times(pc, repo_url, custom_token, made):
    """문자 붙여넣기 — 주문 글의 발인 · 화장 시간도 빈 칸에 (실제 표본 '장례식장 — 발인 · 화장 시간뿐', 이름은 가짜)."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    order = ('■ 장례식장: 가짜병원장례식장\n■고인: 가짜십\n■ 내일발인: 10월 12일 05시30분\n■ 1차장지: 가짜추모공원 07시20분 화장\n'
             '■ 2차장지: 가짜추모의집\n■  식사100인분  평토상 35만원 부탁드립니다 (한분)')
    open_more(pc)
    pc.click('tr.item .btn-paste')
    pc.fill('#paste-text', order)
    pc.click('#paste-ok')
    assert text_of(pc, 'tr.item [data-f="depart"]') == '05시30분'
    assert text_of(pc, 'tr.item [data-f="cremate"]') == '07시20분'
    assert text_of(pc, 'tr.item [data-f="time"]') == ''            # 발인 · 화장은 상차림 시간이 아니다
    assert text_of(pc, 'tr.item [data-f="hall"]') == ''            # 장례식장 이름은 읽지 않는다 (손으로)


def test_call_page_shows_nothing_for_a_bad_link(phone, repo_url):
    """'전화 · 지도' 화면 — 링크가 잘렸거나 이상하면 버튼을 만들지 않는다 (엉뚱한 번호로 걸지 않게)."""
    for tail in ('', '#', '#abc', '#20261022-9x01000001234-1c123-1c010000012345', '#1p', '#1p%E0%A4%A'):
        phone.goto('about:blank')
        phone.goto(f'{repo_url}call.html{tail}')
        assert phone.locator('a.call').count() == 0, tail
        assert text_of(phone, '#hint') == '번호 · 장소가 없습니다. 일정표 사진을 확인해 주세요.', tail
    phone.goto('about:blank')
    phone.goto(f'{repo_url}call.html#1c01000001234')               # 날짜가 없어도 번호는 보인다 (대조)
    assert phone.locator('a.call').count() == 1
    assert text_of(phone, 'h1') == '전화 · 지도'


def test_daily_table_headers_fit_their_columns(pc, repo_url, custom_token, made):
    """표 머리줄이 칸을 넘치면 사진에서는 잘린다('상조팀장 · 현지 안'). 최종 검토 I1 을 고친 뒤 사진을 보다 찾음."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    over = pc.evaluate("""() => [...document.querySelectorAll('table.day-table thead th')]
        .filter((th) => th.scrollWidth > th.clientWidth + 1).map((th) => th.textContent.trim())""")
    assert over == []


def test_daily_counts_filled_rows_only(pc, repo_url, custom_token, test_db, made):
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    pc.click('tr.addrow button')
    pc.click('tr.addrow button')
    rows = pc.locator('tr.item')
    assert rows.count() == 3
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="work"]', '가짜동 상차림')
    edit_cell(pc, 'tr.item:nth-child(3) [data-f="time"]', '오전 9:00')
    pc.click('#btn-edit')
    wait_db(test_db.collection('docs').document(doc_id), lambda s: s.get('count') == '2건')


def test_daily_long_text_fits_phone(pc, phone, repo_url, custom_token, made):
    token = custom_token(ALLOWED, allowed=True)
    doc_id = daily_new(pc, repo_url, token, made)
    pc.click('#btn-edit')
    long = '가짜동가짜리산00번지가짜공원묘지가짜관리사무소옆주차장'
    edit_cell(pc, 'tr.item [data-f="place"]', long)
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜씨종중시사상차림' * 3)
    edit_cell(pc, 'tr.item [data-f="tel"]', '010-0000-0000, 010-0000-0001')
    pc.click('#btn-edit')
    open_doc(phone, repo_url, DAILY, doc_id, token)
    phone.locator('tr.item [data-f="place"]', has_text=long[:6]).wait_for(timeout=15_000)
    assert phone.evaluate('document.documentElement.clientWidth') == 390
    assert phone.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')


def save_pages(page, out_dir):
    """'파일로 저장' → (사진 이름들, 장마다 보인 줄 번호, 사진 크기들). 줄 번호는 사진을 찍는 사본(html2canvas)에서 읽는다 —
    줄이 두 장에 갈리거나 빠지면 번호가 겹치거나 빈다."""
    from PIL import Image
    page.wait_for_function("typeof html2canvas === 'function'", timeout=20_000)
    page.evaluate("""() => {
        const orig = window.html2canvas;
        window.__shotRows = [];
        window.html2canvas = (el, o) => orig(el, { ...o, onclone: async (doc, ref) => {
            if (o && o.onclone) await o.onclone(doc, ref);
            const root = ref || doc.querySelector('.shot-cards');   // 사진 = 휴대폰 카드 묶음 (10-24 검토 반영)
            window.__shotRows.push([...root.querySelectorAll('article.card:not([data-shot-hide])')].map((c) => +c.dataset.no));
        } });
    }""")
    files = []
    page.on('download', lambda d: files.append(d))
    page.click('#btn-save-file')
    deadline, last = time.time() + 90, None
    while time.time() < deadline:                                  # 장 수를 모르니 사진 · 기록이 같아지고 멈출 때까지
        page.wait_for_timeout(1500)
        now = (page.evaluate('window.__shotRows.length'), len(files))
        if now[0] and now[0] == now[1] and now == last:
            break
        last = now
    out_dir.mkdir(parents=True, exist_ok=True)
    sizes = []
    files.sort(key=lambda d: int((re.search(r'_(\d+)[.]png$', d.suggested_filename) or [0, 0])[1]))   # _2 가 _10 보다 앞
    for d in files:
        d.save_as(out_dir / d.suggested_filename)
        sizes.append(Image.open(out_dir / d.suggested_filename).size)
    return [d.suggested_filename for d in files], page.evaluate('window.__shotRows'), sizes


def test_daily_fifteen_rows_one_photo(pc, browser, repo_url, custom_token, made, tmp_path):
    """하루 15건(밴드에 실제로 있었던 최대)도 사진은 한 장 — 1~15번 카드가 모두 그 한 장에, 폭 1080, 이름은 날짜만(_1 없음).
    9:16 장마다 나눴더니 직원들이 둘째 장부터 안 넘겨 봤다 (사장님 2026-11-20). 휴대폰에서 보내도 PC 와 같은 그림
    (최종 검토 I1 — 휴대폰은 일 하나마다 사진 한 장이었다)."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    for _ in range(14):
        pc.click('tr.addrow button')
    # 밴드 일정처럼 줄마다 칸을 다 채운다 (두 칸만 채우면 15줄이 PC 폭 A4 한 장에 들어가 나눌 일이 없다)
    pc.evaluate("""() => {
        const v = { staff: '가짜일 · 가짜이', car: '1톤 탑차', time: '오전 11:00', place: '가짜군 가짜면 가짜리 산 00',
                    tel: '010-0000-0000', work: '가짜씨 종중 시사 상차림', people: '60명', price: '15,000원',
                    lead: '가짜팀장', 'lead-tel': '010-0000-1000', 'guide-tel': '010-0000-2000', memo: '가짜 메모' };
        document.querySelectorAll('tr.item').forEach((tr, i) => {
            for (const [f, t] of Object.entries(v)) {
                tr.querySelector(`[data-f="${f}"]`).textContent = f === 'work' ? `${t} ${i + 1}` : t;
            }
        });
        document.querySelector('tr.item [data-f="work"]').dispatchEvent(new Event('input', { bubbles: true }));
    }""")
    pc.click('#btn-edit')
    results = {'PC': save_pages(pc, tmp_path / 'pc')}
    ctx, ph = new_ctx(browser, phone=True)
    try:
        open_list(ph, repo_url, DAILY, custom_token(ALLOWED, allowed=True))
        ph.click(f'#doc-rows .doc-row[data-id="{doc_id}"]')
        wait_view(ph, 'doc')
        results['휴대폰'] = save_pages(ph, tmp_path / 'phone')
    finally:
        ctx.close()
    for where, (names, shots, sizes) in results.items():
        assert len(names) == 1 and re.fullmatch(r'\d{4}-\d{2}-\d{2}\.png', names[0]), (where, names)
        assert shots == [list(range(1, 16))], (where, shots)
        assert sizes[0][0] == 1080 and sizes[0][1] > 16 / 9 * 1080, (where, sizes)   # 15건이면 9:16 보다 긴 한 장
    print('\n15건 사진 크기:', {k: v[2] for k, v in results.items()})
    assert results['휴대폰'][2] == results['PC'][2], results     # 휴대폰도 PC 와 같은 크기


def test_daily_viewer_sees_list_and_doc_without_edit(pc, browser, repo_url, custom_token, made):
    owner = custom_token(ALLOWED, allowed=True)
    doc_id = daily_new(pc, repo_url, owner, made)
    ctx, staff = new_ctx(browser, phone=True)
    try:
        open_list(staff, repo_url, DAILY, custom_token(VIEWER, allowed=False, viewer=True))
        staff.wait_for_function("document.body.dataset.role === 'viewer'", timeout=10_000)
        staff.locator(f'#doc-rows .doc-row[data-id="{doc_id}"]').wait_for(timeout=15_000)
        assert staff.locator('#doc-new').is_hidden()
        staff.click(f'#doc-rows .doc-row[data-id="{doc_id}"]')
        wait_view(staff, 'doc')
        assert staff.locator('#btn-edit').is_hidden() and staff.locator('#doc-del').is_hidden()
        assert staff.locator('#btn-send').is_visible() and staff.locator('#btn-print').is_visible()
        assert staff.errors == [], staff.errors
    finally:
        ctx.close()


def test_daily_copy_text_ends_with_site_url(pc, repo_url, custom_token, made):
    pc.context.grant_permissions(['clipboard-read', 'clipboard-write'])
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜동 상차림')
    pc.click('#btn-edit')
    pc.click('#btn-copy')
    pc.locator('#btn-copy', has_text='복사됨').wait_for(timeout=5_000)
    text = pc.evaluate('navigator.clipboard.readText()')
    lines = text.strip().splitlines()                         # 윈도우 클립보드는 줄바꿈을 \r\n 으로 바꾼다
    assert lines[0] == '[푸드벨 일일 일정표]' and '가짜동 상차림' in text
    assert lines[-1] == 'https://foodbell.kr/'


# ---------- 직원 게시판 — 일정표가 저장될 때 today.html 로 가는 칸 (계획 2026-10-21-staff-today-link Task 3) ----------

def kr_date(d):
    """'2026년 10월 21일' — 일정표 날짜 칸에 치는 글자."""
    return f'{d.year}년 {d.month}월 {d.day}일'


@pytest.fixture
def share_key(test_db):
    """시험 프로젝트의 직원 게시판 암호 — 없으면 만들고, 시험마다 칸을 비우고 시작한다."""
    from tools.sije_web import share_link
    key = share_link.current_key(test_db)
    if not key or not test_db.collection('share').document(key).get().exists:
        key = share_link.new_key(test_db)
    test_db.collection('share').document(key).set({'entries': {}})
    return key


def board(test_db, key):
    return (test_db.collection('share').document(key).get().to_dict() or {}).get('entries', {})


def wait_board(test_db, key, check, timeout=20):
    """게시판의 entries 가 check 를 만족할 때까지 — 만족한 entries 를 돌려준다."""
    ref = test_db.collection('share').document(key)
    snap = wait_db(ref, lambda s: check((s.to_dict() or {}).get('entries', {})), timeout)
    return snap.to_dict()['entries']


def test_daily_board_gets_filled_rows(pc, repo_url, custom_token, test_db, made, share_key):
    """채운 줄만, 줄 번호는 일정표 그대로(빈 2번을 건너도 3번), 금액은 화면 글자 — '단위를 적어 주세요' 는 안 간다."""
    today = datetime.date.today()
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="date"]', kr_date(today))
    edit_cell(pc, '[data-k="order"]', '가짜1 · 가짜2')
    edit_cell(pc, '[data-k="memo"]', '가짜 전달 메모')
    pc.click('tr.addrow button')
    pc.click('tr.addrow button')
    one = 'tr.item:nth-child(1)'
    for f, v in [('staff', '가짜직원'), ('car', '1톤'), ('time', '06:30'), ('place', '가짜추모공원'), ('tel', '01000001234'),
                 ('work', '가짜동 상차림'), ('people', '60'), ('price', '15,000원'), ('lead', '가짜팀장'),
                 ('lead-tel', '010-0000-2000'), ('memo', '가짜 메모')]:
        edit_cell(pc, f'{one} [data-f="{f}"]', v)
    edit_cell(pc, 'tr.item:nth-child(3) [data-f="work"]', '가짜동 제사상')
    edit_cell(pc, 'tr.item:nth-child(3) [data-f="price"]', '250')                 # 단위 없음 → 화면에만 알림
    pc.click('#btn-edit')
    entries = wait_board(test_db, share_key, lambda e: [r['no'] for r in e.get(doc_id, {}).get('rows', [])] == [1, 3])
    e = entries[doc_id]
    assert (e['date'], e['label']) == (today.isoformat(), day_label(today))
    assert e['lunar'].startswith('음력 ') and (e['order'], e['memo']) == ('가짜1 · 가짜2', '가짜 전달 메모')
    r1, r3 = e['rows']
    assert r1 == {'no': 1, 'staff': '가짜직원', 'car': '1톤', 'leave': '', 'time': '06:30', 'place': '가짜추모공원',
                  'tel': '010-0000-1234', 'work': '가짜동 상차림', 'amt': '60명 × 15,000원 = 900,000원', 'lead': '가짜팀장',
                  'leadTel': '010-0000-2000', 'guideTel': '', 'hall': '', 'depart': '', 'cremate': '', 'memo': '가짜 메모',
                  'state': ''}   # leave: 10-24 검토 반영, state(연기 · 취소): 10-24 저녁, map 은 10-30 뺌
    assert (r3['work'], r3['amt']) == ('가짜동 제사상', '')


def fill_work(page, text='가짜동 상차림'):
    """일 하나를 적고 편집을 끝낸다 — 일이 적힌 일정표만 직원 게시판에 올라간다."""
    page.click('#btn-edit')
    edit_cell(page, 'tr.item [data-f="work"]', text)
    page.click('#btn-edit')


def test_daily_filled_schedule_publishes_and_delete_removes(pc, repo_url, custom_token, test_db, made, share_key):
    """일을 적으면 올라가고(날짜 = 내일), 지우면 게시판에서도 빠진다."""
    tomorrow = datetime.date.today() + datetime.timedelta(days=1)
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    fill_work(pc)
    entries = wait_board(test_db, share_key, lambda e: doc_id in e)
    assert entries[doc_id]['date'] == tomorrow.isoformat() and len(entries[doc_id]['rows']) == 1
    pc.once('dialog', lambda d: d.accept())
    pc.click('#doc-del')
    wait_board(test_db, share_key, lambda e: doc_id not in e)


def test_daily_empty_schedule_not_on_board(pc, repo_url, custom_token, test_db, made, share_key):
    """일이 하나도 없는 일정표는 올리지 않는다 — 빈 일정표가 먼저 골라져 직원 화면에 [전화] · [지도]가 안 보였다(사장님 10-21 저녁)."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    fill_work(pc)
    wait_board(test_db, share_key, lambda e: doc_id in e)                         # 일을 적으면 올라간다 (대조)
    fill_work(pc, '')                                                             # 다 지우면
    wait_board(test_db, share_key, lambda e: doc_id not in e)                     # 빠진다


def test_daily_has_no_hint(pc, repo_url, custom_token, made):
    """일정표 맨 위 안내문은 없앴다 (사장님 10-21 저녁)."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    assert pc.locator('.hint').count() == 0


def test_daily_unreadable_date_not_on_board(pc, repo_url, custom_token, test_db, made, share_key):
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    fill_work(pc)
    wait_board(test_db, share_key, lambda e: doc_id in e)                         # 날짜를 읽으면 올라간다 (대조)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="date"]', '날짜 미정')                                  # 못 읽는 날짜 (연도 없는 날짜는 11-18 부터 읽는다)
    pc.click('#btn-edit')
    wait_board(test_db, share_key, lambda e: doc_id not in e)


def test_daily_board_prunes_old_days(pc, repo_url, custom_token, test_db, made, share_key):
    """어제보다 지난 날짜의 칸은 올릴 때 지운다 — 어제 것은 남긴다(자정 무렵 폰 시계 차이)."""
    today = datetime.date.today()
    test_db.collection('share').document(share_key).update({
        'entries.old3': {'date': (today - datetime.timedelta(days=3)).isoformat(), 'rows': []},
        'entries.yday': {'date': (today - datetime.timedelta(days=1)).isoformat(), 'rows': []},
    })
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    fill_work(pc)
    entries = wait_board(test_db, share_key, lambda e: doc_id in e and 'old3' not in e)
    assert 'yday' in entries


def test_daily_board_prunes_old_marks(pc, repo_url, custom_token, test_db, made, share_key, share_marks, share_opens):
    """지난 칸을 치울 때 게시판에 없는 일정표의 직원 확인 기록 · 열어본 기록도 지운다 — 어제 것은 남긴다
    (사장님 2026-11-06 '지난 것은 삭제', 열어본 기록은 2026-11-30 설계 6절 '예전처럼')."""
    today = datetime.date.today()
    test_db.collection('share').document(share_key).update({
        'entries.old3': {'date': (today - datetime.timedelta(days=3)).isoformat(), 'rows': []},
        'entries.yday': {'date': (today - datetime.timedelta(days=1)).isoformat(), 'rows': []},
    })
    for sid, name in (('old3', '가짜하나'), ('yday', '가짜둘'), ('gone', '가짜셋')):   # gone — 이미 게시판에 없는 일정표
        share_marks.document(f'{sid}~{name}').set({'sid': sid, 'name': name, 'at': firestore.SERVER_TIMESTAMP})
        put_open(share_opens, sid, 'devFake0001')
    assert len(list(share_marks.list_documents())) == 3                          # 치우기 전에는 셋 다 있다 (대조)
    assert len(list(share_opens.list_documents())) == 3
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    fill_work(pc)
    wait_board(test_db, share_key, lambda e: doc_id in e and 'old3' not in e)
    left = set()
    for _ in range(40):
        left = ({d.id for d in share_marks.list_documents()}, {d.id for d in share_opens.list_documents()})
        if left == ({'yday~가짜둘'}, {'yday~devFake0001'}):
            break
        time.sleep(0.5)
    assert left == ({'yday~가짜둘'}, {'yday~devFake0001'})


def test_daily_board_keeps_other_entries(pc, repo_url, custom_token, test_db, made, share_key):
    """다른 기기가 올린 다른 일정표 칸은 그대로 — 게시판을 통째로 덮지 않고 칸 하나씩 고친다."""
    tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    test_db.collection('share').document(share_key).update({'entries.otherdoc': {'date': tomorrow, 'rows': []}})
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜동 상차림')
    pc.click('#btn-edit')
    entries = wait_board(test_db, share_key, lambda e: e.get(doc_id, {}).get('rows'))
    assert entries['otherdoc'] == {'date': tomorrow, 'rows': []}


def test_daily_board_follows_date_change(pc, repo_url, custom_token, test_db, made, share_key):
    """날짜를 내일 → 모레로 고치면 같은 칸의 날짜만 바뀐다 — 내일 카드가 따로 남지 않는다."""
    after = datetime.date.today() + datetime.timedelta(days=2)
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    fill_work(pc)
    wait_board(test_db, share_key, lambda e: doc_id in e)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="date"]', kr_date(after))
    pc.click('#btn-edit')
    entries = wait_board(test_db, share_key, lambda e: e.get(doc_id, {}).get('date') == after.isoformat())
    assert list(entries) == [doc_id]


def test_today_updates_live(pc, browser, repo_url, custom_token, test_db, made, share_key):
    """직원 화면(today.html, 로그인 없음)을 열어 둔 채 사장님이 일정표를 고치면 새로고침 없이 바뀐다 (계획 Task 4 —
    사장님 화면 도구가 이 파일에 있어서 여기 둔다)."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="date"]', kr_date(datetime.date.today()))
    edit_cell(pc, 'tr.item [data-f="place"]', '가짜동 처음 장소')
    pc.click('#btn-edit')
    ctx, staff = new_ctx(browser, phone=True)
    try:
        staff.goto(f'{repo_url}today.html#{share_key}')
        staff.locator('#cards', has_text='가짜동 처음 장소').wait_for(timeout=20_000)
        pc.click('#btn-edit')
        edit_cell(pc, 'tr.item [data-f="place"]', '가짜동 바뀐 장소')
        pc.click('#btn-edit')
        staff.locator('#cards', has_text='가짜동 바뀐 장소').wait_for(timeout=20_000)
        assert staff.errors == []
    finally:
        ctx.close()


# ---------- 직원 확인 — 사장님 쪽 (설계 docs/superpowers/specs/2026-11-04-staff-confirm-design.md 3-2 · 3-4, 2026-11-05) ----------

@pytest.fixture
def share_marks(test_db, share_key):
    """그 게시판의 직원 확인 기록 묶음(share/{암호}/marks) — 시험 앞뒤로 비운다(시험이 넣은 기록을 남기지 않는다)."""
    col = test_db.collection('share').document(share_key).collection('marks')

    def clear():
        for d in col.list_documents():
            d.delete()
    clear()
    yield col
    clear()


@pytest.fixture
def share_opens(test_db, share_key):
    """그 게시판의 직원 열어본 기록 묶음(share/{암호}/opens, 2026-11-30) — marks 처럼 시험 앞뒤로 비운다.
    직원 화면 시험(test_today_page.py)도 시험 프로젝트에 열어본 기록을 남기므로 비우고 시작한다."""
    col = test_db.collection('share').document(share_key).collection('opens')

    def clear():
        for d in col.list_documents():
            d.delete()
    clear()
    yield col
    clear()


def put_open(opens, sid, dev, name='', at=firestore.SERVER_TIMESTAMP):
    """직원 화면이 연 것처럼 열어본 기록 한 장(관리자 열쇠, 휴대폰표 dev 는 가짜) — 들어간 시각을 돌려준다."""
    ref = opens.document(f'{sid}~{dev}')
    ref.set({'sid': sid, 'dev': dev, 'name': name, 'at': at})
    return ref.get().to_dict()['at']


def hm(page, ts):
    """저장소 시각 → 그 화면이 쓰는 'HH:MM'(브라우저 시간대)."""
    return page.evaluate('(t) => new Date(t).toTimeString().slice(0, 5)', ts.timestamp() * 1000)


# 직원 확인 칸(.day-confirm)의 줄들 — 요약 한 줄 · 사람마다 '이름 | 상태' · 맨 끝 이름 모르는 휴대폰 (2026-11-30 설계 4절 그림 ①-B).
# 칸이 비면 빈 목록, 못 읽으면 그 한 줄
CONFIRM_LINES = """() => [...(document.querySelector('.day-confirm')?.children || [])]
    .map((c) => (c.children.length ? [...c.children].map((x) => x.textContent).join(' | ') : c.textContent))"""
WAIT_LINES = """(want) => JSON.stringify([...(document.querySelector('.day-confirm')?.children || [])]
    .map((c) => (c.children.length ? [...c.children].map((x) => x.textContent).join(' | ') : c.textContent))) === JSON.stringify(want)"""


def wait_confirm(page, lines, timeout=20_000):
    """날짜 아래 직원 확인 칸(.day-confirm)의 줄들이 lines(글자 목록)가 될 때까지 — 안 되면 그때 줄들을 보여 준다."""
    try:
        page.wait_for_function(WAIT_LINES, arg=lines, timeout=timeout)
    except Exception:
        raise AssertionError(f'확인 칸이 {lines!r} 가 안 됨: {page.evaluate(CONFIRM_LINES)!r}')


def test_daily_board_gets_staff_names(pc, repo_url, custom_token, test_db, made, share_key):
    """게시판 한 장에 담당 이름 목록(names) — 모든 줄(취소 · 연기 포함)의 담당 칸을 점 · 빗금 · 빈칸으로 나누고 괄호 안은 빼서,
    나온 차례대로 한 번씩. 직원 화면의 이름 단추와 보안 규칙이 이 목록을 쓴다."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    pc.click('tr.addrow button')
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="staff"]', '가짜하나.가짜둘 (보조 가짜넷)')
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="work"]', '가짜동 상차림')
    edit_cell(pc, 'tr.item:nth-child(2) [data-f="staff"]', '가짜셋/가짜하나')
    edit_cell(pc, 'tr.item:nth-child(2) [data-f="work"]', '가짜동 제사상')
    mark(pc, 2, '취소')
    pc.click('#btn-edit')
    names = ['가짜하나', '가짜둘', '가짜셋']
    assert pc.evaluate('window.FoodbellDoc.share().names') == names
    entries = wait_board(test_db, share_key, lambda e: e.get(doc_id, {}).get('names') == names)
    assert [r['state'] for r in entries[doc_id]['rows']] == ['', '취소']


def test_daily_reopen_writes_board_only_when_changed(pc, repo_url, custom_token, test_db, made, share_key):
    """다시 열기만 하면 게시판 한 장을 다시 쓰지 않아 at(고친 시각)이 그대로 — 열 때마다 찍히면 직원 모두가 '고친 뒤 안 봄' 이 된다.
    올라간 것과 내용이 다르면(이름 목록이 없는 옛 한 장) 열기만 해도 다시 쓰고, 칸을 고치면 새로 찍힌다 (설계 3-2)."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    fill_work(pc)
    wait_board(test_db, share_key, lambda e: e.get(doc_id, {}).get('at') is not None)
    pc.wait_for_timeout(2_000)                                     # 편집을 끝내며 올린 것이 다 들어갈 때까지
    first = board(test_db, share_key)[doc_id]['at']
    open_doc(pc, repo_url, DAILY, doc_id)                           # 다시 열기 — 11-05 전에는 여기서 at 이 새로 찍혔다
    pc.wait_for_timeout(4_000)
    assert board(test_db, share_key)[doc_id]['at'] == first
    test_db.collection('share').document(share_key).update({f'entries.{doc_id}.names': firestore.DELETE_FIELD})   # 11-05 전에 올라간 한 장처럼
    open_doc(pc, repo_url, DAILY, doc_id)
    entries = wait_board(test_db, share_key, lambda e: 'names' in e.get(doc_id, {}))
    second = entries[doc_id]['at']
    assert second > first
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜동 고친 상차림')
    pc.click('#btn-edit')
    entries = wait_board(test_db, share_key, lambda e: e.get(doc_id, {}).get('rows', [{}])[0].get('work') == '가짜동 고친 상차림')
    assert entries[doc_id]['at'] > second


def test_daily_confirm_line_updates_live(pc, repo_url, custom_token, test_db, made, share_key, share_marks, share_opens):
    """사장님 한 줄 밑에 직원 확인 칸 — 요약 한 줄 · 사람마다 '이름 | 상태' · 맨 끝 이름 모르는 휴대폰 줄 (2026-11-30 설계 4절 그림 ①-B).
    직원이 이름을 누르면(확인 기록) '확인 HH:MM', 열기만 하면(이름 있는 열어본 기록) '열어 봄 HH:MM · 이름 안 누름',
    이름을 한 번도 안 누른 휴대폰('' 기록)은 '이름 모르는 휴대폰 1대 · HH:MM 열어 봄' — 모두 새로 고침 없이.
    사장님이 고치면 그 전 것은 '고친 뒤 안 봄 (…)'. 담당을 비우면(names 가 빈 목록) 이름 모르는 휴대폰 줄까지 칸 전체가 없어진다."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="staff"]', '가짜하나 · 가짜둘')
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜동 상차림')
    pc.click('#btn-edit')
    wait_confirm(pc, ['직원 확인 0/2 · 아직 2', '가짜하나 | 아직', '가짜둘 | 아직'])
    # 고친 것이 다 올라간 뒤에 기록을 넣는다 — 담당만 친 한 장이 먼저 올라가 줄이 뜨고, 일까지 친 한 장이 나중에 올라가면(at 이 기록보다 뒤)
    # 그 기록은 '고친 뒤 안 봄' 이 맞다 (전체 시험에서 실제로 그렇게 갈렸다)
    wait_board(test_db, share_key, lambda e: e.get(doc_id, {}).get('rows', [{}])[0].get('work') == '가짜동 상차림')
    pc.wait_for_timeout(2_000)
    ref = share_marks.document(f'{doc_id}~가짜둘')
    ref.set({'sid': doc_id, 'name': '가짜둘', 'at': firestore.SERVER_TIMESTAMP})   # 직원이 이름 단추를 누른 것처럼 (관리자 열쇠)
    marked = hm(pc, ref.get().to_dict()['at'])
    wait_confirm(pc, ['직원 확인 1/2 · 아직 1', '가짜하나 | 아직', f'가짜둘 | 확인 {marked}'])
    opened = hm(pc, put_open(share_opens, doc_id, 'devFakeA0001', '가짜하나'))   # 이름을 기억한 휴대폰이 열기만 함
    wait_confirm(pc, ['직원 확인 1/2 · 열어 봄 1', f'가짜하나 | 열어 봄 {opened} · 이름 안 누름', f'가짜둘 | 확인 {marked}'])
    unknown = f"이름 모르는 휴대폰 1대 · {hm(pc, put_open(share_opens, doc_id, 'devFakeU0001'))} 열어 봄"   # 이름을 한 번도 안 누른 휴대폰
    wait_confirm(pc, ['직원 확인 1/2 · 열어 봄 1', f'가짜하나 | 열어 봄 {opened} · 이름 안 누름', f'가짜둘 | 확인 {marked}', unknown])
    assert pc.locator('.day-confirm').is_visible()
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜동 고친 상차림')
    pc.click('#btn-edit')
    entries = wait_board(test_db, share_key, lambda e: e.get(doc_id, {}).get('rows', [{}])[0].get('work') == '가짜동 고친 상차림')
    edited = hm(pc, entries[doc_id]['at'])
    wait_confirm(pc, ['직원 확인 0/2 · 아직 2', f'가짜하나 | 고친 뒤 안 봄 ({opened} 열어 봄 · {edited} 고침)',
                      f'가짜둘 | 고친 뒤 안 봄 ({marked} 확인 · {edited} 고침)', unknown])
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="staff"]', '')                  # 담당이 비면(names 가 빈 목록) 이름 모르는 휴대폰 줄도 없다
    pc.click('#btn-edit')
    wait_confirm(pc, [])
    assert pc.locator('.day-confirm').is_hidden()


SAVED_CONFIRM = """(h) => { const t = document.createElement('template'); t.innerHTML = h;
    const p = t.content.querySelector('.day-confirm'); return p && [p.childElementCount, p.textContent]; }"""   # 저장 HTML 의 확인 칸 — [줄 수, 글자]


def test_daily_confirm_line_only_on_screen(pc, repo_url, custom_token, test_db, made, share_key, share_opens, tmp_path):
    """직원 확인 칸(요약 · 사람마다 한 줄 · 이름 모르는 휴대폰 줄)은 사장님 화면에서만 — 인쇄 · 저장 HTML(serialize) · 복사 글 ·
    직원 사진(카드)에는 없다. 다른 기기 고침으로 표를 다시 그려도(load) 칸이 남는다 (설계 3-4 · 2026-11-30 설계 4절)."""
    pc.context.grant_permissions(['clipboard-read', 'clipboard-write'])
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    unknown = f"이름 모르는 휴대폰 1대 · {hm(pc, put_open(share_opens, doc_id, 'devFakeU0001'))} 열어 봄"
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="staff"]', '가짜하나')
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜동 상차림')
    pc.click('#btn-edit')
    lines = ['직원 확인 0/1 · 아직 1', '가짜하나 | 아직', unknown]
    wait_confirm(pc, lines)
    assert pc.locator('.day-confirm').is_visible()                 # 화면에는 보인다 (대조)
    pc.emulate_media(media='print')
    assert pc.locator('.day-confirm').is_hidden()
    pc.emulate_media(media='screen')
    saved = pc.evaluate('window.FoodbellDoc.serialize()')
    assert '가짜하나' in saved and '직원 확인' not in saved and '이름 모르는 휴대폰' not in saved
    assert pc.evaluate(SAVED_CONFIRM, saved) == [0, '']             # 칸은 남되(옛 저장 HTML 과 같은 모양) 비어 있다
    pc.evaluate('(h) => window.FoodbellDoc.load(h)', saved)         # 표를 통째로 다시 그려도
    assert pc.evaluate(CONFIRM_LINES) == lines
    pc.click('#btn-copy')
    pc.locator('#btn-copy', has_text='복사됨').wait_for(timeout=5_000)
    text = pc.evaluate('navigator.clipboard.readText()')
    assert '가짜하나' in text and '직원 확인' not in text and '이름 모르는 휴대폰' not in text
    watch_shots(pc, 'root.textContent')
    save_pages(pc, tmp_path)
    shot = pc.evaluate('window.__shots')[0]
    assert '가짜하나' in shot and '직원 확인' not in shot and '이름 모르는 휴대폰' not in shot


# ---------- 직원 확인 — 사장님 쪽 읽기 실패 (2026-11-18 보완 4번, 기록장 #121) ----------
# 전에는 못 읽으면(watchConfirm 이 오류를 삼킴) 확인 줄이 조용히 사라져 '아직 아무도 안 봄' 과 구별이 안 됐다 — 11-05 '작동 안 돼'.

CONFIRM_FAIL = '직원 확인 기록을 읽지 못했습니다'


def test_daily_confirm_error_line_only_on_screen(pc, repo_url, custom_token, test_db, made, share_key, tmp_path):
    """공통 부품이 '못 읽음'(showConfirm({ error })) 을 넘기면 확인 줄 자리에 '직원 확인 기록을 읽지 못했습니다 (오류 이름)' —
    화면에서만, 인쇄 · 저장 HTML(serialize) · 직원 사진(카드)에는 없다. 표를 다시 그려도(load) 남는다."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="staff"]', '가짜하나')
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜동 상차림')
    pc.click('#btn-edit')
    wait_confirm(pc, ['직원 확인 0/1 · 아직 1', '가짜하나 | 아직'])     # 읽히면 정상 칸 (대조)
    wait_board(test_db, share_key, lambda e: e.get(doc_id, {}).get('rows', [{}])[0].get('work') == '가짜동 상차림')
    pc.wait_for_timeout(2_000)                                     # 고친 것이 다 올라가 정상 칸이 더 안 바뀔 때까지
    fail = f'{CONFIRM_FAIL} (permission-denied)'
    pc.evaluate("window.FoodbellDoc.showConfirm({ error: 'permission-denied' })")
    wait_confirm(pc, [fail])
    assert pc.locator('.day-confirm').is_visible()
    pc.emulate_media(media='print')
    assert pc.locator('.day-confirm').is_hidden()
    pc.emulate_media(media='screen')
    saved = pc.evaluate('window.FoodbellDoc.serialize()')
    assert '가짜하나' in saved and CONFIRM_FAIL not in saved
    watch_shots(pc, 'root.textContent')
    save_pages(pc, tmp_path)
    shot = pc.evaluate('window.__shots')[0]
    assert '가짜하나' in shot and CONFIRM_FAIL not in shot
    pc.evaluate('(h) => window.FoodbellDoc.load(h)', saved)         # 표를 통째로 다시 그려도
    assert pc.locator('.day-confirm').inner_text() == fail


# 파이어베이스 저장소 모듈(firebase-firestore.js)을 감싸 사장님 화면의 읽기 하나만 거부(permission-denied)로 끝나게 한다.
# 시험 프로젝트 규칙으로는 주인의 읽기 거부를 일으킬 수 없다 — config/share 는 주인이 읽을 수 있고 게시판 · 확인 기록은 누구나 읽는다.
# 규칙을 옛것으로 올리는 것은 이 시험이 하지 않는다. 감싼 것 말고는 진짜 모듈이 그대로 돈다(store.js → doc-page.js → 화면).
#   config = 암호(config/share) 읽기 거부 · board = 게시판 한 장 듣기 거부 · marks = 확인 기록 듣기 거부 · nokey = 암호가 없음(오류 아님)
#   opens = 열어본 기록 듣기만 거부 — 실제 규칙이 화면 코드보다 늦게 올라간 경우 (2026-11-30 계획 Review Focus 4)
FS_SHIM = """
import * as real from '__REAL__';
export * from '__REAL__';
const mode = '__MODE__';
const seen = (m) => { (globalThis.__fsShim ||= []).push(m); };
const denied = () => Object.assign(new Error('Missing or insufficient permissions.'), { code: 'permission-denied' });
const watched = new WeakMap();   // 질의 → 'marks' | 'opens' (그 묶음을 읽는 질의)
export function query(base, ...more) {
  const q = real.query(base, ...more);
  const tail = String(base && base.path).split('/').pop();
  if (tail === 'marks' || tail === 'opens') watched.set(q, tail);
  return q;
}
export function getDoc(ref) {
  if (ref && ref.path === 'config/share' && mode === 'config') { seen(mode); return Promise.reject(denied()); }
  if (ref && ref.path === 'config/share' && mode === 'nokey') { seen(mode); return Promise.resolve({ exists: () => false, data: () => undefined }); }
  return real.getDoc(ref);
}
export function onSnapshot(ref, next, error) {
  const hit = mode === 'marks' || mode === 'opens' ? watched.get(ref) === mode
    : mode === 'board' && ref && ref.type === 'document' && String(ref.path).startsWith('share/');
  if (!hit) return real.onSnapshot(ref, next, error);
  seen(mode);
  setTimeout(() => error(denied()), 0);
  return () => {};
}
"""


@pytest.mark.parametrize('mode', ['config', 'board', 'marks', 'opens', 'nokey'])
def test_daily_confirm_read_error_shows_line(browser, repo_url, custom_token, test_db, made, share_key, mode):
    """사장님 화면이 확인 기록을 못 읽으면(암호 · 게시판 칸 · 확인 기록 · 열어본 기록 넷 중 어느 것이든 오류) 확인 칸 자리에
    '직원 확인 기록을 읽지 못했습니다 (permission-denied)' — 열어본 기록만 못 읽어도 조용히 비지 않는다(2026-11-30 Review Focus 4).
    암호가 아예 없으면(게시판을 안 만든 상태) 오류가 아니라 아무것도 안 그린다 (대조 — 담당 이름이 있어 암호가 있었다면
    '직원 확인 0/1 · …' 이 떴을 일정표)."""
    # 서비스워커가 모듈을 받으면 가로채기가 안 보여서 막는다. 시험 도우미 new_ctx 는 그대로 두고 여기서만 따로 연다
    ctx = browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block')
    try:
        pg = ctx.new_page()
        errors = []
        pg.on('pageerror', lambda e: errors.append(str(e)))

        def shim(route):
            body = FS_SHIM.replace('__REAL__', route.request.url + '?real').replace('__MODE__', mode)
            route.fulfill(status=200, content_type='text/javascript', headers={'Access-Control-Allow-Origin': '*'}, body=body)
        pg.route(lambda url: url.endswith('/firebase-firestore.js'), shim)
        daily_new(pg, repo_url, custom_token(ALLOWED, allowed=True), made)
        pg.click('#btn-edit')
        edit_cell(pg, 'tr.item [data-f="staff"]', '가짜하나')
        edit_cell(pg, 'tr.item [data-f="work"]', '가짜동 상차림')
        pg.click('#btn-edit')
        pg.wait_for_function('(m) => (window.__fsShim || []).includes(m)', arg=mode, timeout=20_000)   # 감싼 모듈이 그 읽기를 정말 받았다
        if mode == 'nokey':
            pg.wait_for_timeout(3_000)
            wait_confirm(pg, [])
            assert pg.locator('.day-confirm').is_hidden()
        else:
            wait_confirm(pg, [f'{CONFIRM_FAIL} (permission-denied)'])
            assert pg.locator('.day-confirm').is_visible()
        assert errors == [], errors
    finally:
        ctx.close()


# ---------- 열어본 기록 — 사장님 쪽 (설계 docs/superpowers/specs/2026-11-30-staff-open-log-design.md 3 · 4절) ----------

OWNER_FLAG = "localStorage.getItem('foodbell-owner-device')"   # 사장님 브라우저 표시 — 있으면 직원 화면이 열어본 기록을 안 남긴다


def test_daily_owner_flag_set_for_owner_only(pc, browser, repo_url, custom_token, test_db, made, share_key):
    """주인으로 일정표 화면이 열려 직원 확인 칸을 받으면 그 브라우저에 사장님 표시(foodbell-owner-device = '1') — 같은 크롬으로
    직원 화면을 열어도 기록이 안 늘게. 보기 명단(직원 계정)으로 열면 남기지 않는다 (로그인 방법은 test_body_role_marks_owner_and_viewer)."""
    open_list(pc, repo_url, DAILY, custom_token(ALLOWED, allowed=True))
    pc.wait_for_function("document.body.dataset.role === 'owner'", timeout=10_000)
    assert pc.evaluate(OWNER_FLAG) is None                         # 목록만 연 동안은 없다 (대조)
    doc_id = new_doc(pc, made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="staff"]', '가짜하나')
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜동 상차림')
    pc.click('#btn-edit')
    wait_confirm(pc, ['직원 확인 0/1 · 아직 1', '가짜하나 | 아직'])
    assert pc.evaluate(OWNER_FLAG) == '1'
    ctx, staff = new_ctx(browser, phone=True)
    try:
        open_list(staff, repo_url, DAILY, custom_token(VIEWER, allowed=False, viewer=True))
        staff.wait_for_function("document.body.dataset.role === 'viewer'", timeout=10_000)
        staff.locator(f'#doc-rows .doc-row[data-id="{doc_id}"]').wait_for(timeout=15_000)
        staff.click(f'#doc-rows .doc-row[data-id="{doc_id}"]')
        wait_view(staff, 'doc')
        staff.wait_for_timeout(4_000)                              # 주인이었다면 확인 칸을 받았을 만큼
        assert staff.evaluate(OWNER_FLAG) is None
        assert staff.errors == [], staff.errors
    finally:
        ctx.close()


NAMES7 = ['가짜일', '가짜이', '가짜삼', '가짜사', '가짜오', '가짜육', '가짜칠']   # 실제 게시판처럼 세 글자 · 한 일정표 최대 7명 (가짜 이름)
# 직원 확인 칸 재기 — 스크롤하지 않는다(기록장 #153). 칸과 그 안 요소 중 화면 밖으로 나가거나 자기 상자를 넘친 것 + 쪽 전체 가로 넘침,
# 글자 있는 요소의 가장 작은 글자, 사진을 자를 칸 아래 끝
CONFIRM_FIT = """() => {
  const cw = document.documentElement.clientWidth;
  const box = document.querySelector('.day-confirm');
  const all = [box, ...box.querySelectorAll('*')];
  const out = all.filter((e) => { const r = e.getBoundingClientRect();
    return r.left < -0.5 || r.right > cw + 0.5 || e.scrollWidth > e.clientWidth + 1; });
  const sizes = all.filter((e) => e.textContent.trim()).map((e) => parseFloat(getComputedStyle(e).fontSize));
  return { cw, over: out.length + (document.documentElement.scrollWidth > cw ? 1 : 0), minfont: Math.min(...sizes),
           bottom: Math.ceil(box.getBoundingClientRect().bottom + window.scrollY) };
}"""


def test_daily_confirm_rows_fit_phone(phone, repo_url, custom_token, test_db, made, share_key, share_marks, share_opens, tmp_path):
    """휴대폰 폭 320(사장님 폰, 기록장 #142) · 360 · 390 에서 직원 확인 칸 — 이름 7개(세 글자) 네 가지 상태 + 이름 모르는 휴대폰 줄이
    화면 밖으로 안 나가고 글자는 14px 이상. 가장 긴 줄 '고친 뒤 안 봄 (…)' 도 칸 안에서 줄을 바꾼다 (2026-11-30 설계 4절 그림 ①-B).
    사진은 pytest 임시 폴더에 confirm-{폭}.png."""
    doc_id = daily_new(phone, repo_url, custom_token(ALLOWED, allowed=True), made)
    phone.click('#btn-edit')
    edit_cell(phone, 'tr.item [data-f="staff"]', ' · '.join(NAMES7))
    edit_cell(phone, 'tr.item [data-f="work"]', '가짜동 상차림')
    phone.click('#btn-edit')
    wait_board(test_db, share_key, lambda e: e.get(doc_id, {}).get('names') == NAMES7 and e[doc_id]['rows'][0]['work'] == '가짜동 상차림')
    phone.wait_for_timeout(2_000)                                  # 고친 것이 다 올라갈 때까지 (아래 기록이 고친 뒤가 되게)
    edited = board(test_db, share_key)[doc_id]['at']
    before = edited - datetime.timedelta(hours=1)                  # 고치기 전 기록 → 고친 뒤 안 봄
    ref = share_marks.document(f'{doc_id}~가짜일')
    ref.set({'sid': doc_id, 'name': '가짜일', 'at': firestore.SERVER_TIMESTAMP})
    share_marks.document(f'{doc_id}~가짜사').set({'sid': doc_id, 'name': '가짜사', 'at': before})
    opened = put_open(share_opens, doc_id, 'devFakeB0001', '가짜이')
    put_open(share_opens, doc_id, 'devFakeC0001', '가짜삼', at=before)
    late = max(put_open(share_opens, doc_id, 'devFakeU0001'), put_open(share_opens, doc_id, 'devFakeU0002'))
    e, b = hm(phone, edited), hm(phone, before)
    wait_confirm(phone, ['직원 확인 1/7 · 열어 봄 1 · 아직 5', f"가짜일 | 확인 {hm(phone, ref.get().to_dict()['at'])}",
                         f'가짜이 | 열어 봄 {hm(phone, opened)} · 이름 안 누름', f'가짜삼 | 고친 뒤 안 봄 ({b} 열어 봄 · {e} 고침)',
                         f'가짜사 | 고친 뒤 안 봄 ({b} 확인 · {e} 고침)', '가짜오 | 아직', '가짜육 | 아직', '가짜칠 | 아직',
                         f'이름 모르는 휴대폰 2대 · {hm(phone, late)} 열어 봄'])
    for w in (320, 360, 390):
        phone.set_viewport_size({'width': w, 'height': 844})
        r = phone.evaluate(CONFIRM_FIT)
        cw, n, f = r['cw'], r['over'], r['minfont']
        print(f"CONFIRM_FIT w={w} cw={cw} overflow={n} minfont={f}")
        phone.screenshot(path=str(tmp_path / f'confirm-{w}.png'), full_page=True,
                         clip={'x': 0, 'y': 0, 'width': w, 'height': r['bottom'] + 16})
        assert cw == w, (w, cw)
        assert n == 0 and f >= 14, (w, r)


def test_daily_view_place_opens_map_and_numbers_call(phone, repo_url, custom_token, made):
    """사장님 일정표 화면(편집 완료 상태)에서도 장소를 누르면 지도(새 창), 번호를 누르면 전화 — 사장님 10-21 저녁
    ('지도는 안되고있어' 캡처가 일정표 화면이었다). 편집 중 · 저장 · 직원 사진에는 링크가 없다."""
    place = '가짜추모공원 #3 & 제례실'
    daily_new(phone, repo_url, custom_token(ALLOWED, allowed=True), made)
    phone.click('#btn-edit')
    edit_cell(phone, 'tr.item [data-f="place"]', place)
    edit_cell(phone, 'tr.item [data-f="tel"]', '010-0000-1234, 010-0000-1235')
    edit_cell(phone, 'tr.item [data-f="lead-tel"]', '010-0000-2000')
    edit_cell(phone, 'tr.item [data-f="guide-tel"]', '02-000-4000')
    phone.click('#btn-edit')
    maps = phone.eval_on_selector_all('tr.item a.map1', 'as => as.map((a) => [a.getAttribute("href"), a.target, a.textContent])')
    assert maps == [['https://m.map.naver.com/search2/search.naver?query=' + urllib.parse.quote(place, safe=''), '_blank', place]]
    calls = phone.eval_on_selector_all('tr.item a.tel1', 'as => as.map((a) => a.getAttribute("href"))')
    assert calls == ['tel:01000001234', 'tel:01000001235', 'tel:01000002000', 'tel:020004000']
    saved = phone.evaluate('window.FoodbellDoc.serialize()')
    assert 'map1' not in saved and 'tel1' not in saved and place.replace('&', '&amp;') in saved   # 저장은 글자만
    # 직원 사진은 글자로 새로 그린 카드라 링크가 없다(10-24 검토 반영) — 화면에서만 밑줄 (대조)
    assert phone.evaluate("getComputedStyle(document.querySelector('tr.item a.map1')).textDecorationLine") == 'underline'
    phone.click('#btn-edit')                                                              # 편집 중에는 글자만
    assert phone.locator('tr.item a.map1, tr.item a.tel1').count() == 0
    assert text_of(phone, 'tr.item [data-f="place"]') == place


STAFF_NOTE = "전화 · 지도는 홈 화면의 '푸드벨 일정' 아이콘을 누르세요"      # 10-24 검토 반영 — 공지 링크는 사라진 적이 있다
STAFF_LIKE = "확인은 '푸드벨 일정'에서 본인 이름을 눌러 주세요 · 고친 내용은 그 화면이 최신입니다"   # 11-24 — 확인은 이름 단추로(밤 8시 알림이 그 기록만 셈)
STAFF_HINT = "직원이시면 단톡방 공지의 '푸드벨 일정' 링크를 누르세요"


def test_daily_photo_ends_with_staff_note(pc, repo_url, custom_token, made):
    """직원에게 가는 사진 맨 아래에 '전화 · 지도는 공지 링크' 한 줄 — 사진 속 글자는 눌리지 않아서 (사장님 10-21 밤).
    그 아래에 '좋아요 해 주세요' 한 줄이 더 붙는다 (사장님 10-23, 이모지는 11-01 뺌). 화면 · 인쇄에는 없다."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    fill_work(pc)
    assert pc.get_by_text(STAFF_NOTE).count() == 0 or pc.get_by_text(STAFF_NOTE).is_hidden()   # 화면에는 없음
    pc.wait_for_function("typeof html2canvas === 'function'", timeout=20_000)
    pc.evaluate("""() => {
        const orig = window.html2canvas;
        window.__notes = [];
        window.html2canvas = (el, o) => orig(el, { ...o, onclone: async (doc, ref) => {
            if (o && o.onclone) await o.onclone(doc, ref);
            const root = ref || doc.querySelector('.shot-cards');   // 사진 = 휴대폰 카드 묶음 (10-24 검토 반영)
            window.__notes.push([...root.querySelector('.shot-foot').children].map((e) => e.textContent.trim()));
        } });
    }""")
    pc.click('#btn-save-file')
    pc.wait_for_function('window.__notes.length >= 1', timeout=60_000)
    assert pc.evaluate('window.__notes[0]') == [STAFF_NOTE, STAFF_LIKE]           # 사진에는 보이고, 맨 아래 두 줄 (차례대로)
    pc.locator('#btn-save-file', has_text='파일로 저장').wait_for(timeout=60_000)   # 다 찍혀 카드 묶음이 치워진 뒤에 본다
    pc.emulate_media(media='print')
    assert pc.get_by_text(STAFF_NOTE).count() == 0 or pc.get_by_text(STAFF_NOTE).is_hidden()   # 인쇄에도 없음
    pc.emulate_media(media='screen')


def test_daily_login_and_denied_point_staff_to_notice(pc, repo_url, custom_token):
    """일정표 주소를 직원이 열었을 때 — 로그인 화면 · 권한 없음 화면 모두 공지의 '푸드벨 일정' 링크로 안내한다.
    다른 서류에는 없다 (대조)."""
    pc.goto(f'{repo_url}{DAILY}')
    wait_view(pc, 'login')
    pc.locator('[data-show="login"]', has_text=STAFF_HINT).wait_for(timeout=5_000)
    pc.goto(f'{repo_url}{DAILY}?testToken={custom_token(DENIED, allowed=False)}')
    pc.get_by_text('권한이 없습니다').wait_for(timeout=20_000)
    pc.locator('[data-show="denied"]', has_text=STAFF_HINT).wait_for(timeout=5_000)
    pc.goto(f'{repo_url}staff-pay.html?testToken={custom_token(DENIED, allowed=False)}')
    pc.get_by_text('권한이 없습니다').wait_for(timeout=20_000)
    assert pc.get_by_text(STAFF_HINT).count() == 0


# ---------- 10-24 검토 반영 (설계 docs/superpowers/specs/2026-10-24-daily-schedule-review-fixes-design.md) ----------

def test_daily_leave_field_and_no_map_field(pc, repo_url, custom_token, test_db, made, share_key):
    """출발 칸 — 보기에서 출발이 보이고, 게시판 한 장에 leave 가 들어간다. 전화 칸은 숫자 자판.
    지도 링크 칸(map)은 2026-10-30 뺐다(사장님 — 장소 글자가 이미 지도 검색을 연다): 편집에도 칸이 없고, 게시판 한 장에도 map 이 없다.
    그 전에 저장된 일정표에 남은 지도 링크 칸은 불러올 때 지우고, 장소 글자는 늘 검색 주소를 연다."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    assert pc.get_attribute('tr.item [data-f="tel"]', 'inputmode') == 'tel'
    assert pc.get_attribute('tr.item [data-f="lead-tel"]', 'inputmode') == 'tel'
    assert pc.get_attribute('tr.item [data-f="guide-tel"]', 'inputmode') == 'tel'
    assert '상주 010' in pc.get_attribute('tr.item [data-f="tel"]', 'data-ph')
    pc.click('#btn-edit')
    assert pc.locator('tr.item [data-f="map"]').count() == 0
    for f, t in [('staff', '가짜직원'), ('leave', '06:30 가게'), ('place', '가짜추모공원'), ('work', '가짜 상차림')]:
        edit_cell(pc, f'tr.item [data-f="{f}"]', t)
    pc.click('#btn-edit')
    assert pc.get_attribute('tr.item:nth-child(1) [data-f="place"] a', 'href') == 'https://m.map.naver.com/search2/search.naver?query=' + urllib.parse.quote('가짜추모공원', safe='')
    assert '06:30 가게' in pc.locator('tr.item:nth-child(1)').inner_text()
    snap = wait_db(test_db.collection('share').document(share_key), lambda s: doc_id in (s.to_dict() or {}).get('entries', {}))
    rows = snap.to_dict()['entries'][doc_id]['rows']
    assert rows[0]['leave'] == '06:30 가게' and 'map' not in rows[0]
    # 10-30 전에 저장된 일정표 — 지도 링크 칸이 든 저장본을 불러오면 그 칸이 사라지고, 장소는 검색 주소
    old = pc.evaluate("() => window.FoodbellDoc.serialize()")
    old = old.replace('data-f="place" data-ph="장소">가짜추모공원</span>',
                      'data-f="place" data-ph="장소">가짜추모공원</span><span class="sub maplink" data-edit data-t="text" data-f="map">https://naver.me/abc</span>')
    assert 'data-f="map"' in old                                   # 바꿔 넣은 것이 실제로 들어갔는지(양성 대조군)
    pc.evaluate("h => window.FoodbellDoc.load(h)", old)
    assert pc.locator('tr.item [data-f="map"]').count() == 0
    assert pc.get_attribute('tr.item:nth-child(1) [data-f="place"] a', 'href').startswith('https://m.map.naver.com/search2/search.naver?query=')
    assert 'data-f="map"' not in pc.evaluate("() => window.FoodbellDoc.serialize()")


def test_daily_contacts_button_fills_tel(pc, repo_url, custom_token, made):
    """'연락처에서' 단추 — 연락처 고르기 창(Contact Picker)이 있는 브라우저(안드로이드 크롬)에서만 줄마다 보이고, 고른 사람의
    '이름 번호' 를 연락처 칸 끝에 ' / ' 로 이어 넣는다. '+82 10-…' 는 '010-…' 로. 번호는 저장 글(HTML)에 단추 없이 글자로만 (사장님 2026-10-30, 갤럭시)."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    assert pc.locator('tr.item .btn-contacts').count() == 0            # 이 PC 크롬에는 창이 없다 — 단추도 없어야 한다(음성 대조군)
    pc.add_init_script("""navigator.contacts = { select: async (props, opts) => { window.__pickOpts = opts; return [
        { name: ['가짜상주'], tel: ['+82 10-0000-1234'] }, { name: [], tel: ['01000005678'] }, { name: ['번호없음'], tel: [] } ]; } }""")
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="tel"]', '010-0000-9999')
    assert pc.locator('tr.item .btn-contacts').count() == 1
    open_more(pc)
    pc.click('tr.item .btn-contacts')
    pc.wait_for_function("document.querySelector('tr.item [data-f=\"tel\"]').textContent.includes('가짜상주')", timeout=5000)
    assert text_of(pc, 'tr.item [data-f="tel"]') == '010-0000-9999 / 가짜상주 010-0000-1234 / 010-0000-5678'   # 번호 없는 사람은 안 들어간다
    assert text_of(pc, '#toast') == '2명의 번호를 연락처 칸에 넣었습니다'   # 멈춘 자리마다 알림 — 사장님 폰에서 조용히 안 들어간 일(10-30)
    # 한 명 고르기 — 여러 명(multiple)이면 이름을 눌러도 체크만 되고 '완료' 를 더 눌러야 해서 사장님 폰에서 '이동이 안 된다' 로 보였다(10-30)
    assert pc.evaluate('window.__pickOpts') == {'multiple': False}
    html = pc.evaluate("() => window.FoodbellDoc.serialize()")
    assert 'btn-contacts' not in html and '가짜상주 010-0000-1234' in html


def test_daily_copy_text_keeps_memo_lines(pc, repo_url, custom_token, made):
    """복사 글 — 출발은 '/ 출발 …', 여러 줄 메모는 다음 줄부터 세 칸 들여 한 줄씩."""
    pc.context.grant_permissions(['clipboard-read', 'clipboard-write'])
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜 상차림')
    edit_cell(pc, 'tr.item [data-f="leave"]', '06:30 가게')
    pc.evaluate("""() => { const m = document.querySelector('tr.item [data-f="memo"]'); m.textContent = '첫 줄\\n둘째 줄';
                           m.dispatchEvent(new Event('input', { bubbles: true })); }""")
    pc.click('#btn-edit')
    pc.click('#btn-copy')
    pc.locator('#btn-copy', has_text='복사됨').wait_for(timeout=5_000)
    lines = pc.evaluate('navigator.clipboard.readText()').strip().splitlines()
    i = next(n for n, l in enumerate(lines) if l.startswith('1. '))
    assert lines[i] == '1. 가짜 상차림 / 출발 06:30 가게' and lines[i + 1] == '   첫 줄' and lines[i + 2] == '   둘째 줄'


def test_daily_funeral_cells_fold_until_opened(pc, repo_url, custom_token, test_db, made):
    """편집 중 장례 여섯 칸이 모두 비면 '장례 칸 펼치기' 단추만, 누르면 펼쳐지고 첫 칸에 커서. 하나라도 적혀 있으면 늘 펼쳐짐.
    저장 HTML 에는 접힘 표시가 없다."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    meet = pc.locator('tr.item td.meet')
    assert meet.locator('button.btn-open').is_visible() and meet.locator('[data-f="lead"]').is_hidden()
    meet.locator('button.btn-open').click()
    assert meet.locator('[data-f="lead"]').is_visible() and pc.evaluate('document.activeElement?.dataset.f') == 'lead'
    assert meet.locator('button.btn-open').count() == 0
    edit_cell(pc, 'tr.item [data-f="hall"]', '가짜장례식장')
    pc.click('#btn-edit')
    pc.click('#btn-edit')                                               # 다시 편집: 적힌 줄은 펼쳐져 있다
    assert meet.locator('button.btn-open').count() == 0 and meet.locator('[data-f="lead"]').is_visible()
    pc.click('tr.addrow button')                                        # 새 줄은 접혀 있다
    assert pc.locator('tr.item:nth-child(2) td.meet button.btn-open').is_visible()
    pc.click('#btn-edit')
    html = wait_db(test_db.collection('docs').document(doc_id), lambda s: '가짜장례식장' in (s.to_dict() or {}).get('html', '')).to_dict()['html']
    assert 'folded' not in html and 'btn-open' not in html


def test_daily_time_has_no_ampm_hint(pc, repo_url, custom_token, test_db, made):
    """'11시20분' 처럼 오전 · 오후가 없어도 편집 중 '오전? 오후?' 를 붙이지 않는다 (사장님 2026-10-28 — 10-24 에 넣은 물음을 뺌)."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    t = pc.locator('tr.item [data-f="time"]')
    edit_cell(pc, 'tr.item [data-f="time"]', '11시20분')
    assert t.get_attribute('data-ampm') is None
    assert '오전? 오후?' not in pc.evaluate("""getComputedStyle(document.querySelector('tr.item [data-f="time"]'), '::after').content""")
    pc.click('#btn-edit')
    html = wait_db(test_db.collection('docs').document(doc_id), lambda s: '11시20분' in (s.to_dict() or {}).get('html', '')).to_dict()['html']
    assert 'data-ampm' not in html


def test_daily_send_asks_when_amount_missing(pc, repo_url, custom_token, made):
    """단위 없는 단가('250')가 있으면 '직원에게 보내기'가 한 번 묻고, 아니오면 사진을 만들지 않고 단추가 돌아온다."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜 상차림')
    edit_cell(pc, 'tr.item [data-f="price"]', '250')
    pc.click('#btn-edit')
    asked = []
    pc.once('dialog', lambda d: (asked.append(d.message), d.dismiss()))
    pc.click('#btn-send')
    pc.wait_for_timeout(800)
    assert asked == ['1번 줄 금액이 비어 있습니다(단위 없음). 그래도 보낼까요?']
    assert pc.locator('#btn-send').inner_text() == '직원에게 보내기' and pc.locator('#btn-send').is_enabled()


def test_daily_stats_line(pc, repo_url, custom_token, made):
    """곱셈 줄 + 단가만 줄 + 단위 없는 줄 → '3건 · 금액 합계 1,250,000원 · 금액 빠진 줄 1'. 0건이면 숨김. 인쇄엔 없음."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    assert pc.locator('.day-stats').is_hidden()
    pc.click('#btn-edit')
    for _ in range(2):
        pc.click('tr.addrow button')
    pc.evaluate("""() => {
        const v = [{ work: '시제', people: '60명', price: '15,000원' }, { work: '평토상', price: '35만' }, { work: '배달', price: '250' }];
        document.querySelectorAll('tr.item').forEach((tr, i) => { for (const [f, t] of Object.entries(v[i])) tr.querySelector(`[data-f="${f}"]`).textContent = t; });
        document.querySelector('tr.item [data-f="work"]').dispatchEvent(new Event('input', { bubbles: true }));
    }""")
    pc.click('#btn-edit')
    assert pc.locator('.day-stats').inner_text() == '3건 · 금액 합계 1,250,000원 · 금액 빠진 줄 1'
    pc.emulate_media(media='print')
    assert pc.locator('.day-stats').is_hidden()
    pc.emulate_media(media='screen')
    assert '금액 합계' not in pc.evaluate('window.FoodbellDoc.serialize()')          # 저장 HTML 에는 없다 (설계 5절)


def watch_shots(page, expr):
    """사진을 찍는 순간의 카드 묶음(사본)에서 expr 로 값을 뽑아 window.__shots 에 모은다."""
    page.wait_for_function("typeof html2canvas === 'function'", timeout=20_000)
    page.evaluate("""(expr) => { window.__shots = []; const o = window.html2canvas;
        window.html2canvas = (el, opt) => o(el, { ...opt, onclone: async (d, ref) => { if (opt.onclone) await opt.onclone(d, ref);
            const root = ref || d.querySelector('.shot-cards'); window.__shots.push(new Function('root', 'return ' + expr)(root)); } }); }""", expr)


def test_daily_photo_is_phone_cards(pc, repo_url, custom_token, made, tmp_path):
    """사진은 카드 묶음 — 폭 1080, 상호 · QR · 인장 없음, 첫 장에 날짜 · 순번 · 전달 메모 · '만듦' 표시, 카드 줄 순서는 cards.js."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="order"]', '가짜1 · 가짜2')
    for f, t in [('staff', '가짜직원'), ('leave', '06:30 가게'), ('time', '오전 10:30'), ('place', '가짜추모공원'), ('tel', '010-0000-0001'),
                 ('work', '가짜 상차림'), ('people', '60명'), ('price', '15,000원')]:
        edit_cell(pc, f'tr.item [data-f="{f}"]', t)
    pc.click('#btn-edit')
    watch_shots(pc, 'root.innerText')
    names, shots, sizes = save_pages(pc, tmp_path)
    assert len(names) == 1 and re.fullmatch(r'\d{4}-\d{2}-\d{2}\.png', names[0]), names   # 날짜는 내일 — 이름 형식만 본다
    assert sizes[0][0] == 1080 and sizes[0][1] / sizes[0][0] <= 16 / 9 * 1.03, sizes
    text = pc.evaluate('window.__shots[0]')
    for s in ('푸드벨 일일 일정표', '순번: 가짜1 · 가짜2', '1번\n오전 10:30 · 가짜직원', '출발', '06:30 가게', '60명 × 15,000원 = 900,000원',
              '만듦', STAFF_NOTE, STAFF_LIKE):
        assert s in text, s
    for s in ('foodbell.kr', '전통 제례', '010-5353-3477', '단위를 적어 주세요', '건 · 금액 합계'):
        assert s not in text, s


def test_daily_tall_card_stays_in_one_photo(pc, repo_url, custom_token, made, tmp_path):
    """메모 40줄짜리 카드가 있어도 사진은 한 장 — 앞뒤 카드까지 잘리지 않고 다 들어간다 (사장님 2026-11-20 '한 장으로')."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    for _ in range(2):
        pc.click('tr.addrow button')
    pc.evaluate("""() => { const trs = document.querySelectorAll('tr.item');
        trs.forEach((tr, i) => { tr.querySelector('[data-f="work"]').textContent = '일 ' + (i + 1); });
        trs[1].querySelector('[data-f="memo"]').textContent = Array.from({ length: 40 }, (_, i) => '주문 글 ' + (i + 1)).join('\\n');
        trs[0].querySelector('[data-f="work"]').dispatchEvent(new Event('input', { bubbles: true })); }""")
    pc.click('#btn-edit')
    names, shots, sizes = save_pages(pc, tmp_path)
    assert len(names) == 1 and shots == [[1, 2, 3]] and sizes[0][1] > 16 / 9 * 1080, (names, shots, sizes)


def test_daily_send_count_and_stamp(phone, repo_url, custom_token, test_db, made):
    """보내기(공유창)마다 차수가 오르고 사진에 '보냄 · N차'. 취소(AbortError)는 안 오른다."""
    doc_id = daily_new(phone, repo_url, custom_token(ALLOWED, allowed=True), made)
    phone.click('#btn-edit')
    edit_cell(phone, 'tr.item [data-f="work"]', '가짜 상차림')
    phone.click('#btn-edit')
    watch_shots(phone, "root.querySelector('.shot-stamp').textContent")
    phone.evaluate("""() => { navigator.canShare = () => true; window.__shares = 0;
        navigator.share = () => { window.__shares++; return window.__shares === 1 ? Promise.reject(Object.assign(new Error('x'), { name: 'AbortError' })) : Promise.resolve(); }; }""")
    for _ in range(3):
        phone.click('#btn-send')
        phone.locator('#btn-send', has_text='준비 중').wait_for(timeout=10_000)
        phone.locator('#btn-send', has_text='직원에게 보내기').wait_for(timeout=60_000)
    stamps = phone.evaluate('window.__shots')
    assert [s.split(' ', 2)[2] for s in stamps] == ['보냄 · 1차', '보냄 · 1차', '보냄 · 2차'], stamps
    sent = re.compile(r'data-k="sent"[^>]*>2<')
    html = wait_db(test_db.collection('docs').document(doc_id), lambda s: sent.search((s.to_dict() or {}).get('html', ''))).to_dict()['html']
    assert sent.search(html)


# ---------- 10-24 저녁 사장님 요청: 연기 · 취소 표시, 같은 날짜 일정표 물음 ----------

def mark(page, row, state):
    """편집 중 그 줄의 [연기] · [취소] 단추를 누른다."""
    open_more(page)
    page.click(f'tr.item:nth-child({row}) .btn-state[data-set="{state}"]')


def badges(page):
    """줄마다 번호 칸 옆의 표시 글자 — 표시가 없으면 ''."""
    return page.eval_on_selector_all('tr.item', "trs => trs.map((tr) => tr.querySelector('td.c .state')?.textContent || '')")


def test_daily_row_state_marks_row_and_leaves_total(pc, repo_url, custom_token, test_db, made, share_key):
    """줄마다 [연기] · [취소] — 누르면 켜지고 다시 누르면 풀리며, 둘 중 하나만. 표시한 줄은 번호 옆 · 복사 글 · 직원 게시판에 붙고
    사장님 한 줄의 건수 · 합계 · 금액 빠진 줄에서는 빠진다. 다시 열어도 남는다 (사장님 10-24 저녁 — 메모에 '연기'만 적으면 사진에서 똑같아 보였다)."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    for _ in range(2):
        pc.click('tr.addrow button')
    pc.evaluate("""() => {
        const v = [{ work: '가짜 시제', price: '120만' }, { work: '가짜 평토상', price: '35만' }, { work: '가짜 제사', price: '250' }];
        document.querySelectorAll('tr.item').forEach((tr, i) => { for (const [f, t] of Object.entries(v[i])) tr.querySelector(`[data-f="${f}"]`).textContent = t; });
        document.querySelector('tr.item [data-f="work"]').dispatchEvent(new Event('input', { bubbles: true }));
    }""")
    mark(pc, 1, '연기')
    mark(pc, 1, '연기')                                   # 다시 누르면 풀린다
    mark(pc, 2, '연기')
    mark(pc, 3, '연기')
    mark(pc, 3, '취소')                                   # 둘 중 하나만 — 연기에서 취소로
    assert badges(pc) == ['', '연기', '취소']
    pressed = pc.eval_on_selector_all('tr.item .btn-state', "bs => bs.map((b) => b.dataset.set + ':' + b.getAttribute('aria-pressed'))")
    assert pressed == ['연기:false', '취소:false', '연기:true', '취소:false', '연기:false', '취소:true']
    pc.click('#btn-edit')
    assert pc.locator('.day-stats').inner_text() == '1건 · 금액 합계 1,200,000원 · 연기 1 · 취소 1'   # 단위 없는 3번(취소)은 '금액 빠진 줄'에도 안 든다
    text = pc.evaluate('window.FoodbellDoc.summary().text').splitlines()
    assert '1. 가짜 시제 1,200,000원' in text and '2. [연기] 가짜 평토상 350,000원' in text and '3. [취소] 가짜 제사' in text, text
    entries = wait_board(test_db, share_key, lambda e: [r.get('state') for r in e.get(doc_id, {}).get('rows', [])] == ['', '연기', '취소'])
    assert [r['no'] for r in entries[doc_id]['rows']] == [1, 2, 3]
    wait_db(test_db.collection('docs').document(doc_id), lambda s: '취소' in s.get('html'))
    open_doc(pc, repo_url, DAILY, doc_id)                 # 다시 열어도 남는다(저장된 화면)
    pc.locator('tr.item td.c .state').first.wait_for(timeout=15_000)
    assert badges(pc) == ['', '연기', '취소']


def test_daily_send_skips_state_rows_in_amount_check(phone, repo_url, custom_token, made):
    """취소 · 연기한 줄의 단위 없는 단가는 '금액이 비어 있습니다' 물음에 안 든다 — 묻지 않고 사진을 넘긴다."""
    daily_new(phone, repo_url, custom_token(ALLOWED, allowed=True), made)
    stub_share(phone)
    phone.click('#btn-edit')
    edit_cell(phone, 'tr.item [data-f="work"]', '가짜 상차림')
    edit_cell(phone, 'tr.item [data-f="price"]', '250')
    mark(phone, 1, '취소')
    phone.click('#btn-edit')
    asked = []
    phone.on('dialog', lambda d: (asked.append(d.message), d.dismiss()))
    phone.click('#btn-send')
    assert shared(phone, 1)['files'] >= 1
    assert asked == []


def test_daily_photo_marks_state(pc, repo_url, custom_token, made, tmp_path):
    """직원 사진 카드에도 연기 · 취소 표시가 머리 맨 앞에 — 표시 없는 카드에는 없다."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    pc.click('tr.addrow button')
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="work"]', '가짜 시제')
    edit_cell(pc, 'tr.item:nth-child(2) [data-f="work"]', '가짜 제사')
    mark(pc, 2, '연기')
    pc.click('#btn-edit')
    watch_shots(pc, "[...root.querySelectorAll('article.card:not([data-shot-hide]) .head')].map((h) => h.innerText)")
    save_pages(pc, tmp_path)
    heads = pc.evaluate('window.__shots')[0]
    assert len(heads) == 2 and not heads[0].startswith('연기') and heads[1].startswith('연기'), heads


def test_daily_new_asks_when_same_date_exists(pc, repo_url, custom_token, test_db, made, no_daily):
    """'새 일정표'를 누를 때 같은 날짜(내일) 일정표가 이미 있으면 묻는다 — 취소 = 있는 일정표를 연다(새로 안 만듦),
    확인 = 그래도 새로 만든다. 날짜가 다르면 묻지 않는다 (10-21 같은 날 일정표가 넷 생겨 직원 화면에 빈 일정이 먼저 떴다)."""
    token = custom_token(ALLOWED, allowed=True)
    first = daily_new(pc, repo_url, token, made)

    def touch(memo):
        """한 글자라도 적어야 남는다 — 안 고친 새 일정표는 떠날 때 지운다 (10-26). 새 일정표는 앞 것의 메모를 물려받으니 장마다 다른 글자로."""
        pc.click('#btn-edit')
        edit_cell(pc, '[data-k="memo"]', memo)
        pc.click('#btn-edit')

    touch('가짜 메모 1')

    def daily_ids():
        return sorted(d.id for d in test_db.collection('docs').where('kind', '==', 'daily-schedule').stream())

    def to_list():
        pc.click('#btn-list')
        wait_view(pc, 'list')
        pc.locator(f'#doc-rows .doc-row[data-id="{first}"]').wait_for(timeout=15_000)

    def press_new():
        pc.click('#doc-new')
        pc.wait_for_url(re.compile(r'\?id='), timeout=20_000)
        wait_view(pc, 'doc')
        return pc.evaluate("new URLSearchParams(location.search).get('id')")

    asked = []
    to_list()
    pc.once('dialog', lambda d: (asked.append(d.message), d.dismiss()))
    assert press_new() == first                                    # 취소 → 있는 일정표가 열린다
    assert len(asked) == 1 and asked[0].startswith(f'{expected_label("TOMORROW")} 일정표가 이미 있습니다'), asked
    assert daily_ids() == [first]                                  # 새로 만들지 않았다

    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="date"]', kr_date(datetime.date.today()))   # 있는 것을 오늘 날짜로 → 내일 일정표는 없다
    pc.click('#btn-edit')
    wait_db(test_db.collection('docs').document(first), lambda s: s.get('label') == day_label(datetime.date.today()))
    to_list()
    asked.clear()

    def record(d):
        asked.append(d.message)
        d.dismiss()

    pc.on('dialog', record)
    second = press_new()
    pc.remove_listener('dialog', record)
    made.append(second)
    assert second != first and asked == []                         # 날짜가 다르면 묻지 않는다

    touch('가짜 메모 2')
    pc.click('#btn-list')
    wait_view(pc, 'list')
    pc.locator(f'#doc-rows .doc-row[data-id="{second}"]').wait_for(timeout=15_000)
    pc.once('dialog', lambda d: (asked.append(d.message), d.accept()))
    third = press_new()
    made.append(third)
    assert third not in (first, second) and len(asked) == 1        # 확인 → 그래도 새로 만든다
    wait_db(test_db.collection('docs').document(third), lambda s: s.exists)


# ---------- 11-18 일정표 보완 (보완목록 1 · 2 · 13번) ----------

UNREAD = '날짜를 못 읽어 직원 화면에 올라가지 않습니다'


def nearest_day(month, day):
    """연도 없이 친 날짜 — 오늘 포함 가까운 앞날(오늘보다 지났으면 다음 해)."""
    t = datetime.date.today()
    d = datetime.date(t.year, month, day)
    return d if d >= t else datetime.date(t.year + 1, month, day)


def test_daily_date_without_year_reads_nearest_day(pc, repo_url, custom_token, test_db, made, no_daily):
    """연도 없는 날짜('11월 19일' · '11/19')는 오늘 포함 가까운 앞날로, 두 자리 연도('26년 …')는 적힌 대로 읽고,
    칸을 떠나면 '2026년 11월 19일' 꼴로 고쳐 적는다 — 요일 · 음력이 따라온다. 전에는 못 읽어 직원 화면에서 그 일정표가 빠졌다."""
    today = datetime.date.today()
    tomorrow = today + datetime.timedelta(days=1)
    past = today - datetime.timedelta(days=1)
    if (past.month, past.day) == (2, 29):                          # 다음 해에 없는 날은 피한다
        past -= datetime.timedelta(days=1)
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    for typed, want in [
        (f'{tomorrow.month}월 {tomorrow.day}일', tomorrow),
        (f'{today.month}/{today.day}', today),                                     # 오늘도 앞날에 든다
        (f'{past.month}월 {past.day}일', nearest_day(past.month, past.day)),       # 지난 날 → 다음 해
        (f'{tomorrow.year % 100}년 {tomorrow.month}월 {tomorrow.day}일', tomorrow),  # 두 자리 연도는 적힌 대로
        (f'{tomorrow.year % 100}.{tomorrow.month}.{tomorrow.day}', tomorrow),      # 점으로 이은 두 자리 연도도 (사장님 11-18)
        (f'{tomorrow.year}.{tomorrow.month}.{tomorrow.day}', tomorrow),            # 전부터 읽던 꼴도 그대로 읽는다
    ]:
        edit_cell(pc, '[data-k="date"]', typed)
        got = text_of(pc, '[data-k="date"]') + ' ' + text_of(pc, '[data-k="dow"]')
        assert got == day_label(want), (typed, got)
        assert text_of(pc, '[data-k="lunar"]').startswith('음력 '), typed
    pc.click('#btn-edit')
    wait_db(test_db.collection('docs').document(doc_id), lambda s: s.get('label') == day_label(tomorrow))


def test_daily_unreadable_date_warns_on_screen_only(pc, repo_url, custom_token, test_db, made, no_daily, tmp_path):
    """그래도 못 읽는 날짜면 날짜 아래 한 줄 — 화면에서만. 인쇄 · 저장 HTML(serialize) · 직원 사진(카드)에는 없다.
    읽히는 날짜로 고치면 줄이 없어진다(대조)."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    warn = pc.locator('.day-warn')
    set_text(pc, '[data-k="date"]', '2월 30일')                     # 없는 날 — 어느 해로도 못 읽는다
    assert warn.is_hidden()                                        # 날짜 칸에서 치는 동안은 안 띄운다
    pc.keyboard.press('Tab')
    assert warn.is_visible()                                       # 칸을 떠나면 바로
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜동 상차림')
    pc.click('#btn-edit')
    assert warn.count() == 1 and warn.is_visible() and warn.inner_text().strip() == UNREAD
    pc.emulate_media(media='print')
    assert warn.is_hidden()
    pc.emulate_media(media='screen')
    saved = pc.evaluate('window.FoodbellDoc.serialize()')
    assert '가짜동 상차림' in saved and UNREAD not in saved
    snap = wait_db(test_db.collection('docs').document(doc_id), lambda s: '가짜동 상차림' in (s.to_dict() or {}).get('html', ''))
    assert UNREAD not in snap.get('html')
    watch_shots(pc, 'root.textContent')
    save_pages(pc, tmp_path)
    shot = pc.evaluate('window.__shots')[0]
    assert '가짜동 상차림' in shot and UNREAD not in shot
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="date"]', kr_date(datetime.date.today() + datetime.timedelta(days=1)))   # 읽히는 날짜로 고치면
    assert warn.is_hidden()


def test_daily_date_change_asks_when_same_date_exists(pc, repo_url, custom_token, test_db, made, no_daily):
    """날짜 칸을 떠날 때 날짜가 바뀌었고 다른 일정표에 같은 날짜가 있으면 묻는다 — 취소 = 칸에 들어오기 전 날짜로, 확인 = 그대로.
    같은 날짜가 없으면 · 안 바꾸고 떠나면 묻지 않는다 (10-21 같은 날 일정표 넷과 같은 뿌리, 보완목록 2번)."""
    token = custom_token(ALLOWED, allowed=True)
    tomorrow = datetime.date.today() + datetime.timedelta(days=1)
    later = tomorrow + datetime.timedelta(days=1)
    first = daily_new(pc, repo_url, token, made)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="memo"]', '가짜 메모 1')                # 안 고친 새 일정표는 떠날 때 지운다 (10-26)
    pc.click('#btn-edit')
    wait_db(test_db.collection('docs').document(first), lambda s: s.get('label') == day_label(tomorrow))
    pc.click('#btn-list')
    wait_view(pc, 'list')
    pc.locator(f'#doc-rows .doc-row[data-id="{first}"]').wait_for(timeout=15_000)
    new_doc(pc, made)                                              # 둘째 — 같은 내일이지만 new_doc 이 '그래도 새로 만들기'
    asked, answer = [], {'ok': False}

    def on_dialog(d):
        asked.append(d.message)
        if answer['ok']:
            d.accept()
        else:
            d.dismiss()

    def asked_by(n, wait=4_000):
        """물음이 n 개가 될 때까지(아니면 wait ms) — 저장소 목록을 읽고 묻는 것이라 칸을 떠난 뒤 조금 늦다."""
        for _ in range(wait // 250):
            if len(asked) >= n:
                break
            pc.wait_for_timeout(250)
        return list(asked)

    pc.on('dialog', on_dialog)
    try:
        pc.click('#btn-edit')
        edit_cell(pc, '[data-k="date"]', kr_date(later))            # 같은 날짜가 없는 날 → 묻지 않는다 (대조)
        assert asked_by(1) == []
        edit_cell(pc, '[data-k="date"]', kr_date(tomorrow))         # 첫째와 같은 날 → 묻는다 · 취소 → 되돌림
        got = asked_by(1)
        assert got == [f'{day_label(tomorrow)} 일정표가 이미 있습니다.\n\n[확인] 이 날짜 그대로 두기\n[취소] 원래 날짜로 되돌리기'], got
        pc.locator('[data-k="date"]', has_text=kr_date(later)).wait_for(timeout=5_000)
        assert text_of(pc, '[data-k="dow"]') == day_label(later).split(' ')[-1]
        answer['ok'] = True
        edit_cell(pc, '[data-k="date"]', kr_date(tomorrow))         # 다시 → 확인 → 그대로
        assert len(asked_by(2)) == 2
        pc.wait_for_timeout(500)
        assert text_of(pc, '[data-k="date"]') == kr_date(tomorrow)
        pc.click('[data-k="date"]')                                 # 안 바꾸고 떠나면 묻지 않는다
        pc.keyboard.press('Tab')
        assert len(asked_by(3)) == 2
    finally:
        pc.remove_listener('dialog', on_dialog)


def test_daily_date_check_skips_itself_and_unreadable_list(pc, repo_url, custom_token, made):
    """같은 날짜 찾기는 이 일정표(주소의 ?id=)를 빼고 본다 · 목록을 못 읽으면 묻지 않고 넘어간다(편집을 막지 않게).
    목록은 recentDocs 를 바꿔 끼워 정한다 — 다른 일정표에 있으면 묻는 것도 대조로 같이 본다."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    d2, d3, d4 = (datetime.date.today() + datetime.timedelta(days=n) for n in (2, 3, 4))
    asked = []

    def on_dialog(d):
        asked.append(d.message)
        d.dismiss()

    def give(rows):
        pc.evaluate('(rows) => { window.FoodbellDoc.recentDocs = () => Promise.resolve(rows); }', rows)

    pc.on('dialog', on_dialog)
    try:
        pc.click('#btn-edit')
        give([{'id': doc_id, 'doc': {'label': day_label(d2)}}])     # 같은 날짜는 자기 자신뿐
        edit_cell(pc, '[data-k="date"]', kr_date(d2))
        pc.wait_for_timeout(1_500)
        assert asked == [] and text_of(pc, '[data-k="date"]') == kr_date(d2)
        give([{'id': 'other-fake', 'doc': {'label': day_label(d3)}}])   # 다른 일정표에 있으면 묻는다 (대조)
        edit_cell(pc, '[data-k="date"]', kr_date(d3))
        pc.locator('[data-k="date"]', has_text=kr_date(d2)).wait_for(timeout=5_000)   # 취소 → 되돌림
        assert len(asked) == 1
        pc.evaluate("() => { window.FoodbellDoc.recentDocs = () => Promise.reject(new Error('가짜 끊김')); }")   # 목록을 못 읽으면
        edit_cell(pc, '[data-k="date"]', kr_date(d4))
        pc.wait_for_timeout(1_500)
        assert len(asked) == 1 and text_of(pc, '[data-k="date"]') == kr_date(d4)
    finally:
        pc.remove_listener('dialog', on_dialog)


def test_daily_toolbar_text_is_14px_on_pc(pc, repo_url, custom_token, made):
    """PC 폭 도구 단추 글자도 14px — 글자는 14px 이상 (휴대폰 폭은 전부터 14px, 보완목록 13번)."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    sizes = pc.locator('.toolbar button:visible').evaluate_all('(bs) => bs.map((b) => getComputedStyle(b).fontSize)')
    assert sizes and set(sizes) == {'14px'}, sizes


# ---------- 11-18 일정표 보완 (보완목록 5 · 7 · 8번) ----------

def name_buttons(page):
    """편집 중 담당 칸 아래 이름 단추들의 글자."""
    return page.eval_on_selector_all('.staff-pick button', 'bs => bs.map((b) => b.textContent)')


def pick_name(page, name, tap=False):
    """이름 단추 하나를 누른다(tap 이면 손가락으로)."""
    b = page.locator('.staff-pick button').filter(has_text=re.compile(f'^{name}$'))
    b.tap() if tap else b.click()


def fake_recent(page, staff_cells):
    """최근 일정표 목록을 가짜로 — 담당 칸 글자들이 든 일정표 한 장. 서버는 안 읽는다."""
    html = ''.join(f'<b data-f="staff">{s}</b>' for s in staff_cells)
    page.evaluate('(html) => { window.FoodbellDoc.recentDocs = () => Promise.resolve([{ id: "fake", doc: { html } }]); }', html)


def sizes_of(page, sel):
    """보이는 단추마다 (높이, 글자 크기 px, 왼쪽, 오른쪽)."""
    return page.locator(sel).evaluate_all("""(bs) => bs.map((b) => { const r = b.getBoundingClientRect();
        return [r.height, parseFloat(getComputedStyle(b).fontSize), r.left, r.right]; })""")


def test_daily_staff_name_buttons_fill_staff_cell(pc, repo_url, custom_token, test_db, made):
    """편집 중 담당 칸을 누르면 그 칸 아래에 최근 일정표들의 담당 이름 단추 — 담당 글자를 staffNames 로 나눠 한 번씩(괄호 '(보조)' 는 뗌).
    누르면 칸 끝에 ' · ' 로 이어 넣고(비었으면 이름만) 칸은 닫히지 않는다. 이미 칸에 있는 이름은 다시 안 넣는다.
    목록은 처음 한 번만 읽는다. 칸을 떠나면 단추가 없어지고, 저장 HTML · 인쇄에는 없다 (보완목록 5번)."""
    token = custom_token(ALLOWED, allowed=True)
    first = daily_new(pc, repo_url, token, made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="staff"]', '가짜일 · 가짜이(보조)')
    pc.click('#btn-edit')
    wait_db(test_db.collection('docs').document(first), lambda s: '가짜이(보조)' in (s.to_dict() or {}).get('html', ''))
    pc.click('#btn-list')
    wait_view(pc, 'list')
    pc.locator(f'#doc-rows .doc-row[data-id="{first}"]').wait_for(timeout=15_000)
    doc_id = new_doc(pc, made)
    pc.evaluate("""() => { const r = window.FoodbellDoc.recentDocs; window.__reads = 0;
        window.FoodbellDoc.recentDocs = (n) => { window.__reads++; return r(n); }; }""")
    pc.click('#btn-edit')
    assert pc.locator('.staff-pick').count() == 0                  # 담당 칸을 누르기 전에는 없다
    staff = pc.locator('tr.item [data-f="staff"]')
    staff.click()
    pc.locator('.staff-pick button').filter(has_text=re.compile('^가짜이$')).wait_for(timeout=15_000)
    names = name_buttons(pc)
    assert '가짜일' in names and '가짜이' in names and '가짜이(보조)' not in names and len(names) == len(set(names)), names
    assert pc.locator('tr.item td.crew .staff-pick').count() == 1
    for h, px, _, _ in sizes_of(pc, '.staff-pick button'):
        assert h >= 44 and px >= 14, (h, px)
    pick_name(pc, '가짜이')
    assert staff.text_content() == '가짜이'                         # 비었으면 이름만
    assert pc.evaluate('document.activeElement?.dataset.f') == 'staff' and pc.locator('.staff-pick').count() == 1   # 칸이 안 닫힌다
    pick_name(pc, '가짜일')
    assert staff.text_content() == '가짜이 · 가짜일'
    pick_name(pc, '가짜이')                                        # 이미 있는 이름은 다시 안 넣는다
    assert staff.text_content() == '가짜이 · 가짜일'
    html = pc.evaluate('window.FoodbellDoc.serialize()')
    assert '가짜이 · 가짜일' in html and 'staff-pick' not in html
    pc.emulate_media(media='print')
    assert pc.locator('.staff-pick').is_hidden()
    pc.emulate_media(media='screen')
    pc.keyboard.press('Tab')                                       # 칸을 떠나면 없어진다
    assert pc.locator('.staff-pick').count() == 0
    pc.click('tr.addrow button')
    pc.click('tr.item:nth-child(2) [data-f="staff"]')              # 다른 줄 담당 칸 — 목록은 다시 안 읽는다
    pc.locator('tr.item:nth-child(2) .staff-pick button').first.wait_for(timeout=15_000)
    assert pc.evaluate('window.__reads') == 1
    pc.click('#btn-edit')
    assert pc.locator('.staff-pick').count() == 0
    snap = wait_db(test_db.collection('docs').document(doc_id), lambda s: '가짜이 · 가짜일' in (s.to_dict() or {}).get('html', ''))
    assert 'staff-pick' not in snap.get('html')


def test_daily_staff_name_buttons_hidden_without_names(pc, repo_url, custom_token, made):
    """이름 목록이 비거나 못 읽으면 담당 칸을 눌러도 단추 줄이 없다 — 칸은 손으로 그대로 친다."""
    token = custom_token(ALLOWED, allowed=True)
    for fake in ('() => Promise.resolve([])', "() => Promise.reject(new Error('가짜 끊김'))"):
        daily_new(pc, repo_url, token, made)
        pc.evaluate(f'() => {{ window.FoodbellDoc.recentDocs = {fake}; }}')
        pc.click('#btn-edit')
        pc.click('tr.item [data-f="staff"]')
        pc.wait_for_timeout(1_000)
        assert pc.locator('.staff-pick').count() == 0, fake
        pc.keyboard.type('가짜손')
        assert text_of(pc, 'tr.item [data-f="staff"]') == '가짜손', fake


def test_daily_staff_name_buttons_skip_hidden_words(pc, repo_url, custom_token, made):
    """사장님이 지워 달라고 한 글자(장소 · 메모 · 붙은 이름 — 2026-11-22 캡처의 담당 단추)는 최근 일정표 담당 칸에 있어도 단추로 안 나온다.
    글자가 똑같을 때만 뺀다 — 같은 칸에 함께 적힌 다른 이름('가짜일' · '가짜이')은 그대로 나온다."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    fake_recent(pc, ['가짜일 · 서병선 · 춘천 · 전달, 일회용', '문수산수목장 용달 · 장진우 · 차준철', '무명가 방이동 픽업 · 가짜이',
                     '도우미 · 도우미남자1명 · 도우미1명', '서사장 · 최인식박매호 · 최인식박맹호 · 도우미2명 · 무지개추모공원',
                     '두우미1명 · 무지개추목공원'])
    pc.click('#btn-edit')
    pc.click('tr.item [data-f="staff"]')
    pc.locator('.staff-pick button').first.wait_for(timeout=15_000)
    assert name_buttons(pc) == ['가짜일', '가짜이']


def test_daily_staff_names_float_wide_on_pc(pc, repo_url, custom_token, made):
    """PC 폭에서는 이름 단추를 담당 칸 아래 넓은 상자로 띄워 가로로 늘어놓는다 — 10명이어도 줄 높이가 안 늘고, 한 줄에 여럿,
    상자는 화면 안, 아래 줄을 덮은 단추도 눌린다. 전에는 좁은 칸에 한 줄에 하나씩 쌓여 줄이 약 480px 늘었다 (사장님 11-18 오후).
    줄 사이 구분선은 진한 갈색 4px (사장님 12-07 그림 A '번호 도장' — 11-18 오후 'B' 의 진한 베이지 2px 에서 바꿈)."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    fake_recent(pc, ['가짜일 · 가짜이 · 가짜삼', '가짜사 · 가짜오', '가짜육칠팔', '가짜구 · 가짜십 · 가짜십일', '가짜십이번'])
    pc.click('#btn-edit')
    pc.click('tr.addrow button')
    first = pc.locator('tr.item').first
    before = first.evaluate('(r) => r.getBoundingClientRect().height')
    pc.click('tr.item:nth-child(1) [data-f="staff"]')
    pc.locator('.staff-pick button').first.wait_for(timeout=15_000)
    assert len(name_buttons(pc)) == 10
    after = first.evaluate('(r) => r.getBoundingClientRect().height')
    assert after - before < 4, (before, after)
    tops = {round(t) for t in pc.locator('.staff-pick button').evaluate_all('(bs) => bs.map((b) => b.getBoundingClientRect().top)')}
    assert 1 < len(tops) <= 3, tops                                  # 10개가 두세 줄 (전에는 10줄)
    box = pc.locator('.staff-pick').evaluate('(b) => { const r = b.getBoundingClientRect(); return [r.left, r.right, innerWidth]; }')
    assert box[0] >= 0 and box[1] <= box[2], box
    pick_name(pc, '가짜십이번')                                      # 둘째 줄 위에 떠 있는 단추
    assert text_of(pc, 'tr.item [data-f="staff"]') == '가짜십이번'
    line = pc.locator('tr.item:nth-child(1) td').first.evaluate(
        '(td) => { const s = getComputedStyle(td); return [s.borderBottomWidth, s.borderBottomColor]; }')
    assert line == ['4px', 'rgb(92, 69, 25)'], line


def test_daily_new_edit_buttons_fit_phone(phone, repo_url, custom_token, made):
    """390px 휴대폰 카드 모양: 담당 이름 단추 줄 · 줄 옮기기 단추가 화면 밖으로 넘치지 않고, 단추는 44px · 14px 이상.
    손가락으로 이름을 눌러도 담당 칸이 안 닫힌다 (보완목록 5 · 8번). 연락처 단추까지 나오는 갤럭시 크롬 모양으로 잰다."""
    phone.add_init_script('navigator.contacts = { select: async () => [] };')
    daily_new(phone, repo_url, custom_token(ALLOWED, allowed=True), made)
    assert phone.evaluate('document.documentElement.clientWidth') == 390
    fake_recent(phone, ['가짜일 · 가짜이 · 가짜삼', '가짜사 · 가짜오', '가짜육칠팔', '가짜구 · 가짜십 · 가짜십일', '가짜십이번'])
    phone.click('#btn-edit')
    phone.click('tr.addrow button')
    phone.tap('tr.item:nth-child(1) [data-f="staff"]')
    phone.locator('.staff-pick button').first.wait_for(timeout=15_000)
    assert len(name_buttons(phone)) == 10
    pick_name(phone, '가짜오', tap=True)
    assert text_of(phone, 'tr.item [data-f="staff"]') == '가짜오'
    assert phone.evaluate('document.activeElement?.dataset.f') == 'staff' and phone.locator('.staff-pick').count() == 1
    open_more(phone)
    assert phone.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
    for sel in ('.staff-pick button', 'tr.item .btn-move'):
        got = sizes_of(phone, sel)
        assert got, sel
        for h, px, left, right in got:
            assert h >= 44 and px >= 14 and left >= 0 and right <= 390, (sel, h, px, left, right)
    assert phone.locator('tr.item:nth-child(1) .btn-contacts').count() == 1


def test_daily_staff_names_four_per_row_on_phone(phone, repo_url, custom_token, made):
    """휴대폰 카드 모양에서 담당 이름 단추는 한 줄에 넷 — 단추 줄을 번호 칸 아래까지 넓혀 카드 폭을 다 쓴다.
    전에는 담당 칸 폭에서 둘씩 쌓여 아래로 길게 내려갔다(사장님 2026-11-23 캡처 — 화면을 크게 쓴 폰은 320px 쯤).
    세 글자 이름은 한 줄 그대로, 긴 이름은 자기 단추 안에서 줄을 바꿔 옆 단추 · 화면 밖으로 안 나간다."""
    daily_new(phone, repo_url, custom_token(ALLOWED, allowed=True), made)
    fake_recent(phone, ['가짜일 · 가짜이 · 가짜삼 · 가짜사', '가짜오 · 가짜육 · 가짜칠 · 가짜팔', '가짜구 · 가짜십 · 가짜아주긴이름이다'])
    phone.click('#btn-edit')
    phone.tap('tr.item [data-f="staff"]')
    phone.locator('.staff-pick button').first.wait_for(timeout=15_000)
    for width in (390, 360, 320):
        phone.set_viewport_size({'width': width, 'height': 844})
        got = phone.locator('.staff-pick button').evaluate_all("""(bs) => bs.map((b) => { const r = b.getBoundingClientRect(), g = document.createRange();
            g.selectNodeContents(b);
            return [Math.round(r.top), r.left, r.right, r.height, b.scrollWidth <= b.clientWidth, g.getClientRects().length, b.textContent]; })""")
        tops = [g[0] for g in got]
        assert [tops.count(t) for t in sorted(set(tops))] == [4, 4, 3], (width, tops)
        for top, left, right, h, fits, lines, name in got:
            assert left >= 0 and right <= width and fits and h >= 44 and right - left >= 44, (width, name, left, right, h, fits)
            assert lines == 1 or name == '가짜아주긴이름이다', (width, name, lines)
        edge = phone.evaluate("[document.querySelector('.staff-pick').getBoundingClientRect().left, document.querySelector('tr.item td.c').getBoundingClientRect().left]")
        assert abs(edge[0] - edge[1]) <= 1, (width, edge)


SHOWN = "(e) => getComputedStyle(e).display !== 'none'"   # 선택자 글은 page.locator(sel) 로 넘긴다 (test_selector_trap.py)


def test_daily_phone_header_is_one_line(phone, repo_url, custom_token, made):
    """휴대폰 화면의 맨 위 머리글은 한 줄 — 소개 글 · 전화번호 · 주소는 화면에서만 숨긴다. 사장님 폰(320px 쯤)에서 머리글 때문에
    첫 줄이 나오기까지 휴대폰 한 화면이 넘었다(2026-11-24 카운슬 3번). 인쇄 · PC 화면은 그대로 — 소개 글 · 전화번호가 보인다."""
    daily_new(phone, repo_url, custom_token(ALLOWED, allowed=True), made)
    for editing in (False, True):
        if editing:
            phone.click('#btn-edit')
        for width in (390, 360, 320):
            phone.set_viewport_size({'width': width, 'height': 844})
            h, sw, cw = phone.evaluate("(() => { const m = document.querySelector('.masthead'); return [m.getBoundingClientRect().height, m.scrollWidth, m.clientWidth]; })()")
            assert h <= 64 and sw <= cw + 2, (width, editing, h, sw, cw)   # +2 — 기운 인장(-4도)의 모서리가 종이 여백으로 1px 나온다
            for sel in ('.brand-tag', '.brand-tel', '.brand-url'):
                assert not phone.locator(sel).first.evaluate(SHOWN), (width, editing, sel)
            for sel in ('.brand-name', '.doc-title', '.seal'):
                assert phone.locator(sel).first.evaluate(SHOWN), (width, editing, sel)
    phone.emulate_media(media='print')
    for sel in ('.brand-tag', '.brand-tel'):
        assert phone.locator(sel).first.evaluate(SHOWN), ('인쇄', sel)
    phone.emulate_media(media='screen')
    phone.set_viewport_size({'width': 1280, 'height': 900})
    for sel in ('.brand-tag', '.brand-tel', '.brand-url'):
        assert phone.locator(sel).first.evaluate(SHOWN), ('PC', sel)


def test_daily_phone_date_and_memo_use_full_width(phone, repo_url, custom_token, made):
    """휴대폰에서 날짜 뒤 요일 '(수)' 는 날짜와 같은 줄에, 맨 위 전달 메모는 이름표를 위로 올려 글 칸이 폭을 다 쓴다.
    사장님 폰(320px)에서 '(수)' 가 다음 줄로 떨어지고 메모 글 칸이 화면 반쪽이었다(2026-11-24 카운슬 4번)."""
    daily_new(phone, repo_url, custom_token(ALLOWED, allowed=True), made)
    phone.click('#btn-edit')
    edit_cell(phone, '[data-k="memo"]', '가짜 전달 메모입니다 길게 적어 봅니다')
    for editing in (True, False):
        if not editing:
            phone.click('#btn-edit')
        for width in (390, 360, 320):
            phone.set_viewport_size({'width': width, 'height': 844})
            d, w, b, s, p = phone.evaluate("""(() => ['[data-k="date"]', '[data-k="dow"]', 'section > p.memo b', 'section > p.memo [data-k="memo"]', 'section > p.memo']
                .map((q) => { const r = document.querySelector(q).getBoundingClientRect(); return [r.top, r.bottom, r.width]; }))()""")
            assert w[0] >= d[0] - 2 and w[1] <= d[1] + 2, ('요일이 다음 줄', width, editing, d, w)
            assert b[1] <= s[0] + 1, ('메모 이름표가 위가 아님', width, editing, b, s)
            assert s[2] >= 0.85 * p[2], ('메모 글 칸이 좁음', width, editing, s, p)


def test_daily_row_memo_enter_makes_new_line(pc, repo_url, custom_token, test_db, made, share_key, tmp_path):
    """줄마다의 메모 칸에서만 Enter = 줄바꿈(칸은 안 닫힘) — 글자 '\\n' 으로 들어가 저장 · 다시 열기 · 직원 게시판 · 사진 카드 ·
    인쇄에서 두 줄로 나온다. 다른 칸(장소) · 맨 위 전달 메모에서 Enter 는 전처럼 칸을 닫고 줄바꿈이 안 들어간다 (보완목록 7번)."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜 상차림')
    for sel in ('tr.item [data-f="place"]', '[data-k="memo"]'):     # 대조 — 전처럼 칸을 닫는다
        set_text(pc, sel, '가짜 글')
        pc.keyboard.press('Enter')
        assert pc.evaluate('document.activeElement?.matches("[data-edit]")') is False, sel
        assert pc.locator(sel).first.text_content() == '가짜 글', sel
    memo = pc.locator('tr.item [data-f="memo"]')
    memo.click()
    pc.keyboard.type('첫 줄')
    pc.keyboard.press('Enter')
    assert pc.evaluate('document.activeElement?.dataset.f') == 'memo'   # 칸이 안 닫힌다
    pc.keyboard.type('둘째 줄')
    assert memo.text_content() == '첫 줄\n둘째 줄'
    assert memo.evaluate('(e) => e.querySelectorAll("div, br").length') == 0
    pc.keyboard.press('Tab')
    pc.click('#btn-edit')
    assert memo.inner_text() == '첫 줄\n둘째 줄'                     # 화면에서 두 줄
    wait_db(test_db.collection('docs').document(doc_id), lambda s: '첫 줄\n둘째 줄' in (s.to_dict() or {}).get('html', ''))
    wait_board(test_db, share_key, lambda e: [r.get('memo') for r in e.get(doc_id, {}).get('rows', [])] == ['첫 줄\n둘째 줄'])
    open_doc(pc, repo_url, DAILY, doc_id)                          # 다시 열어도 두 줄
    memo.filter(has_text='둘째 줄').wait_for(timeout=15_000)
    assert memo.text_content() == '첫 줄\n둘째 줄' and memo.inner_text() == '첫 줄\n둘째 줄'
    pc.emulate_media(media='print')
    assert memo.inner_text() == '첫 줄\n둘째 줄'                     # 인쇄에서도 두 줄
    pc.emulate_media(media='screen')
    watch_shots(pc, "root.querySelector('article.card .txt.memo').innerText")
    save_pages(pc, tmp_path)
    assert pc.evaluate('window.__shots')[0] == '첫 줄\n둘째 줄'      # 보내는 사진 카드에서도 두 줄


def move(page, row, way):
    """편집 중 그 줄의 [위로](up) · [아래로](down) 를 누른다."""
    open_more(page)
    page.click(f'tr.item:nth-child({row}) .btn-move[data-move="{way}"]')


def works(page):
    return page.eval_on_selector_all('tr.item [data-f="work"]', 'es => es.map((e) => e.textContent)')


def move_blocked(page):
    """줄마다 [위로] · [아래로] 를 못 누르는지."""
    return page.eval_on_selector_all('tr.item', """trs => trs.map((tr) => ['up', 'down'].map((w) =>
        tr.querySelector(`.btn-move[data-move="${w}"]`).disabled))""")


def test_daily_row_moves_up_and_down(pc, repo_url, custom_token, test_db, made):
    """편집 중 줄마다 [위로] · [아래로] — 그 줄의 칸 · 연기/취소 표시 · 장례 칸 접힘이 함께 가고 번호는 다시 매긴다. 다시 열어도 그대로.
    맨 윗줄 [위로] · 맨 아랫줄 [아래로] 는 못 누른다. 보낸 적 없는 일정표는 묻지 않는다. 저장 HTML · 인쇄 · 보기 화면에는 단추가 없다 (보완목록 8번)."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    pc.click('tr.addrow button')
    pc.click('tr.addrow button')
    for n, w in enumerate(('가짜 하나', '가짜 둘', '가짜 셋'), 1):
        edit_cell(pc, f'tr.item:nth-child({n}) [data-f="work"]', w)
    edit_cell(pc, 'tr.item:nth-child(2) [data-f="hall"]', '가짜장례식장')   # 2번 줄만 장례 칸이 펼쳐짐
    mark(pc, 2, '연기')
    assert move_blocked(pc) == [[True, False], [False, False], [False, True]]
    open_more(pc)
    for h, px, _, _ in sizes_of(pc, 'tr.item .btn-move'):
        assert h >= 44 and px >= 14, (h, px)
    asked = []
    pc.on('dialog', lambda d: (asked.append(d.message), d.dismiss()))
    move(pc, 2, 'up')
    assert works(pc) == ['가짜 둘', '가짜 하나', '가짜 셋']
    assert badges(pc) == ['연기', '', '']
    assert pc.eval_on_selector_all('tr.item td.c', 'tds => tds.map((td) => td.firstChild.textContent)') == ['1', '2', '3']
    assert pc.eval_on_selector_all('tr.item td.meet', 'tds => tds.map((td) => td.classList.contains("folded"))') == [False, True, True]
    assert move_blocked(pc) == [[True, False], [False, False], [False, True]]
    move(pc, 1, 'down')
    move(pc, 2, 'down')
    assert works(pc) == ['가짜 하나', '가짜 셋', '가짜 둘'] and badges(pc) == ['', '', '연기']
    assert asked == []                                             # 보낸 적 없으면 묻지 않는다
    html = pc.evaluate('window.FoodbellDoc.serialize()')
    assert 'btn-move' not in html
    pc.emulate_media(media='print')
    assert pc.locator('tr.item .btn-move').first.is_hidden()
    pc.emulate_media(media='screen')
    pc.click('#btn-edit')
    assert pc.locator('.btn-move').count() == 0
    order = ('가짜 하나', '가짜 셋', '가짜 둘')

    def in_order(html):
        at = [html.find(w) for w in order]
        return -1 not in at and at == sorted(at)
    snap = wait_db(test_db.collection('docs').document(doc_id), lambda s: in_order((s.to_dict() or {}).get('html', '')))
    assert 'btn-move' not in snap.get('html')
    open_doc(pc, repo_url, DAILY, doc_id)                          # 다시 열어도 그대로
    pc.locator('tr.item td.c .state').first.wait_for(timeout=15_000)
    assert works(pc) == list(order) and badges(pc) == ['', '', '연기']


def test_daily_row_move_asks_once_when_already_sent(pc, repo_url, custom_token, made):
    """이미 직원에게 보낸 일정표('보냄 · N차')면 옮기기 전에 묻는다 — 취소면 그대로, 확인하면 옮기고
    이 화면을 연 동안은 다시 묻지 않는다 (보완목록 8번 — 보낸 사진 · 직원 화면의 'N번' 이 달라진다)."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    pc.click('tr.addrow button')
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="work"]', '가짜 하나')
    edit_cell(pc, 'tr.item:nth-child(2) [data-f="work"]', '가짜 둘')
    pc.evaluate("() => { document.querySelector('[data-k=\"sent\"]').textContent = '1'; }")   # 한 번 보낸 일정표처럼 (보내기는 test_daily_send_count_and_stamp)
    asked, answer = [], {'ok': False}

    def on_dialog(d):
        asked.append(d.message)
        d.accept() if answer['ok'] else d.dismiss()

    pc.on('dialog', on_dialog)
    try:
        move(pc, 2, 'up')
        assert asked == ['이미 보낸 사진과 번호가 달라집니다. 옮길까요?'] and works(pc) == ['가짜 하나', '가짜 둘']   # 취소 → 그대로
        answer['ok'] = True
        move(pc, 2, 'up')
        assert len(asked) == 2 and works(pc) == ['가짜 둘', '가짜 하나']
        move(pc, 2, 'up')                                          # 한 번 확인했으면 다시 묻지 않는다
        assert len(asked) == 2 and works(pc) == ['가짜 하나', '가짜 둘']
    finally:
        pc.remove_listener('dialog', on_dialog)


# ---------- 12-06 줄 단추 '더보기' · 보낸 뒤 고친 줄 표시 (설계 docs/superpowers/specs/2026-12-06-daily-five-fixes-design.md ① · ⑤) ----------

def row_buttons(page):
    """편집 중 줄마다 보이는 줄 단추 글자들 — '더보기' 가 닫혀 있으면 ['더보기'] 하나."""
    return page.eval_on_selector_all('tr.item', """trs => trs.map((tr) =>
        [...tr.querySelectorAll('.rowctl button')].filter((b) => b.checkVisibility()).map((b) => b.textContent))""")


def rows_open(page):
    """줄마다 줄 단추가 열려 있는지(.rowctl 의 open)."""
    return page.eval_on_selector_all('tr.item', "trs => trs.map((tr) => tr.querySelector('.rowctl').classList.contains('open'))")


def test_daily_row_buttons_behind_more(pc, repo_url, custom_token, made):
    """편집 중 줄 단추는 '더보기' 하나 뒤에 — 닫힌 동안은 더보기만 보이고, 누르면 그 줄의 단추가 다 나오며 글자가 '단추 닫기' 로 바뀐다.
    다른 줄은 닫힌 채. 줄을 옮겨도 그 줄은 열린 채, 새 줄은 닫혀 있고, '편집 완료' 뒤 다시 편집하면 전부 닫힌다. 저장 HTML 에는 없다
    (사장님 2026-12-06 그림 1-B — 휴대폰에서 일 하나가 한 화면보다 길었다). 줄 단추는 도우미(mark · move)를 쓰지 않고 바로 누른다 — 도우미는 닫힌 줄을 모두 연다."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    for _ in range(2):
        pc.click('tr.addrow button')
    for n, w in enumerate(('가짜 하나', '가짜 둘', '가짜 셋'), 1):
        edit_cell(pc, f'tr.item:nth-child({n}) [data-f="work"]', w)
    more = pc.locator('tr.item .btn-more')
    assert row_buttons(pc) == [['더보기']] * 3                       # 줄마다 더보기 하나만 보인다
    assert more.evaluate_all('bs => bs.map((b) => b.getAttribute("aria-expanded"))') == ['false'] * 3
    for h, px, _, _ in sizes_of(pc, 'tr.item .btn-more'):            # PC 폭에서도 누르는 자리 44px
        assert h >= 44 and px >= 14, (h, px)
    more.first.click()                                               # 1번 줄만 열린다
    assert row_buttons(pc) == [['단추 닫기', '위로', '아래로', '연기', '취소', '문자 붙여넣기', '줄 삭제'], ['더보기'], ['더보기']]
    assert more.first.get_attribute('aria-expanded') == 'true'
    pc.click('tr.item:nth-child(1) .btn-move[data-move="down"]')     # 줄을 옮겨도 그 줄은 열린 채 (저절로 닫지 않는다)
    assert works(pc) == ['가짜 둘', '가짜 하나', '가짜 셋'] and rows_open(pc) == [False, True, False]
    pc.click('tr.addrow button')                                     # 새 줄은 닫힌 채, 열어 둔 줄은 그대로
    assert rows_open(pc) == [False, True, False, False] and row_buttons(pc)[3] == ['더보기']
    html = pc.evaluate('window.FoodbellDoc.serialize()')
    assert 'btn-more' not in html and 'rowctl' not in html           # 단추 · 열림 표시는 저장 HTML 에 없다
    more.nth(1).click()                                              # 다시 누르면 닫힌다
    assert rows_open(pc) == [False] * 4 and more.nth(1).inner_text() == '더보기'
    assert more.nth(1).get_attribute('aria-expanded') == 'false'
    more.nth(2).click()
    assert rows_open(pc) == [False, False, True, False]
    pc.click('#btn-edit')
    pc.click('#btn-edit')                                            # 편집 완료 뒤 다시 편집 — 전부 닫혀 있다
    assert row_buttons(pc) == [['더보기']] * 4


def changed(page):
    """줄마다 번호 아래의 '바뀜' · '새 일' 표시 글자 — 표시가 없으면 ''."""
    return page.eval_on_selector_all('tr.item', "trs => trs.map((tr) => tr.querySelector('td.c .chg')?.textContent || '')")


def stamped(page):
    """줄마다 보낸 때의 지문(data-sent)이 남아 있는지."""
    return page.eval_on_selector_all('tr.item', "trs => trs.map((tr) => !!tr.dataset.sent)")


def send_photo(page, n):
    """'직원에게 보내기' 를 눌러 n 번째 공유가 끝나고 단추가 돌아올 때까지 기다린다 (stub_share 를 먼저 건다)."""
    page.click('#btn-send')
    shared(page, n)
    page.locator('#btn-send', has_text='직원에게 보내기').wait_for(timeout=10_000)


def test_daily_marks_rows_changed_since_send(phone, repo_url, custom_token, made):
    """직원에게 보낸 뒤 고친 줄은 번호 아래 '바뀜', 새로 넣은 줄은 '새 일' — 다시 보내면 지워진다. 보내기 전에는 표시가 없고,
    표시 글자는 저장 HTML 에 안 들어가며(줄의 지문 data-sent 만 남는다), 지문이 없는 옛 일정표(차수만 1 이상)에는 표시가 없다
    (사장님 2026-12-06 그림 ⑤ — 무엇을 고쳤는지 다시 보내기 전에 한눈에). 차수와 지문은 손으로 넣지 않고 실제 보내기(공유창 대역)로 만든다."""
    daily_new(phone, repo_url, custom_token(ALLOWED, allowed=True), made)
    stub_share(phone)
    phone.click('#btn-edit')
    for _ in range(2):
        phone.click('tr.addrow button')
    for n, w in enumerate(('가짜 하나', '가짜 둘', '가짜 셋'), 1):
        edit_cell(phone, f'tr.item:nth-child({n}) [data-f="work"]', w)
    assert changed(phone) == [''] * 3 and stamped(phone) == [False] * 3       # 보내기 전 — 표시도 지문도 없다
    send_photo(phone, 1)
    assert changed(phone) == [''] * 3 and stamped(phone) == [True] * 3        # 보낸 직후 — 줄마다 지문, 표시는 없다
    phone.click('#btn-edit')
    edit_cell(phone, 'tr.item:nth-child(1) [data-f="work"]', '가짜 하나 고침')
    assert changed(phone) == ['바뀜', '', '']                                  # 고친 줄에만
    phone.click('tr.addrow button')
    edit_cell(phone, 'tr.item:nth-child(4) [data-f="work"]', '가짜 넷')
    mark(phone, 3, '연기')                                                     # 연기 표시도 고친 것 — '연기' 아래에 '바뀜'
    assert changed(phone) == ['바뀜', '', '바뀜', '새 일'] and badges(phone) == ['', '', '연기', '']
    html = phone.evaluate('window.FoodbellDoc.serialize()')
    assert 'class="chg"' not in html and html.count('data-sent="') == 3       # 저장 HTML 에 표시 글자는 없고 지문만 (새 줄은 아직 지문 없음)
    phone.click('#btn-edit')
    assert changed(phone) == ['바뀜', '', '바뀜', '새 일']                     # 편집 완료(보기 화면)에서도 보인다
    send_photo(phone, 2)
    assert changed(phone) == [''] * 4 and stamped(phone) == [True] * 4        # 다시 보내면 표시가 지워지고 지문을 새로 찍는다
    phone.click('#btn-edit')
    edit_cell(phone, 'tr.item:nth-child(2) [data-f="work"]', '가짜 둘 고침')
    assert changed(phone) == ['', '바뀜', '', '']                              # 대조 — 지문이 있으니 표시가 난다
    phone.evaluate("() => document.querySelectorAll('tr.item').forEach((tr) => tr.removeAttribute('data-sent'))")   # 지문 없는 옛 일정표처럼
    edit_cell(phone, 'tr.item:nth-child(2) [data-f="work"]', '가짜 둘 또 고침')
    assert phone.evaluate("document.querySelector('[data-k=\"sent\"]').textContent") == '2'
    assert changed(phone) == [''] * 4                                          # 차수는 2 여도 지문이 하나도 없으면 표시하지 않는다


# ---------- 10-28 종합 점검 — 10-26 최종 점검에서 찾고 남겨 둔 작은 결함 4개 ----------

def pdf_words(page):
    """A4 로 인쇄(PDF)한 글자를 낱말(띄어쓰기 · 줄바꿈 단위)로. 한 낱말이 두 줄로 갈리면 두 낱말로 나온다."""
    import fitz
    page.evaluate('document.fonts.ready.then(() => 1)')        # 사람이 누르는 인쇄처럼 글꼴을 다 받은 뒤 — 대신 글꼴이면 글자 폭이 달라 줄바꿈도 다르다
    data = page.pdf(format='A4', print_background=True, prefer_css_page_size=True)
    with fitz.open(stream=data, filetype='pdf') as doc:
        return [w[4] for p in doc for w in p.get_text('words')]


def in_photo(page, fn):
    """'파일로 저장' 사진을 그리는 사본(html2canvas)에서 fn(사본 문서) 의 결과 — 사진에 찍히는 배치 그대로 잰다."""
    page.wait_for_function("typeof html2canvas === 'function'", timeout=20_000)
    page.evaluate("""(src) => { window.__probe = undefined; const fn = new Function('return ' + src)(); const o = window.html2canvas;
        window.html2canvas = (el, opt) => o(el, { ...opt, onclone: async (d, ref) => { if (opt.onclone) await opt.onclone(d, ref);
            window.__probe = fn(d); } }); }""", fn)
    page.once('dialog', lambda d: d.accept())                  # 금액이 비어 있어도 저장
    with page.expect_download(timeout=60_000):
        page.click('#btn-save-file')
    return page.evaluate('window.__probe')


def test_daily_print_keeps_each_staff_name_whole(pc, repo_url, custom_token, made):
    """인쇄에서 담당 직원 이름이 글자 중간에서 줄바꿈되지 않는다 — 노트북 인쇄에서 '가짜일 · 가짜 / 이' 처럼 갈렸다.
    인쇄 때 이 칸은 104px 쯤이라 두 명이면 PC(글꼴 폭)에 따라 경계에 걸린다 — 네 명으로 어느 PC 에서나 줄이 바뀌게 한다.
    이름 사이(' · ')에서는 줄을 바꿔도 된다."""
    names = ['가짜일', '가짜이', '가짜삼', '가짜사']
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-f="staff"]', ' · '.join(names))
    pc.click('#btn-edit')
    words = pdf_words(pc)
    assert all(n in words for n in names), ' '.join(w for w in words if w[:1] == '가' or w in ('짜', '일', '이', '삼', '사', '짜일', '짜이', '짜삼', '짜사'))


def test_event_quote_hides_lone_perhead_label(pc, repo_url, custom_token, made):
    """1인당 금액이 비면 '1인당' 글자도 안 보인다 — 사진 · 인쇄에 '1인당' 만 덩그러니 남았다.
    금액을 넣으면 그대로 보인다 (대조)."""
    open_list(pc, repo_url, 'event-quote.html', custom_token(ALLOWED, allowed=True))
    new_doc(pc, made)
    assert pc.locator('.brand-perhead').is_hidden()
    assert in_photo(pc, "(d) => d.querySelector('.brand-perhead').getClientRects().length > 0") is False
    assert '1인당' not in pdf_words(pc)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="perhead"]', '30000')
    pc.click('#btn-edit')
    assert pc.locator('.brand-perhead').is_visible()
    assert '1인당' in pdf_words(pc)


def test_sije_quote_qty_unit_written_together(pc, repo_url, custom_token, made):
    """수량 단위는 붙여 쓴다 — 한 견적서에 '1식' 과 '1 식' 이 섞여 있었다."""
    open_list(pc, repo_url, QUOTE['file'], custom_token(ALLOWED, allowed=True))
    new_doc(pc, made)
    qty = pc.eval_on_selector_all('tr.item td.n', 'es => es.map((e) => e.textContent.trim())')
    assert [q for q in qty if re.search(r'\d\s+식', q)] == [], qty
    assert qty.count('1식') == 3, qty


def test_statement_photo_keeps_address_number_with_street(pc, repo_url, custom_token, made):
    """사진(폭 800)에서 공급자 주소의 번지 '31' 이 '올림픽로34길' 과 한 줄에 — '…34길 / 31' 로 갈렸다."""
    open_list(pc, repo_url, 'statement.html', custom_token(ALLOWED, allowed=True))
    new_doc(pc, made)
    tops = in_photo(pc, """(d) => { const dd = [...d.querySelectorAll('.prow dd')].find((e) => e.textContent.includes('34길'));
        const w = d.createTreeWalker(dd, 4); const out = []; let n;
        while ((n = w.nextNode())) for (let i = 0; i < n.length; i++) { const r = d.createRange(); r.setStart(n, i); r.setEnd(n, i + 1);
            const rc = r.getClientRects()[0]; out.push([n.data[i], rc ? Math.round(rc.top) : null]); }
        return out; }""")
    text = ''.join(c for c, _ in tops)
    i = text.index('34길') + 2
    j = text.index('31', i)
    assert tops[i][1] == tops[j][1] == tops[j + 1][1], (text, [t for _, t in tops])


# ---------- 사진으로 채우기 (2026-11-03, 설계 docs/superpowers/specs/2026-11-03-daily-schedule-photo-fill-design.md 3-3) ----------
# 서버 기능 /api/read-note 는 가짜 답으로 바꾼다(page.route) — 시험 서버(http.server)에는 없어서 그냥 두면 404

NOTE_FIELDS = ['staff', 'car', 'leave', 'time', 'place', 'tel', 'work', 'people', 'price', 'lead', 'lead_tel',
               'hall', 'depart', 'cremate', 'memo']


def note_row(**kw):
    """서버가 주는 줄 하나 — 15칸 모두 글자(없으면 ''), 자신 없는 칸 이름은 unsure."""
    row = {f: '' for f in NOTE_FIELDS}
    row['unsure'] = []
    row.update(kw)
    return row


def answer_rows(rows, day='', note=''):
    return lambda route: route.fulfill(json={'day': day, 'rows': rows, 'note': note})


def fake_note_api(page, ready=True, answer=None, posts=None, hold=None):
    """page 의 /api/read-note 를 가짜로. GET → {ready}, POST → answer(route) 가 답한다(없으면 빈 결과).
    posts 에 받은 POST 의 머리(Authorization) · 몸통을 모으고, hold 가 있으면 POST 에 답하지 않고 넣어 둔다(시험이 나중에 답한다)."""
    def handle(route):
        req = route.request
        if req.method == 'GET':
            route.fulfill(json={'ready': ready})
            return
        if posts is not None:
            posts.append({'auth': req.headers.get('authorization', ''), 'body': req.post_data_json})
        if hold is not None:
            hold.append(route)
        elif answer:
            answer(route)
        else:
            route.fulfill(json={'day': '', 'rows': [], 'note': ''})
    page.route('**/api/read-note', handle)


def pick_photo(page, data=None, name='note.jpg', mime='image/jpeg'):
    """'사진으로 채우기' 의 숨은 파일 입력에 사진을 넣는다 (휴대폰에서 사진을 고른 것처럼)."""
    page.set_input_files('#photo-input', files=[{'name': name, 'mimeType': mime, 'buffer': data or fake_jpeg()}])


def photo_ready(page):
    """편집을 켜고 '사진으로 채우기' 단추가 나올 때까지."""
    page.click('#btn-edit')
    page.locator('.btn-photo').wait_for(timeout=10_000)


def wait_toast(page, part, timeout=15_000):
    """알림에 part 가 나올 때까지 — 알림 글 전체를 돌려준다."""
    page.wait_for_function('(p) => document.getElementById("toast").textContent.includes(p)', arg=part, timeout=timeout)
    return page.locator('#toast').text_content()


def reopen(page):
    """같은 서류를 다시 열고, 서버 기능 GET 의 답이 올 때까지 — 그 답의 상태 번호."""
    with page.expect_response(lambda r: '/api/read-note' in r.url and r.request.method == 'GET') as got:
        page.reload(wait_until='domcontentloaded')
    wait_view(page, 'doc')
    return got.value.status


def test_daily_photo_button_only_when_ready_and_editing(pc, repo_url, custom_token, test_db, made):
    """'사진으로 채우기' 단추 — 서버 기능이 열쇠를 받았다(GET ready:true)고 할 때만, 편집 중에만, 줄 추가 행 안에. 누르는 자리 44px.
    서버 기능이 없는 곳(404 — 이 시험 서버, 다른 시험은 모두 이 상태)과 열쇠를 넣기 전(ready:false)에는 편집 중에도 없다.
    GET 답이 편집을 켠 뒤에 와도 그때 넣는다(한 번만)."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')                                           # 안 고친 새 서류는 새로 고치면 지워진다(10-26) — 한 칸 적어 남긴다
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜 일')
    pc.click('#btn-edit')
    wait_db(test_db.collection('docs').document(doc_id), lambda s: '가짜 일' in (s.to_dict() or {}).get('html', ''))
    btn = pc.locator('.btn-photo')
    assert reopen(pc) == 404
    pc.click('#btn-edit')
    pc.locator('tr.addrow').wait_for()
    pc.wait_for_timeout(500)
    assert btn.count() == 0
    fake_note_api(pc, ready=False)
    assert reopen(pc) == 200
    pc.click('#btn-edit')
    pc.locator('tr.addrow').wait_for()
    pc.wait_for_timeout(500)
    assert btn.count() == 0
    pc.unroute('**/api/read-note')
    fake_note_api(pc, ready=True)
    reopen(pc)
    pc.wait_for_timeout(500)
    assert btn.count() == 0                                         # 편집 전에는 없다
    pc.click('#btn-edit')
    btn.wait_for(timeout=10_000)
    assert btn.count() == 1 and btn.inner_text().strip() == '사진으로 채우기'
    assert btn.evaluate("(b) => !!b.closest('tr.addrow')")
    assert btn.bounding_box()['height'] >= 44
    pc.click('#btn-edit')
    pc.click('#btn-edit')                                           # 편집을 껐다 켜도 하나
    btn.wait_for(timeout=10_000)
    assert btn.count() == 1
    # GET 답이 편집을 켠 뒤에 온다
    pc.unroute('**/api/read-note')
    held = []
    pc.route('**/api/read-note', lambda route: held.append(route))
    pc.reload(wait_until='domcontentloaded')
    wait_view(pc, 'doc')
    pc.click('#btn-edit')
    pc.locator('tr.addrow').wait_for()
    deadline = time.time() + 10
    while not held and time.time() < deadline:
        pc.wait_for_timeout(100)
    assert len(held) == 1 and btn.count() == 0
    held[0].fulfill(json={'ready': True})
    btn.wait_for(timeout=10_000)
    pc.wait_for_timeout(300)
    assert btn.count() == 1


def test_daily_photo_fills_empty_rows_then_adds(pc, repo_url, custom_token, made):
    """받은 줄은 빈 줄(글자도 연기 · 취소 표시도 없는 줄)부터 위에서 차례로, 모자라면 '줄 추가'와 같은 방법으로 맨 끝에.
    글자 있는 줄 · 연기 표시만 있는 줄은 그대로. 연락처는 작대기, 단가는 숫자로 읽히면 'N원' 아니면 글자 그대로('협의'),
    단위 없는 숫자('250')도 글자 그대로 — 손으로 칠 때처럼 '단위를 적어 주세요'(10-21 사장님 결정). 장례 칸에 글자가 들어가면 펼친다."""
    fake_note_api(pc, answer=answer_rows([
        note_row(work='가짜 첫째', tel='01000001234', price='35만', cremate='08:00'),
        note_row(work='가짜 둘째', price='협의'),
        note_row(work='가짜 셋째', price='250'),
    ]))
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    photo_ready(pc)
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜 먼저')
    pc.click('tr.addrow button:not(.btn-photo)')                    # 2번 줄 — 비워 둔다
    pc.click('tr.addrow button:not(.btn-photo)')                    # 3번 줄 — 연기 표시만
    open_more(pc)
    pc.click('tr.item:nth-child(3) .btn-state[data-set="연기"]')
    pick_photo(pc)
    wait_toast(pc, '3줄을 채웠습니다 — 노란 칸을 확인해 주세요')
    assert pc.locator('tr.item').count() == 5

    def cell(n, f):
        return text_of(pc, f'tr.item:nth-child({n}) [data-f="{f}"]')
    assert cell(1, 'work') == '가짜 먼저' and cell(1, 'tel') == ''
    assert (cell(2, 'work'), cell(2, 'tel'), cell(2, 'price'), cell(2, 'cremate')) == ('가짜 첫째', '010-0000-1234', '350,000원', '08:00')
    assert pc.locator('tr.item:nth-child(2) td.meet').evaluate("(td) => !td.classList.contains('folded')")
    assert pc.locator('tr.item:nth-child(2) [data-f="cremate"]').is_visible()
    assert pc.get_attribute('tr.item:nth-child(3)', 'data-state') == '연기'
    assert pc.locator('tr.item:nth-child(3)').evaluate("(tr) => [...tr.querySelectorAll('[data-f]')].every((e) => !e.textContent.trim())")
    assert (cell(4, 'work'), cell(4, 'price')) == ('가짜 둘째', '협의')
    assert (cell(5, 'work'), cell(5, 'price')) == ('가짜 셋째', '250')
    assert text_of(pc, 'tr.item:nth-child(5) [data-k="amt"]') == '단위를 적어 주세요(예: 25만)'


def test_daily_photo_marks_unsure_until_edited(pc, repo_url, custom_token, made):
    """자신 없는 칸(unsure — 팀장 전화는 lead_tel)은 노란 바탕(ai-unsure). 그 칸을 고치면 그 칸만 사라진다.
    저장 HTML · 인쇄에는 나오지 않는다 (설계 3-3)."""
    fake_note_api(pc, answer=answer_rows([note_row(work='가짜 일', tel='010-0000-1111', place='가짜장소', lead='가짜팀장',
                                                   lead_tel='010-0000-2222', unsure=['tel', 'place', 'lead_tel'])]))
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    photo_ready(pc)
    pick_photo(pc)
    wait_toast(pc, '1줄을 채웠습니다')

    def marked():
        return sorted(pc.eval_on_selector_all('.ai-unsure', 'es => es.map((e) => e.dataset.f)'))
    assert marked() == ['lead-tel', 'place', 'tel']
    assert _bg(pc, 'tr.item [data-f="place"]') == 'rgba(176, 141, 87, 0.35)'
    edit_cell(pc, 'tr.item [data-f="tel"]', '010-0000-3333')
    assert marked() == ['lead-tel', 'place']
    assert 'ai-unsure' not in pc.evaluate('window.FoodbellDoc.serialize()')
    pc.emulate_media(media='print')
    assert _bg(pc, 'tr.item [data-f="place"]') == 'rgba(0, 0, 0, 0)'
    pc.emulate_media(media='screen')


def test_daily_photo_always_marks_phone_numbers(pc, repo_url, custom_token, made):
    """사진으로 읽은 전화번호(연락처 · 팀장 전화)는 AI 가 자신 있다고 해도 노란 바탕 — 11-10 실제 시험에서 팀장 전화 두 개가
    한 자리씩 틀렸는데(7↔9 · 6↔8) 자릿수가 맞아 표시가 없었다. 빈 전화 칸 · 다른 칸은 표시하지 않는다 (2026-11-24 카운슬 2번)."""
    fake_note_api(pc, answer=answer_rows([note_row(work='가짜 일', tel='010-0000-1111', place='가짜장소', lead='가짜팀장',
                                                   lead_tel='010-0000-2222'),
                                          note_row(work='가짜 둘째', place='가짜장소 둘')]))
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    photo_ready(pc)
    pick_photo(pc)
    wait_toast(pc, '2줄을 채웠습니다')
    got = pc.eval_on_selector_all('.ai-unsure', """es => es.map((e) => [[...document.querySelectorAll('tr.item')].indexOf(e.closest('tr')), e.dataset.f])""")
    assert sorted(got) == [[0, 'lead-tel'], [0, 'tel']], got


def test_daily_photo_request_carries_token_hints_and_resized_jpeg(pc, repo_url, custom_token, test_db, made):
    """보내는 것 — 머리에 로그인 표, 몸통에 긴 변 2000 으로 줄인 JPEG · 이름 목록(최근 일정표의 담당 · 장소, 번호가 든 글자는 뺌) ·
    일정표 날짜(YYYY-MM-DD)."""
    token = custom_token(ALLOWED, allowed=True)
    first = daily_new(pc, repo_url, token, made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="staff"]', '가짜담당1')
    edit_cell(pc, 'tr.item [data-f="place"]', '가짜공원')
    pc.click('tr.addrow button')
    edit_cell(pc, 'tr.item:nth-child(2) [data-f="place"]', '가짜장소 010-0000-1111')   # 번호가 든 글자는 보내지 않는다
    edit_cell(pc, 'tr.item:nth-child(2) [data-f="tel"]', '010-0000-2222')
    pc.click('#btn-edit')
    wait_db(test_db.collection('docs').document(first), lambda s: '010-0000-1111' in (s.to_dict() or {}).get('html', ''))
    posts = []
    fake_note_api(pc, posts=posts)
    daily_new(pc, repo_url, token, made)
    photo_ready(pc)
    edit_cell(pc, '[data-k="date"]', '2026년 11월 5일')
    pick_photo(pc, fake_jpeg(3000, 2250))
    wait_toast(pc, '읽을 줄을 찾지 못했습니다')
    assert len(posts) == 1
    auth, body = posts[0]['auth'], posts[0]['body']
    assert auth.startswith('Bearer ') and len(auth) > len('Bearer ') + 20
    from PIL import Image
    img = Image.open(io.BytesIO(base64.b64decode(body['image'])))
    assert img.format == 'JPEG' and max(img.size) <= 2000 and img.size == (2000, 1500), (img.format, img.size)
    assert '가짜담당1' in body['hints']['staff'] and '가짜공원' in body['hints']['places'], body['hints']
    assert '010-' not in json.dumps(body['hints'], ensure_ascii=False), body['hints']
    assert body['day'] == '2026-11-05'


PHOTO_ERRORS = [
    (401, '로그인이 풀렸습니다 — 다시 로그인해 주세요'),
    (403, '이 계정은 쓸 수 없습니다'),
    (413, '사진이 너무 큽니다'),
    (402, '이번 달 사용 한도에 닿았습니다(앤트로픽 설정 확인)'),
    (504, '시간이 너무 걸렸습니다 — 다시 눌러 주세요'),
    (500, '사진을 읽지 못했습니다 (500)'),
    ('abort', '사진을 읽지 못했습니다 (연결)'),
    ('html', '사진을 읽지 못했습니다 (응답)'),
]


def test_daily_photo_errors_show_reason(pc, repo_url, custom_token, made):
    """실패하면 까닭 한 줄 알림 — 일정표는 그대로 (설계 3-3). 연결 끊김 · JSON 아닌 답도."""
    how = {'now': None}

    def answer(route):
        if how['now'] == 'abort':
            route.abort()
        elif how['now'] == 'html':
            route.fulfill(status=200, content_type='text/html', body='<html>가짜</html>')
        else:
            route.fulfill(status=how['now'], json={'error': 'x'})
    fake_note_api(pc, answer=answer)
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    photo_ready(pc)
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜 일')
    before = pc.evaluate('window.FoodbellDoc.serialize()')
    for now, msg in PHOTO_ERRORS:
        how['now'] = now
        pick_photo(pc)
        pc.wait_for_function('(m) => document.getElementById("toast").textContent === m', arg=msg, timeout=15_000)
        pc.wait_for_function("() => { const b = document.querySelector('.btn-photo'); return b && !b.disabled; }")
        assert pc.evaluate('window.FoodbellDoc.serialize()') == before, now


def test_daily_photo_day_mismatch_and_note(pc, repo_url, custom_token, made):
    """노트 날짜가 일정표 날짜와 다르면 알림에 한 줄(일정표 날짜는 그대로), note 는 칸에 넣지 않고 알림으로. 날짜가 같으면 그 줄이 없다(대조)."""
    ans = {'day': '2026-11-04'}
    fake_note_api(pc, answer=lambda route: route.fulfill(json={'day': ans['day'], 'rows': [note_row(work='가짜 일')], 'note': '가짜 메모'}))
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    photo_ready(pc)
    edit_cell(pc, '[data-k="date"]', '2026년 11월 5일')
    pick_photo(pc)
    msg = wait_toast(pc, '노트 날짜 11/4 · 일정표 날짜 11/5 — 확인하세요')
    assert '1줄을 채웠습니다' in msg and '가짜 메모' in msg, msg
    assert text_of(pc, '[data-k="date"]') == '2026년 11월 5일'
    assert text_of(pc, 'tr.item [data-f="memo"]') == ''
    ans['day'] = '2026-11-05'
    pc.wait_for_function("() => { const b = document.querySelector('.btn-photo'); return b && !b.disabled; }")
    pc.evaluate('document.getElementById("toast").textContent = ""')
    pick_photo(pc)
    msg = wait_toast(pc, '가짜 메모')
    assert '노트 날짜' not in msg, msg


def test_daily_photo_single_request_while_reading(pc, repo_url, custom_token, made):
    """읽는 동안(답이 늦음) 단추는 막히고 '읽는 중…' — 또 눌러도 · 사진을 또 골라도 요청은 한 번."""
    posts, held = [], []
    fake_note_api(pc, posts=posts, hold=held)
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    photo_ready(pc)
    btn = pc.locator('.btn-photo')
    pick_photo(pc)
    pc.wait_for_function("() => document.querySelector('.btn-photo').disabled")
    assert '읽는 중…' in btn.inner_text()
    btn.click(force=True)                                           # 읽는 동안 또 누름
    pick_photo(pc)                                                  # 사진을 또 고름
    pc.wait_for_timeout(3000)                                       # 답이 3초 늦게 온다
    assert len(posts) == 1 and len(held) == 1
    held[0].fulfill(json={'day': '', 'rows': [note_row(work='가짜 일')], 'note': ''})
    wait_toast(pc, '1줄을 채웠습니다')
    assert btn.is_enabled() and btn.inner_text().strip() == '사진으로 채우기'
    pc.wait_for_timeout(500)
    assert len(posts) == 1 and pc.locator('tr.item').count() == 1


def test_daily_photo_bad_file_not_sent(pc, repo_url, custom_token, made):
    """사진이 아닌 파일 · 열 수 없는 사진은 서버로 보내지 않고 '사진을 열지 못했습니다'."""
    posts = []
    fake_note_api(pc, posts=posts)
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    photo_ready(pc)
    pick_photo(pc, '가짜 글자 파일'.encode(), name='note.txt', mime='text/plain')
    wait_toast(pc, '사진을 열지 못했습니다')
    pc.wait_for_timeout(500)
    assert posts == []
    assert pc.locator('.btn-photo').is_enabled()


# ---------- 확정 행사 불러오기 (2026-11-18 보완 11번) ----------
# 시험 프로젝트 events 에 가짜 행사(conftest.fake_event 모양, 이름 · 번호 모두 가짜)를 넣고, 끝나면 이 시험이 넣은 것만 지운다.
# 날짜는 시험 날 기준 먼 앞날 — 다른 시험이 넣는 행사(목록 시험은 오늘 ~ 19일 뒤)와 겹치지 않게.

EVENTS_BTN = '.btn-events'


@pytest.fixture
def put_events(test_db):
    """put_events(**칸) → 가짜 행사 한 건을 넣고 그 id. 끝나면 넣은 것만 지운다."""
    from conftest import fake_event
    ids = []

    def put(**over):
        doc_id = f'daily-ev-{uuid.uuid4().hex[:12]}'
        test_db.collection('events').document(doc_id).set(fake_event(**over))
        ids.append(doc_id)
        return doc_id
    yield put
    for i in ids:
        test_db.collection('events').document(i).delete()


def ev_day(offset):
    return datetime.date.today() + datetime.timedelta(days=offset)


def test_daily_events_button_owner_editing_only(pc, repo_url, custom_token, made):
    """'확정 행사 불러오기' 단추 — 편집 중 · 주인만, 줄 추가 행 안('줄 추가' 바로 아래). 44px · 14px 이상, 줄을 더해도 하나.
    저장 HTML(serialize) · 인쇄에는 없다. 주인이 아니면 넣지 않는다 — 자리 표시를 viewer 로 바꾸고 편집을 켜면 없고,
    owner 로 되돌리면 있다(대조). 실제 보기 명단은 편집을 못 켠다(test_daily_viewer_sees_list_and_doc_without_edit)."""
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    btn = pc.locator(EVENTS_BTN)
    assert btn.count() == 0                                         # 편집 전에는 없다
    # viewer 표시면 편집 단추가 숨는다(docs.css) — 단추를 글로 누른다(공통 부품의 속 자리는 owner 라 막지 않는다)
    pc.evaluate("document.body.dataset.role = 'viewer'; document.getElementById('btn-edit').click()")
    pc.locator('tr.addrow').wait_for()
    pc.wait_for_timeout(300)
    assert btn.count() == 0
    pc.evaluate("document.getElementById('btn-edit').click(); document.body.dataset.role = 'owner'")
    pc.click('#btn-edit')
    btn.wait_for(timeout=10_000)
    assert btn.count() == 1 and btn.inner_text().strip() == '확정 행사 불러오기'
    assert btn.evaluate("(b) => !!b.closest('tr.addrow') && b.previousElementSibling?.textContent === '줄 추가 (일 하나)'")
    (h, px, _, _), = sizes_of(pc, EVENTS_BTN)
    assert h >= 44 and px >= 14, (h, px)
    pc.click('tr.addrow button')                                    # 줄을 더해도 하나 · '줄 추가' 는 여전히 첫 단추
    assert pc.locator('tr.item').count() == 2 and btn.count() == 1
    saved = pc.evaluate('window.FoodbellDoc.serialize()')
    assert 'btn-events' not in saved and '확정 행사' not in saved
    pc.emulate_media(media='print')
    assert btn.is_hidden()
    pc.emulate_media(media='screen')


def test_daily_events_fill_confirmed_new_only(pc, repo_url, custom_token, test_db, made, put_events):
    """일정표 날짜와 같은 날의 행사 중 상태 '확정' 이고 이 일정표에 아직 없는 것만 빈 줄부터 — 미확정 · 다른 날은 안 온다.
    이미 있음 = 지금 있는 줄과 장소가 같거나 한쪽에 들어 있거나(빈칸 무시 — 덧붙인 글은 아래 _place_with_extra_words_ 시험)
    연락처 번호가 같다(숫자만 맞댐). 칸 맞추기: 담당·차량 → 담당 · 차량('1호차' 꼴만 차량),
    출발 시간 → 출발, 시간 → 시간, 주소(없으면 장소) → 장소, 고객 + 연락처 → 연락처, 상차림 + 산신제 → 행사 내용, 금액 → 단가,
    식사 · 도착 시간 · 꼭 지킬 것 · 메모 → 메모 줄마다. 채우면 저장된다. 다시 누르면 '불러올 확정 행사가 없습니다'(대조).
    손님 이름 · 번호는 콘솔 · 주소에 안 찍는다."""
    day = ev_day(321)
    iso = day.isoformat()
    put_events(date=iso, time='10시', titlePlace='가짜동 7-1', place='가짜동 7-1 뒷산', customer='가짜 문중 하나',
               contacts=['010-0000-0071', '010-0000-0072'], staffCar='가짜담당 · 1호차', setting='7치 1상', sansinje='있음',
               amount='360만 VAT별도', meal='20인분', departTime='07시', arriveTime='09시 30분',
               mustDo='가짜 지킬 것 하나\n가짜 지킬 것 둘', memo='가짜 메모')
    put_events(date=iso, time='11시', titlePlace='가짜동 7-2', contacts=['010-0000-0073'])      # 장소가 이미 있음
    put_events(date=iso, time='12시', titlePlace='가짜동 7-5', contacts=['010-0000-0075'])      # 연락처가 이미 있음
    put_events(date=iso, time='13시', titlePlace='가짜동 7-3', status='미확정')                  # 미확정
    put_events(date=ev_day(322).isoformat(), titlePlace='가짜동 7-4')                           # 다른 날
    logs = []
    pc.on('console', lambda m: logs.append(m.text))
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="date"]', kr_date(day))
    edit_cell(pc, 'tr.item [data-f="place"]', '가짜동7-2')                                      # 빈칸만 다르다
    pc.click('tr.addrow button')
    edit_cell(pc, 'tr.item:nth-child(2) [data-f="tel"]', '상주 010 0000 0075')                  # 작대기 없이 빈칸으로
    pc.click('tr.addrow button')                                                                # 3번 줄 — 비워 둔다
    pc.click(EVENTS_BTN)
    wait_toast(pc, '1줄 불러왔습니다')
    assert pc.locator('tr.item').count() == 3

    def cell(f):
        return pc.locator(f'tr.item:nth-child(3) [data-f="{f}"]').evaluate('e => e.textContent')
    got = {f: cell(f) for f in ['staff', 'car', 'leave', 'time', 'place', 'tel', 'work', 'people', 'price', 'memo']}
    assert got == {'staff': '가짜담당', 'car': '1호차', 'leave': '07시', 'time': '10시', 'place': '가짜동 7-1',
                   'tel': '가짜 문중 하나 010-0000-0071 / 010-0000-0072', 'work': '7치 1상 · 산신제 있음', 'people': '',
                   'price': '3,600,000원', 'memo': '식사 20인분\n도착 09시 30분\n가짜 지킬 것 하나\n가짜 지킬 것 둘\n가짜 메모'}, got
    assert text_of(pc, 'tr.item:nth-child(3) [data-k="amt"]') == '3,600,000원'
    assert (text_of(pc, 'tr.item:nth-child(1) [data-f="place"]'), text_of(pc, 'tr.item:nth-child(2) [data-f="place"]')) == ('가짜동7-2', '')
    wait_db(test_db.collection('docs').document(doc_id), lambda s: '가짜동 7-1' in (s.to_dict() or {}).get('html', ''))
    pc.click(EVENTS_BTN)                                                                        # 다시 — 이제 다 있다
    wait_toast(pc, '불러올 확정 행사가 없습니다')
    assert pc.locator('tr.item').count() == 3
    seen = '\n'.join(logs) + pc.url
    assert '010-0000-0071' not in seen and '가짜 문중 하나' not in seen, seen


# 내역서 금액 칸에 실제로 있는 꼴(js/docs/handoff.js parseAmount 주석 · 스킬의 '실제 값' 절) → (단가 칸, 금액 칸).
# 다른 서류 잇기와 같은 내역서 규칙(parseAmount): 단위 없는 '170' 은 170만(사장님 11-18), 점 자리 나눔 · 뒤의 (메모) 도 읽는다.
# 못 읽는 글('협의')은 적힌 그대로. 일정표에 손으로 친 · 사진으로 읽은 '250' 은 여전히 '단위를 적어 주세요'
# (test_daily_bare_number_price_asks_for_unit · 10-21 결정).
EV_AMOUNTS = [
    ('360만 VAT별도', '3,600,000원', '3,600,000원'),
    ('132만원(입금가)', '1,320,000원', '1,320,000원'),
    ('1,200,000원 (1자상)', '1,200,000원', '1,200,000원'),
    ('2.145.000', '2,145,000원', '2,145,000원'),
    ('170', '1,700,000원', '1,700,000원'),
    ('600,000원', '600,000원', '600,000원'),
    ('협의', '협의', ''),
]


def test_daily_events_amount_shapes(pc, repo_url, custom_token, made, put_events):
    """금액 꼴마다 단가 칸 · 금액 칸에 무엇이 들어가는지. 줄은 시간 순(1시 → 6시), 빈 줄이 모자라면 더한다."""
    day = ev_day(323)
    for i, (amount, _, _) in enumerate(EV_AMOUNTS, 1):
        put_events(date=day.isoformat(), time=f'{i}시', titlePlace=f'가짜금액 {i}', contacts=[f'010-0000-01{i:02d}'],
                   amount=amount)
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="date"]', kr_date(day))
    pc.click(EVENTS_BTN)
    wait_toast(pc, f'{len(EV_AMOUNTS)}줄 불러왔습니다')
    got = [(text_of(pc, f'tr.item:nth-child({n}) [data-f="place"]'), text_of(pc, f'tr.item:nth-child({n}) [data-f="price"]'),
            text_of(pc, f'tr.item:nth-child({n}) [data-k="amt"]')) for n in range(1, len(EV_AMOUNTS) + 1)]
    print('\n금액 꼴 → 단가 칸 | 금액 칸')
    for (amount, _, _), (_, price, amt) in zip(EV_AMOUNTS, got):
        print(f'  {amount!r} → {price!r} | {amt!r}')
    assert got == [(f'가짜금액 {i}', price, amt) for i, (_, price, amt) in enumerate(EV_AMOUNTS, 1)], got


def test_daily_events_place_with_extra_words_is_same(pc, repo_url, custom_token, made, put_events):
    """장소에 글자를 덧붙여 적어도 같은 행사 — 줄 장소가 행사 장소 안에 있거나 그 반대면 안 불러온다(빈칸 무시, 사장님 11-18).
    숫자 중간에서 끊기면 다른 곳이다 — '가짜동 8-1' 줄이 있어도 '가짜동 8-10' 행사는 온다(대조)."""
    day = ev_day(325)
    iso = day.isoformat()
    put_events(date=iso, time='10시', titlePlace='가짜동 8-1 뒷산', place='', contacts=['010-0000-0081'])   # 줄 장소 + 덧붙임
    put_events(date=iso, time='11시', titlePlace='가짜동 8-2', place='', contacts=['010-0000-0082'])        # 줄 장소 안에 듦
    put_events(date=iso, time='12시', titlePlace='가짜동 8-10', place='', contacts=['010-0000-0083'])       # 숫자가 이어짐 → 온다
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="date"]', kr_date(day))
    edit_cell(pc, 'tr.item [data-f="place"]', '가짜동 8-1')
    pc.click('tr.addrow button')
    edit_cell(pc, 'tr.item:nth-child(2) [data-f="place"]', '가짜동 8-2 뒷산 묘역')
    pc.click(EVENTS_BTN)
    wait_toast(pc, '1줄 불러왔습니다')
    assert pc.locator('tr.item').count() == 3
    assert text_of(pc, 'tr.item:nth-child(3) [data-f="place"]') == '가짜동 8-10'


def test_daily_events_unreadable_date_and_read_error(pc, repo_url, custom_token, made):
    """날짜를 못 읽으면 읽지 않고 '날짜를 못 읽어 불러오지 못했습니다'. 읽으면 일정표 날짜를 YYYY-MM-DD 로 한 번 묻는다(그날 행사 없음 →
    '불러올 확정 행사가 없습니다'). 읽기가 실패하면 '확정 행사를 읽지 못했습니다 (오류 이름)' — 일정표는 그대로.
    실패는 화면에 넘긴 eventsOn 을 가짜로 바꿔 일으킨다(시험 프로젝트 규칙으로는 주인의 events 읽기 거부를 못 만든다)."""
    day = ev_day(324)
    daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    pc.click('#btn-edit')
    edit_cell(pc, 'tr.item [data-f="work"]', '가짜 일')
    pc.evaluate("""() => { const D = window.FoodbellDoc, real = D.eventsOn; window.__evCalls = [];
        D.eventsOn = (d) => { window.__evCalls.push(d); return real(d); }; }""")
    edit_cell(pc, '[data-k="date"]', '날짜 미정')
    pc.click(EVENTS_BTN)
    wait_toast(pc, '날짜를 못 읽어 불러오지 못했습니다')
    pc.wait_for_timeout(500)
    assert pc.evaluate('window.__evCalls') == []
    edit_cell(pc, '[data-k="date"]', kr_date(day))
    pc.click(EVENTS_BTN)
    wait_toast(pc, '불러올 확정 행사가 없습니다')
    assert pc.evaluate('window.__evCalls') == [day.isoformat()]
    before = pc.evaluate('window.FoodbellDoc.serialize()')
    pc.evaluate("""() => { window.FoodbellDoc.eventsOn = () => Promise.reject(Object.assign(new Error('가짜'), { code: 'unavailable' })); }""")
    pc.click(EVENTS_BTN)
    wait_toast(pc, '확정 행사를 읽지 못했습니다 (unavailable)')
    assert pc.evaluate('window.FoodbellDoc.serialize()') == before


# ---------- 새 일정표를 만들 때 그날(내일) 확정 행사를 불러올지 묻기 (2026-11-28) ----------
# 설계 docs/superpowers/specs/2026-11-28-daily-new-offer-events-design.md. 위 단추가 편집 → 줄 맨 아래라 사장님이 있는 줄 몰랐다.
# 이 시험들은 2026-11-28 집 PC(시험 열쇠 없음)에서 써 두기만 했다 — 그날은 저장소 부품을 가짜로 바꿔 끼운 임시 시험으로만 확인.
# 묻는 창은 일정표가 열리고 행사를 읽은 뒤에 뜬다 — new_doc 의 '무조건 확인' 이 떼어진 뒤일 수도 앞일 수도 있어서, 여기서는
# 처음부터 끝까지 한 처리기가 답한다('같은 날짜 일정표가 있습니다' 는 늘 확인, '확정 행사 …' 는 accept 대로).

OFFER = '확정 행사'


def daily_new_answering(page, repo_url, token, made, accept):
    """목록에서 '새 일정표' → (열린 일정표 id, 뜬 확인창 글 목록 — 뒤에 뜨는 것도 이 목록에 쌓인다)."""
    asked = []

    def on_dialog(d):
        asked.append(d.message)
        if OFFER in d.message and not accept:
            d.dismiss()
        else:
            d.accept()
    page.on('dialog', on_dialog)
    open_list(page, repo_url, DAILY, token)
    page.click('#doc-new')
    page.wait_for_url('**?id=*', timeout=20_000)
    wait_view(page, 'doc')
    doc_id = page.evaluate("new URLSearchParams(location.search).get('id')")
    made.append(doc_id)
    return doc_id, asked


def offers(page, asked, wait=8_000):
    """'확정 행사 …' 물음이 하나 뜰 때까지(아니면 wait ms) — 행사를 읽고 묻는 것이라 일정표가 열린 뒤 조금 늦다."""
    for _ in range(wait // 250):
        if any(OFFER in m for m in asked):
            break
        page.wait_for_timeout(250)
    return [m for m in asked if OFFER in m]


def confirmed_on(test_db, day):
    """시험 프로젝트에 그 날짜로 들어 있는 확정 행사 수 — 다른 실행이 남긴 것이 있어도 건수를 맞게 견주려고 센다."""
    return sum(1 for s in test_db.collection('events').where('date', '==', day.isoformat()).stream()
               if (s.to_dict() or {}).get('status') == '확정')


def places_of(page):
    return page.evaluate("""() => [...document.querySelectorAll('tr.item [data-f="place"]')].map((e) => e.textContent.trim())""")


def test_daily_new_offers_tomorrows_confirmed_events(pc, repo_url, custom_token, test_db, made, put_events):
    """'새 일정표'(내일 날짜)를 만들면 내일 확정 행사 건수를 알리고 묻는다. 확인 → 편집이 켜지고 확정만 시간 순으로 채워지고 저장된다.
    미확정 · 다른 날은 안 온다. 물음은 한 번."""
    day = ev_day(1)
    put_events(date=day.isoformat(), time='11시', titlePlace='가짜동 9-2', contacts=['010-0000-0092'])
    put_events(date=day.isoformat(), time='9시', titlePlace='가짜동 9-1', contacts=['010-0000-0091'])
    put_events(date=day.isoformat(), time='10시', titlePlace='가짜동 9-3', contacts=['010-0000-0093'], status='미확정')
    put_events(date=ev_day(2).isoformat(), time='8시', titlePlace='가짜동 9-4', contacts=['010-0000-0094'])
    n = confirmed_on(test_db, day)
    assert n >= 2
    doc_id, asked = daily_new_answering(pc, repo_url, custom_token(ALLOWED, allowed=True), made, accept=True)
    wait_toast(pc, f'{n}줄 불러왔습니다')
    got = offers(pc, asked)
    assert got == [f'{day_label(day)} 확정 행사 {n}건이 있습니다.\n\n[확인] 일정표에 불러오기\n[취소] 빈 일정표로 두기'], got
    places = places_of(pc)
    assert '가짜동 9-1' in places and '가짜동 9-2' in places, places
    assert places.index('가짜동 9-1') < places.index('가짜동 9-2'), places                      # 9시 → 11시
    assert '가짜동 9-3' not in places and '가짜동 9-4' not in places, places
    assert pc.evaluate("document.body.classList.contains('editing')")
    wait_db(test_db.collection('docs').document(doc_id), lambda s: '가짜동 9-1' in (s.to_dict() or {}).get('html', ''))
    pc.wait_for_timeout(1_500)
    assert len(offers(pc, asked, wait=250)) == 1                                              # 채운 뒤 다시 묻지 않는다


def test_daily_new_offer_cancel_leaves_blank(pc, repo_url, custom_token, test_db, made, put_events):
    """취소 → 빈 일정표 그대로(줄 · 편집 · 저장된 글자 모두). 줄 추가 아래 '확정 행사 불러오기' 단추는 전처럼 된다(대조)."""
    day = ev_day(1)
    put_events(date=day.isoformat(), time='9시', titlePlace='가짜동 9-5', contacts=['010-0000-0095'])
    n = confirmed_on(test_db, day)
    doc_id, asked = daily_new_answering(pc, repo_url, custom_token(ALLOWED, allowed=True), made, accept=False)
    assert len(offers(pc, asked)) == 1
    pc.wait_for_timeout(500)
    assert [p for p in places_of(pc) if p] == []
    assert not pc.evaluate("document.body.classList.contains('editing')")
    assert '가짜동 9-5' not in (test_db.collection('docs').document(doc_id).get().to_dict() or {}).get('html', '')
    pc.click('#btn-edit')
    pc.click(EVENTS_BTN)
    wait_toast(pc, f'{n}줄 불러왔습니다')
    assert '가짜동 9-5' in places_of(pc)
    assert len(offers(pc, asked, wait=250)) == 1


def test_daily_new_no_offer_without_confirmed_events(pc, repo_url, custom_token, test_db, made, put_events):
    """내일 확정 행사가 없으면(미확정 · 다른 날만) 묻지 않는다 — 알림도 없다. 묻는 쪽은 위 두 시험이 대조."""
    day = ev_day(1)
    if confirmed_on(test_db, day):
        pytest.skip('시험 프로젝트에 내일 날짜 확정 행사가 남아 있다 — 지우고 다시 돌린다')
    put_events(date=day.isoformat(), time='10시', titlePlace='가짜동 9-6', contacts=['010-0000-0096'], status='미확정')
    put_events(date=ev_day(2).isoformat(), time='8시', titlePlace='가짜동 9-7', contacts=['010-0000-0097'])
    _, asked = daily_new_answering(pc, repo_url, custom_token(ALLOWED, allowed=True), made, accept=False)
    assert offers(pc, asked, wait=3_000) == []
    assert pc.locator('#toast').is_hidden()
    assert [p for p in places_of(pc) if p] == []


# ---------- 일정표 담당 → 내역서 (2026-12-02) ----------
# 설계 docs/superpowers/specs/2026-12-01-daily-staff-to-sheet-design.md 3 · 4절, 계획 docs/superpowers/plans/2026-12-02-daily-staff-to-sheet.md Task 3.
# '확정 행사 불러오기' 로 채운 줄의 담당 · 차량이 바뀌면, 일정표가 저장될 때(2초 모아서 — 치는 중인 담당 · 차량 칸은 건너뜀) 그 행사 내역서 staffCar 에 적는다.
# '안 적힘' 시험은 같은 일정표에 적혀야 하는 대조 줄을 보호할 줄보다 아래에 두고(위에서부터 차례로 적는다) 대조가 적힌 것을 기다린 뒤
# 보호할 행사의 staffCar · updatedAt 이 그대로인지 본다 — 기능이 없어도 '안 적힘' 은 맞으니 대조가 있어야 뜻이 있다(기록장 #169).
# 최근 일정표(날짜 물음 · 이름 단추가 읽는 것)는 가짜로(fake_recent) — 시험 저장소 읽기를 아낀다. 날짜는 ev_day(330 ~ 343), 시험마다 하루.

T0 = datetime.datetime(2026, 11, 20, 9, 0, 0, 123456, tzinfo=datetime.timezone.utc)   # 행사 문서에 넣는 시각(인쇄 · 고친 시각)
OUTSIDE = 'thead th'                                                                    # '칸 밖' — 표 머리(글 칸 아님)


def ev_doc(test_db, ev_id):
    return test_db.collection('events').document(ev_id).get().to_dict() or {}


def staff_written(test_db, ev_id, text):
    """그 행사 staffCar 가 text 가 될 때까지 — 그때 문서(dict)."""
    ref = test_db.collection('events').document(ev_id)
    return wait_db(ref, lambda s: (s.to_dict() or {}).get('staffCar') == text).to_dict()


def staff_new(pc, repo_url, custom_token, made, day):
    """새 일정표 → 최근 일정표는 가짜(빈 목록) → 편집 → 날짜를 day 로. 그 일정표 id."""
    doc_id = daily_new(pc, repo_url, custom_token(ALLOWED, allowed=True), made)
    fake_recent(pc, [])
    pc.click('#btn-edit')
    edit_cell(pc, '[data-k="date"]', kr_date(day))
    return doc_id


def test_daily_staff_writes_staffcar(pc, repo_url, custom_token, test_db, made, put_events):
    """불러온 줄의 담당을 고치고 칸 밖을 누르면 그 행사 내역서 staffCar = 담당 · 차량(차량은 그대로).
    맞춘 글은 줄 표시(data-ev-car)에도 남아 일정표와 같이 저장된다. 잘 적히면 알림이 없다."""
    day = ev_day(330)
    a = put_events(date=day.isoformat(), time='10시', titlePlace='가짜담당동 30-1', place='', contacts=['010-0000-3301'],
                   staffCar='가짜하나 · 1호차')
    doc_id = staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '1줄 불러왔습니다')
    set_text(pc, 'tr.item:nth-child(1) [data-f="staff"]', '가짜둘')
    pc.locator(OUTSIDE).first.click()
    staff_written(test_db, a, '가짜둘 · 1호차')
    wait_db(test_db.collection('docs').document(doc_id),
            lambda s: 'data-ev-car="가짜둘 · 1호차"' in (s.to_dict() or {}).get('html', ''))
    assert '내역서에' not in (pc.locator('#toast').text_content() or '')


def test_daily_staff_keeps_printed(pc, repo_url, custom_token, test_db, made, put_events):
    """'인쇄함'(printedAt == updatedAt) 행사에 적으면 printedAt 과 updatedAt 을 같은 새 시각으로 — 사무실 PC(pdf_sync.folder)가
    계속 '확정' 폴더로 본다(설계 3절 4번)."""
    from tools.sije_web.pdf_sync import folder
    day = ev_day(331)
    a = put_events(date=day.isoformat(), time='10시', titlePlace='가짜담당동 31-1', place='', contacts=['010-0000-3311'],
                   staffCar='가짜하나 · 1호차', printedAt=T0, updatedAt=T0)
    assert folder(ev_doc(test_db, a)) == '확정'                                    # 넣은 그대로 — 인쇄함
    staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '1줄 불러왔습니다')
    set_text(pc, 'tr.item:nth-child(1) [data-f="staff"]', '가짜둘')
    pc.locator(OUTSIDE).first.click()
    got = staff_written(test_db, a, '가짜둘 · 1호차')
    assert got['printedAt'] == got['updatedAt'] and got['updatedAt'] > T0, (got['printedAt'], got['updatedAt'])
    assert folder(got) == '확정'


def test_daily_staff_unprinted_stays_unprinted(pc, repo_url, custom_token, test_db, made, put_events):
    """인쇄 표시가 없는 행사 — 적은 뒤에도 printedAt 이 생기지 않는다('인쇄함' 으로 안 바뀐다, 설계 4절 실패 기준)."""
    from tools.sije_web.pdf_sync import folder
    day = ev_day(332)
    a = put_events(date=day.isoformat(), time='10시', titlePlace='가짜담당동 32-1', place='', contacts=['010-0000-3321'],
                   staffCar='가짜하나 · 1호차')
    staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '1줄 불러왔습니다')
    set_text(pc, 'tr.item:nth-child(1) [data-f="staff"]', '가짜둘')
    pc.locator(OUTSIDE).first.click()
    got = staff_written(test_db, a, '가짜둘 · 1호차')
    assert 'printedAt' not in got and got.get('updatedAt'), sorted(got)
    assert folder(got) == '확정 (인쇄 전)'


def test_daily_staff_edited_after_print_keeps_printedat(pc, repo_url, custom_token, test_db, made, put_events):
    """인쇄 뒤 이미 고친 행사(printedAt < updatedAt) — 적은 뒤에도 printedAt 은 넣은 값 그대로, 폴더는 '확정 (인쇄 전)' 그대로."""
    from tools.sije_web.pdf_sync import folder
    day = ev_day(333)
    up = T0 + datetime.timedelta(hours=1)
    a = put_events(date=day.isoformat(), time='10시', titlePlace='가짜담당동 33-1', place='', contacts=['010-0000-3331'],
                   staffCar='가짜하나 · 1호차', printedAt=T0, updatedAt=up)
    assert folder(ev_doc(test_db, a)) == '확정 (인쇄 전)'
    staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '1줄 불러왔습니다')
    set_text(pc, 'tr.item:nth-child(1) [data-f="staff"]', '가짜둘')
    pc.locator(OUTSIDE).first.click()
    got = staff_written(test_db, a, '가짜둘 · 1호차')
    assert got['printedAt'] == T0 and got['updatedAt'] > up, (got['printedAt'], got['updatedAt'])
    assert folder(got) == '확정 (인쇄 전)'


def test_daily_staff_hand_and_held_rows_untouched(pc, repo_url, custom_token, test_db, made, put_events):
    """손으로 친 줄(장소가 행사와 같아도 — 짐작해 잇지 않는다) · 연기 표시한 불러온 줄은 담당을 고쳐도 내역서에 안 적는다(설계 4절).
    대조: 그 아래 불러온 줄의 담당은 적힌다."""
    day = ev_day(334)
    iso = day.isoformat()
    h = put_events(date=iso, time='08시', titlePlace='가짜손동 34-1', place='', contacts=['010-0000-3341'],
                   staffCar='가짜원래 · 1호차', updatedAt=T0)
    k = put_events(date=iso, time='09시', titlePlace='가짜연기동 34-2', place='', contacts=['010-0000-3342'],
                   staffCar='가짜연기 · 2호차', updatedAt=T0)
    c = put_events(date=iso, time='10시', titlePlace='가짜대조동 34-3', place='', contacts=['010-0000-3343'],
                   staffCar='가짜대조 · 3호차', updatedAt=T0)
    staff_new(pc, repo_url, custom_token, made, day)
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="place"]', '가짜손동 34-1')         # 손으로 친 줄 — 이 행사는 '이미 있음'
    pc.click(EVENTS_BTN)
    wait_toast(pc, '2줄 불러왔습니다')
    open_more(pc)
    pc.click('tr.item:nth-child(2) .btn-state[data-set="연기"]')
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="staff"]', '가짜손담당')
    edit_cell(pc, 'tr.item:nth-child(2) [data-f="staff"]', '가짜연기담당')
    set_text(pc, 'tr.item:nth-child(3) [data-f="staff"]', '가짜대조둘')
    pc.locator(OUTSIDE).first.click()
    staff_written(test_db, c, '가짜대조둘 · 3호차')                                 # 대조 — 같은 일정표의 불러온 줄은 적힌다
    for ev_id, was in ((h, '가짜원래 · 1호차'), (k, '가짜연기 · 2호차')):
        got = ev_doc(test_db, ev_id)
        assert (got.get('staffCar'), got.get('updatedAt')) == (was, T0), (was, got.get('staffCar'), got.get('updatedAt'))


def test_daily_staff_other_field_no_write(pc, repo_url, custom_token, test_db, made, put_events):
    """불러온 줄의 메모 · 시간만 고치면(담당 · 차량 글이 마지막으로 맞춘 값 그대로) 내역서에 안 적는다 — 고칠 때마다 PDF 가
    다시 그려지지 않게(설계 4절). 대조: 그 아래 불러온 줄의 담당은 적힌다."""
    day = ev_day(335)
    iso = day.isoformat()
    a = put_events(date=iso, time='09시', titlePlace='가짜그대로동 35-1', place='', contacts=['010-0000-3351'],
                   staffCar='가짜하나 · 1호차', updatedAt=T0)
    c = put_events(date=iso, time='10시', titlePlace='가짜대조동 35-2', place='', contacts=['010-0000-3352'],
                   staffCar='가짜대조 · 2호차', updatedAt=T0)
    staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '2줄 불러왔습니다')
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="memo"]', '가짜 메모 고침')
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="time"]', '09시 30분')
    set_text(pc, 'tr.item:nth-child(2) [data-f="staff"]', '가짜대조둘')
    pc.locator(OUTSIDE).first.click()
    staff_written(test_db, c, '가짜대조둘 · 2호차')                                 # 대조
    got = ev_doc(test_db, a)
    assert (got.get('staffCar'), got.get('updatedAt')) == ('가짜하나 · 1호차', T0), (got.get('staffCar'), got.get('updatedAt'))


def test_daily_staff_after_reopen(pc, repo_url, custom_token, test_db, made, put_events):
    """불러온 줄의 이음은 일정표와 같이 저장된다 — 닫았다가 새로 열어 담당을 고쳐도 적힌다."""
    day = ev_day(336)
    a = put_events(date=day.isoformat(), time='10시', titlePlace='가짜담당동 36-1', place='', contacts=['010-0000-3361'],
                   staffCar='가짜하나 · 1호차')
    doc_id = staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '1줄 불러왔습니다')
    wait_db(test_db.collection('docs').document(doc_id), lambda s: f'data-ev="{a}"' in (s.to_dict() or {}).get('html', ''))
    pc.click('#btn-edit')                                                           # 편집 완료
    open_doc(pc, repo_url, DAILY, doc_id, custom_token(ALLOWED, allowed=True))      # 새로 열기
    fake_recent(pc, [])
    pc.click('#btn-edit')
    set_text(pc, 'tr.item:nth-child(1) [data-f="staff"]', '가짜다시')
    pc.locator(OUTSIDE).first.click()
    staff_written(test_db, a, '가짜다시 · 1호차')


def test_daily_staff_sheet_edit_not_overwritten(pc, repo_url, custom_token, test_db, made, put_events):
    """불러온 뒤 내역서에서 따로 고친 담당은 일정표가 덮지 않는다 — 일정표의 그 줄 담당 · 차량이 다시 바뀌기 전까지(설계 4절).
    일정표에서는 다른 칸만 고친다. 대조: 그 아래 불러온 줄의 담당은 적힌다."""
    day = ev_day(337)
    iso = day.isoformat()
    a = put_events(date=iso, time='09시', titlePlace='가짜내역동 37-1', place='', contacts=['010-0000-3371'],
                   staffCar='가짜하나 · 1호차', updatedAt=T0)
    c = put_events(date=iso, time='10시', titlePlace='가짜대조동 37-2', place='', contacts=['010-0000-3372'],
                   staffCar='가짜대조 · 2호차', updatedAt=T0)
    staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '2줄 불러왔습니다')
    t1 = T0 + datetime.timedelta(minutes=5)
    test_db.collection('events').document(a).update({'staffCar': '내역서에서', 'updatedAt': t1})   # 내역서 화면에서 고친 것처럼
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="memo"]', '가짜 메모 고침')
    set_text(pc, 'tr.item:nth-child(2) [data-f="staff"]', '가짜대조둘')
    pc.locator(OUTSIDE).first.click()
    staff_written(test_db, c, '가짜대조둘 · 2호차')                                 # 대조
    got = ev_doc(test_db, a)
    assert (got.get('staffCar'), got.get('updatedAt')) == ('내역서에서', t1), (got.get('staffCar'), got.get('updatedAt'))


def test_daily_staff_clear_both_empties_sheet(pc, repo_url, custom_token, test_db, made, put_events):
    """불러온 줄(다른 칸은 그대로)의 담당 · 차량을 둘 다 지우면 내역서 칸도 비운다(설계 3절 3번)."""
    day = ev_day(338)
    a = put_events(date=day.isoformat(), time='10시', titlePlace='가짜담당동 38-1', place='', contacts=['010-0000-3381'],
                   staffCar='가짜하나 · 1호차')
    staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '1줄 불러왔습니다')
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="staff"]', '')
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="car"]', '')
    pc.locator(OUTSIDE).first.click()
    staff_written(test_db, a, '')


def test_daily_staff_cleared_row_unlinks(pc, repo_url, custom_token, test_db, made, put_events):
    """불러온 줄을 손으로 다 비웠다가 바로 다른 일을 쳐도 옛 행사 내역서에 안 적힌다 — 다 비운 줄은 이음을 뗀다(Review Focus 1).
    담당 · 차량은 맨 끝에 비운다 — 비우는 도중에 저장이 돌아도 담당 · 차량이 그대로이거나 차량 칸에 있어(건너뜀) 안 적힌다.
    대조: 그 아래 불러온 줄의 담당은 적힌다."""
    day = ev_day(339)
    iso = day.isoformat()
    a = put_events(date=iso, time='09시', titlePlace='가짜비움동 39-1', place='', contacts=['010-0000-3391'],
                   staffCar='가짜하나 · 1호차', updatedAt=T0)
    c = put_events(date=iso, time='10시', titlePlace='가짜대조동 39-2', place='', contacts=['010-0000-3392'],
                   staffCar='가짜대조 · 2호차', updatedAt=T0)
    staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '2줄 불러왔습니다')
    full = pc.locator('tr.item').first.evaluate(
        "(tr) => [...tr.querySelectorAll('[data-f]')].filter((e) => e.textContent.trim()).map((e) => e.dataset.f)")
    assert 'staff' in full and 'car' in full and 'place' in full, full
    for f in [f for f in full if f not in ('staff', 'car')] + ['staff', 'car']:
        edit_cell(pc, f'tr.item:nth-child(1) [data-f="{f}"]', '')
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="work"]', '가짜 새 일')                # 바로 다른 일
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="staff"]', '가짜새담당')
    set_text(pc, 'tr.item:nth-child(2) [data-f="staff"]', '가짜대조둘')
    pc.locator(OUTSIDE).first.click()
    staff_written(test_db, c, '가짜대조둘 · 2호차')                                 # 대조
    got = ev_doc(test_db, a)
    assert (got.get('staffCar'), got.get('updatedAt')) == ('가짜하나 · 1호차', T0), (got.get('staffCar'), got.get('updatedAt'))


def test_daily_staff_photo_fill_reused_row_unlinks(pc, repo_url, custom_token, test_db, made, put_events):
    """옛 이음이 남은 빈 줄(칸은 비고 data-ev 는 남은 옛 저장본처럼)을 사진으로 채우면 이음을 뗀다(fillRows, Review Focus 2) —
    사진으로 읽은 담당이 옛 행사 내역서에 적히면 안 된다. 대조: 그 아래 불러온 줄의 담당은 적힌다."""
    fake_note_api(pc, answer=answer_rows([note_row(staff='가짜사진담당', work='가짜 사진 일')]))
    day = ev_day(340)
    iso = day.isoformat()
    a = put_events(date=iso, time='09시', titlePlace='가짜사진동 40-1', place='', contacts=['010-0000-3401'],
                   staffCar='가짜하나 · 1호차', updatedAt=T0)
    c = put_events(date=iso, time='10시', titlePlace='가짜대조동 40-2', place='', contacts=['010-0000-3402'],
                   staffCar='가짜대조 · 2호차', updatedAt=T0)
    staff_new(pc, repo_url, custom_token, made, day)
    pc.locator('.btn-photo').wait_for(timeout=10_000)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '2줄 불러왔습니다')
    pc.wait_for_timeout(2_500)                     # 불러온 뒤의 저장 차례(2초)가 지나간 뒤에 — 그 차례가 빈 줄 이음을 먼저 떼지 않게
    pc.locator('tr.item').first.evaluate("""(tr, id) => { tr.querySelectorAll('[data-f]').forEach((e) => { e.textContent = ''; });
        tr.dataset.ev = id; tr.dataset.evCar = '가짜하나 · 1호차'; }""", a)
    pick_photo(pc)
    wait_toast(pc, '1줄을 채웠습니다')
    assert text_of(pc, 'tr.item:nth-child(1) [data-f="staff"]') == '가짜사진담당'
    set_text(pc, 'tr.item:nth-child(2) [data-f="staff"]', '가짜대조둘')
    pc.locator(OUTSIDE).first.click()
    staff_written(test_db, c, '가짜대조둘 · 2호차')                                 # 대조
    got = ev_doc(test_db, a)
    assert (got.get('staffCar'), got.get('updatedAt')) == ('가짜하나 · 1호차', T0), (got.get('staffCar'), got.get('updatedAt'))
    assert pc.locator('tr.item').first.get_attribute('data-ev') is None


def test_daily_staff_write_failure_toast_and_retry(pc, repo_url, custom_token, test_db, made, put_events):
    """못 적으면(끊김 · 저장소 거절) 알림 한 줄 '내역서에 담당을 적지 못했습니다 (오류 이름)' — 일정표 저장은 그대로(Review Focus 3).
    실패가 이어지는 동안은 다시 안 알린다(다시 해 본 것은 센다). 다음 저장 때 다시 — 진짜로 되돌린 뒤 아무 칸이나 고치면 적힌다.
    잘 적힌 뒤의 실패는 다시 알린다. 실패는 화면에 넘긴 writeStaffCar 를 거절하는 가짜로 바꿔 일으킨다."""
    day = ev_day(341)
    a = put_events(date=day.isoformat(), time='10시', titlePlace='가짜실패동 41-1', place='', contacts=['010-0000-3411'],
                   staffCar='가짜하나 · 1호차')
    doc_id = staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '1줄 불러왔습니다')
    pc.evaluate("""() => { const D = window.FoodbellDoc; window.__realWrite = D.writeStaffCar; window.__tries = 0;
        window.__failWrite = () => { window.__tries++; return Promise.reject(Object.assign(new Error('가짜'), { code: 'unavailable' })); };
        D.writeStaffCar = window.__failWrite; }""")
    set_text(pc, 'tr.item:nth-child(1) [data-f="staff"]', '가짜실패')
    pc.locator(OUTSIDE).first.click()
    assert wait_toast(pc, '내역서에') == '내역서에 담당을 적지 못했습니다 (unavailable)'
    wait_db(test_db.collection('docs').document(doc_id), lambda s: '가짜실패' in (s.to_dict() or {}).get('html', ''))   # 일정표 저장은 그대로
    pc.evaluate("() => { const t = document.getElementById('toast'); t.textContent = ''; t.hidden = true; }")
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="memo"]', '가짜 메모 고침')          # 다음 저장 — 다시 해 보지만 또 알리지 않는다
    pc.wait_for_function('window.__tries >= 2', timeout=15_000)
    pc.wait_for_timeout(500)
    assert '내역서에' not in (pc.locator('#toast').text_content() or '')
    assert ev_doc(test_db, a).get('staffCar') == '가짜하나 · 1호차'
    pc.evaluate('() => { window.FoodbellDoc.writeStaffCar = window.__realWrite; }')
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="memo"]', '가짜 메모 다시')          # 아무 칸 — 다음 저장 때 다시 적는다
    staff_written(test_db, a, '가짜실패 · 1호차')
    pc.evaluate('() => { window.FoodbellDoc.writeStaffCar = window.__failWrite; }')   # 잘 적힌 뒤의 실패는 다시 알린다
    set_text(pc, 'tr.item:nth-child(1) [data-f="staff"]', '가짜실패둘')
    pc.locator(OUTSIDE).first.click()
    assert wait_toast(pc, '내역서에') == '내역서에 담당을 적지 못했습니다 (unavailable)'


def test_daily_staff_name_button_writes(pc, repo_url, custom_token, test_db, made, put_events):
    """이름 단추로 담당을 넣어도(손으로 치지 않고 입력 이벤트로 들어감) 칸을 떠나면 적힌다(Review Focus 4)."""
    day = ev_day(342)
    a = put_events(date=day.isoformat(), time='10시', titlePlace='가짜단추동 42-1', place='', contacts=['010-0000-3421'],
                   staffCar='가짜하나 · 1호차')
    staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '1줄 불러왔습니다')
    fake_recent(pc, ['가짜단추'])
    pc.click('tr.item:nth-child(1) [data-f="staff"]')
    pc.locator('.staff-pick button').filter(has_text=re.compile('^가짜단추$')).wait_for(timeout=15_000)
    pick_name(pc, '가짜단추')
    assert text_of(pc, 'tr.item:nth-child(1) [data-f="staff"]') == '가짜하나 · 가짜단추'
    pc.locator(OUTSIDE).first.click()
    staff_written(test_db, a, '가짜하나 · 가짜단추 · 1호차')


def test_daily_staff_link_not_shared(pc, repo_url, custom_token, test_db, made, put_events, tmp_path):
    """줄에 남긴 행사 id 는 일정표 저장 HTML 에만 — 직원 게시판 한 장(share) · 채운 줄 목록(rowsData) · 목록 요약(summary) ·
    직원 사진 카드 · 콘솔 · 주소에는 없다(Review Focus 5). 대조: 저장 HTML(serialize)에는 있다."""
    day = ev_day(343)
    a = put_events(date=day.isoformat(), time='10시', titlePlace='가짜공유동 43-1', place='', contacts=['010-0000-3431'],
                   staffCar='가짜하나 · 1호차')
    logs = []
    pc.on('console', lambda m: logs.append(m.text))
    staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '1줄 불러왔습니다')
    set_text(pc, 'tr.item:nth-child(1) [data-f="staff"]', '가짜둘')
    pc.locator(OUTSIDE).first.click()
    staff_written(test_db, a, '가짜둘 · 1호차')
    assert f'data-ev="{a}"' in pc.evaluate('window.FoodbellDoc.serialize()')             # 대조 — id 는 저장 HTML 에 있다
    shared = pc.evaluate('() => JSON.stringify([window.FoodbellDoc.share(), window.FoodbellDoc.rowsData(), window.FoodbellDoc.summary()])')
    assert '가짜둘' in shared and a not in shared and 'data-ev' not in shared, shared
    watch_shots(pc, 'root.outerHTML')
    save_pages(pc, tmp_path)
    shots = pc.evaluate('window.__shots')
    assert shots and all('가짜둘' in s and a not in s and 'data-ev' not in s for s in shots)
    seen = '\n'.join(logs) + pc.url
    assert a not in seen, seen


# ---------- 빈틈 둘 (2026-12-03, 계획 Task 5) ----------
# ① 담당을 치고 곧바로 '목록' · 창을 닫음 — 지금 차례(칸을 떠난 뒤 2초)를 기다리기 전에 쪽이 넘어가 안 적혔다.
#    '목록' 은 기다리던 적기를 바로 하고 일정표 저장과 같은 한도(3초)로 함께 기다린다. 일정표를 열 때도 한 번 적는다.
# ② 불러온 줄의 장소 칸 글자를 고치면 이음을 뗀다(사장님 12-03 — 장소 오타만 고쳐도 끊기는 것까지 아시고 고르심).
# 날짜는 ev_day(344 ~ 347).

LIST_LIMIT = 6.0   # '목록' 을 누르고 쪽이 넘어가기까지(초) — 한도 3초(store.js CONFIRM_WAIT) + 여유 3초


def test_daily_staff_list_button_right_after_typing(pc, repo_url, custom_token, test_db, made, put_events):
    """불러온 줄의 담당을 고치고 기다리지 않고 '목록'(편집 중에도 보인다) → 넘어가기 전에 그 행사 내역서에 적는다(빈틈 ①)."""
    day = ev_day(344)
    a = put_events(date=day.isoformat(), time='10시', titlePlace='가짜목록동 44-1', place='', contacts=['010-0000-3441'],
                   staffCar='가짜하나 · 1호차')
    staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '1줄 불러왔습니다')
    assert pc.evaluate("document.body.classList.contains('editing')") and pc.locator('#btn-list').is_visible()
    set_text(pc, 'tr.item:nth-child(1) [data-f="staff"]', '가짜둘')
    pc.click('#btn-list')                                                           # 편집 완료를 안 눌러도 — 바로 '목록'
    staff_written(test_db, a, '가짜둘 · 1호차')
    wait_view(pc, 'list')


def test_daily_staff_written_on_reopen(pc, repo_url, custom_token, test_db, made, put_events):
    """못 적은 채 떠난 일정표(가짜 writeStaffCar 가 거절)를 다시 열면 칸을 안 고쳐도 적는다 — 창을 닫아 못 적은 것을 다음에 열 때(빈틈 ①)."""
    day = ev_day(345)
    a = put_events(date=day.isoformat(), time='10시', titlePlace='가짜다시동 45-1', place='', contacts=['010-0000-3451'],
                   staffCar='가짜하나 · 1호차')
    doc_id = staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '1줄 불러왔습니다')
    pc.evaluate("""() => { window.FoodbellDoc.writeStaffCar = () =>
        Promise.reject(Object.assign(new Error('가짜'), { code: 'unavailable' })); }""")
    set_text(pc, 'tr.item:nth-child(1) [data-f="staff"]', '가짜다시')
    pc.locator(OUTSIDE).first.click()
    wait_db(test_db.collection('docs').document(doc_id), lambda s: '가짜다시' in (s.to_dict() or {}).get('html', ''))
    assert ev_doc(test_db, a).get('staffCar') == '가짜하나 · 1호차'                  # 아직 못 적었다
    open_doc(pc, repo_url, DAILY, doc_id, custom_token(ALLOWED, allowed=True))      # 다시 열기(가짜는 사라진다) — 칸은 안 고친다
    staff_written(test_db, a, '가짜다시 · 1호차')


def test_daily_staff_list_button_not_stuck(pc, repo_url, custom_token, test_db, made, put_events):
    """writeStaffCar 가 끝나지 않아도(신호가 약해 매달림) '목록' 은 한도 안에 넘어가고 일정표는 저장된다(빈틈 ①).
    대조: 가짜가 불렸다 — 표시는 쪽이 넘어가도 남는 같은 탭 sessionStorage 에(기능이 없으면 불리기 전에 넘어가 빨갛다, #169)."""
    day = ev_day(346)
    put_events(date=day.isoformat(), time='10시', titlePlace='가짜매달림동 46-1', place='', contacts=['010-0000-3461'],
               staffCar='가짜하나 · 1호차')
    doc_id = staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '1줄 불러왔습니다')
    pc.evaluate("""() => { window.FoodbellDoc.writeStaffCar = () => {
        sessionStorage.setItem('test-staff-hang', '1'); return new Promise(() => {}); }; }""")
    set_text(pc, 'tr.item:nth-child(1) [data-f="staff"]', '가짜매달림')
    t0 = time.monotonic()
    pc.click('#btn-list')
    pc.wait_for_url(lambda u: '?id=' not in u, wait_until='commit', timeout=15_000)
    took = time.monotonic() - t0
    print(f"'목록' → 넘어감 {took:.2f}초")
    assert took < LIST_LIMIT, took
    wait_view(pc, 'list')
    assert pc.evaluate("sessionStorage.getItem('test-staff-hang')") == '1'          # 대조 — 넘어가기 전에 적기를 시작했다
    wait_db(test_db.collection('docs').document(doc_id), lambda s: '가짜매달림' in (s.to_dict() or {}).get('html', ''))


def test_daily_staff_place_edit_unlinks(pc, repo_url, custom_token, test_db, made, put_events):
    """불러온 줄의 장소를 고치면 이음을 뗀다 — 그 줄 담당도 고쳐도 원래 행사 내역서에 안 적힌다(빈틈 ②).
    대조: 그 아래 담당만 고친 불러온 줄은 적힌다 — 그것을 먼저 기다린다(위에서부터 차례로 적는다)."""
    day = ev_day(347)
    iso = day.isoformat()
    a = put_events(date=iso, time='09시', titlePlace='가짜장소동 47-1', place='', contacts=['010-0000-3471'],
                   staffCar='가짜하나 · 1호차', updatedAt=T0)
    b = put_events(date=iso, time='10시', titlePlace='가짜대조동 47-2', place='', contacts=['010-0000-3472'],
                   staffCar='가짜대조 · 2호차', updatedAt=T0)
    staff_new(pc, repo_url, custom_token, made, day)
    pc.click(EVENTS_BTN)
    wait_toast(pc, '2줄 불러왔습니다')
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="place"]', '가짜다른곳 47-9')
    edit_cell(pc, 'tr.item:nth-child(1) [data-f="staff"]', '가짜다른담당')
    set_text(pc, 'tr.item:nth-child(2) [data-f="staff"]', '가짜대조둘')
    pc.locator(OUTSIDE).first.click()
    staff_written(test_db, b, '가짜대조둘 · 2호차')                                 # 대조
    got = ev_doc(test_db, a)
    assert (got.get('staffCar'), got.get('updatedAt')) == ('가짜하나 · 1호차', T0), (got.get('staffCar'), got.get('updatedAt'))
