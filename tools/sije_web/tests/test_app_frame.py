"""'푸드벨 업무' 큰 틀 화면 app.html 시험 — 설계서 docs/superpowers/specs/2026-12-10-foodbell-app-frame-design.md 6절.
시험 프로젝트 + 가짜 계정으로 연다. 서류 화면 · today.html 은 가짜 한 장으로 바꿔 받는다(이동만 본다 — 저장소를 덜 읽게).
서비스 워커는 막는다(가짜 한 장 바꿔치기가 워커에 가로채이지 않게). 손님 정보는 없다."""
import re
from urllib.parse import urlparse

import pytest
from conftest import ROOT

OWNER = 'app-owner@example.com'
VIEWER = 'app-viewer@example.com'   # 보기 명단(직원) — 일일 일정표만

NAMES = ['일정', '손님께 보낼 서류', '우리 서류', '알바비']
SEND_DOCS = [('시제견적서', 'sije-quote.html'), ('행사견적서', 'event-quote.html'), ('거래명세서', 'statement.html')]
OUR_DOCS = [('시제 작업지시서', 'sije-worksheet.html'), ('시제행사 목록', 'sije-list.html')]
LOGIN_NOTE = "직원이시면 단톡방 공지의 '푸드벨 일정' 링크를 누르세요"

# 직원 암호 기억 칸 — today.html 의 KEY_STORE 값을 그대로 읽는다(새 이름을 만들지 않는다)
TODAY_KEY = re.search(r"const KEY_STORE = '([^']+)'", (ROOT / 'today.html').read_text(encoding='utf-8')).group(1)
STUBBED = re.compile(r'/(daily-schedule|sije-quote|event-quote|statement|sije-worksheet|sije-list|staff-pay|today)\.html')


def _stub(route):
    route.fulfill(status=200, content_type='text/html; charset=utf-8',
                  body='<!doctype html><meta charset="utf-8"><title>가짜</title><p id="stub">가짜 화면</p>')


def _stub_back(route):
    """가짜 한 장 + 진짜 '‹ 푸드벨' 단추(js/app-back.js) — 단추가 방문 기록을 어떻게 남기는지 본다. 페이지에 걸면 _stub 보다 먼저 받는다."""
    route.fulfill(status=200, content_type='text/html; charset=utf-8',
                  body='<!doctype html><meta charset="utf-8"><title>가짜</title><p id="stub">가짜 화면</p>'
                       '<script src="js/app-back.js"></script>')


def is_app(url):
    return urlparse(url).path.endswith('/app.html')   # 물음표 뒤(testToken 등)는 보지 않는다


RETRY = '다시 시도'
STORE_JS = re.compile(r'/js/sije/store\.js')   # app.html 이 파이어베이스로 가는 길 — 막으면 신호가 약한 것과 같다


def new_page(browser, *, reduced=False, today_key=None):
    ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True,
                              service_workers='block', reduced_motion='reduce' if reduced else 'no-preference')
    if today_key:
        ctx.add_init_script(f'localStorage.setItem({TODAY_KEY!r}, {today_key!r})')
    ctx.route(STUBBED, _stub)
    pg = ctx.new_page()
    pg.errors = []
    pg.on('pageerror', lambda e: pg.errors.append(str(e)))
    return ctx, pg


@pytest.fixture
def opened(browser):
    made = []

    def make(**kw):
        ctx, pg = new_page(browser, **kw)
        made.append((ctx, pg))
        return pg

    yield make
    errors = [e for _, pg in made for e in pg.errors]
    for ctx, _ in made:
        ctx.close()
    assert errors == [], errors


def open_app(pg, repo_url, query=''):
    pg.goto(f'{repo_url}app.html{query}', wait_until='domcontentloaded')


def open_owner(pg, repo_url, custom_token):
    open_app(pg, repo_url, f'?testToken={custom_token(OWNER, True)}')
    pg.wait_for_selector('.app-tile', state='visible', timeout=20_000)


def tile(pg, name):
    return pg.locator('.app-tile', has=pg.locator('.app-tile-name', has_text=re.compile(f'^{name}$')))


def big_docs(pg):
    return pg.locator('#app-big .app-doc')


# ---------- 사장님(owner) ----------

def test_owner_sees_four_tiles(opened, repo_url, custom_token):
    pg = opened()
    open_owner(pg, repo_url, custom_token)
    assert pg.locator('.app-tile').count() == 4
    assert pg.locator('.app-tile-name').all_inner_texts() == NAMES
    assert pg.locator('#app-login').is_hidden()
    # 대조(아래 test_weak_signal_*) — 판정이 제때 나면 8초가 지나도 '다시 시도' 가 안 뜨고 네모 그대로
    pg.wait_for_timeout(8_500)
    assert pg.get_by_role('button', name=RETRY).is_hidden()
    assert pg.locator('.app-tile:visible').count() == 4
    assert pg.locator('#app-login').is_hidden()


def test_send_docs_tile_opens_three_buttons_then_statement(opened, repo_url, custom_token):
    pg = opened()
    open_owner(pg, repo_url, custom_token)
    tile(pg, '손님께 보낼 서류').click()
    pg.wait_for_selector('#app-big.full', timeout=5_000)
    assert big_docs(pg).all_inner_texts() == [n for n, _ in SEND_DOCS]
    assert [big_docs(pg).nth(i).get_attribute('href') for i in range(3)] == [f for _, f in SEND_DOCS]
    # '‹ 칸 고르기'(화살표는 SVG 그림 — 이모지 · 특수문자를 쓰지 않는다) 로 닫고 '우리 서류' 를 열면 단추 2개
    pg.get_by_role('button', name='칸 고르기').click()
    pg.wait_for_selector('#app-big', state='hidden', timeout=5_000)
    tile(pg, '우리 서류').click()
    pg.wait_for_selector('#app-big.full', timeout=5_000)
    assert big_docs(pg).all_inner_texts() == [n for n, _ in OUR_DOCS]
    assert [big_docs(pg).nth(i).get_attribute('href') for i in range(2)] == [f for _, f in OUR_DOCS]
    pg.get_by_role('button', name='칸 고르기').click()
    pg.wait_for_selector('#app-big', state='hidden', timeout=5_000)
    tile(pg, '손님께 보낼 서류').click()
    big_docs(pg).filter(has_text='거래명세서').click()
    pg.wait_for_url('**/statement.html', timeout=10_000)
    assert pg.evaluate("sessionStorage.getItem('foodbell-app')") == '1'   # 같은 창(앱 창) 안의 서류 화면도 표시를 본다


@pytest.mark.parametrize('name,file', [('알바비', 'staff-pay.html'), ('일정', 'daily-schedule.html')])
def test_single_tiles_go_straight(opened, repo_url, custom_token, name, file):
    pg = opened()
    open_owner(pg, repo_url, custom_token)
    tile(pg, name).click()
    assert big_docs(pg).count() == 0   # 단추 없이
    pg.wait_for_url(f'**/{file}', timeout=10_000)


def test_back_returns_to_tile_grid(opened, repo_url, custom_token):
    pg = opened()
    open_owner(pg, repo_url, custom_token)
    tile(pg, '손님께 보낼 서류').click()
    big_docs(pg).filter(has_text='거래명세서').click()
    pg.wait_for_url('**/statement.html', timeout=10_000)
    pg.go_back(wait_until='domcontentloaded')
    pg.wait_for_selector('.app-tile', state='visible', timeout=20_000)
    assert pg.locator('#app-big').is_hidden()
    # 브라우저가 커진 화면째 되살린 경우(bfcache, pageshow persisted)도 첫 화면으로
    tile(pg, '우리 서류').click()
    pg.wait_for_selector('#app-big.full', timeout=5_000)
    pg.evaluate("dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))")
    assert pg.locator('#app-big').is_hidden()
    assert pg.locator('.app-tile').count() == 4


def test_reduced_motion_changes_at_once(opened, repo_url, custom_token):
    """누른 직후 한 장면 뒤 — 보통은 아직 커지는 중, 움직임 줄이기면 이미 화면 가득."""
    grab = """(name) => new Promise((ok) => {
      [...document.querySelectorAll('.app-tile')].find((t) => t.querySelector('.app-tile-name').textContent === name).click();
      requestAnimationFrame(() => { const r = document.getElementById('app-big').getBoundingClientRect();
        ok([Math.round(r.width), document.documentElement.clientWidth]); });
    })"""
    normal = opened()
    open_owner(normal, repo_url, custom_token)
    w, full = normal.evaluate(grab, '손님께 보낼 서류')
    assert w < full, (w, full)
    calm = opened(reduced=True)
    open_owner(calm, repo_url, custom_token)
    w, full = calm.evaluate(grab, '손님께 보낼 서류')
    assert w == full, (w, full)


def test_app_mark_in_session(opened, repo_url):
    pg = opened()
    open_app(pg, repo_url)
    pg.wait_for_selector('#app-login', state='visible', timeout=20_000)
    assert pg.evaluate("sessionStorage.getItem('foodbell-app')") == '1'


# ---------- 직원(viewer) · 로그인 안 함 ----------

def test_viewer_goes_to_daily_schedule(opened, repo_url, custom_token):
    pg = opened()
    pg.route(STUBBED, _stub_back)   # 일정표 가짜에 진짜 '‹ 푸드벨' 단추 스크립트를 싣는다
    open_app(pg, repo_url, f'?testToken={custom_token(VIEWER, False, viewer=True)}')
    pg.wait_for_url('**/daily-schedule.html', timeout=20_000)
    pg.wait_for_load_state('load')
    # 보기 전용은 일정 하나뿐 — 앱 표시를 지우고 넘어가서, 누르면 다시 일정표로 튕기는 '‹ 푸드벨' 이 안 뜬다
    assert pg.evaluate("sessionStorage.getItem('foodbell-app')") is None
    assert pg.locator('#app-back').count() == 0


def test_no_login_with_staff_key_goes_to_today(opened, repo_url):
    pg = opened(today_key='app-test-key-1234')
    open_app(pg, repo_url)
    pg.wait_for_url('**/today.html', timeout=20_000)
    # 직원 쪽은 표시를 그대로 둔다 — today.html 의 '사무실 로그인' 줄이 이 표시로 뜬다(test_today_office_login_only_with_app_mark)
    assert pg.evaluate("sessionStorage.getItem('foodbell-app')") == '1'


def test_no_login_no_key_shows_login_box(opened, repo_url):
    pg = opened()
    open_app(pg, repo_url)
    pg.wait_for_selector('#app-login', state='visible', timeout=20_000)
    assert pg.get_by_role('button', name='구글로 로그인').is_visible()
    assert LOGIN_NOTE in pg.locator('#app-login').inner_text()
    assert pg.locator('.app-tile:visible').count() == 0


def test_login_param_keeps_login_box_even_with_key(opened, repo_url):
    pg = opened(today_key='app-test-key-1234')
    open_app(pg, repo_url, '?login=1')
    pg.wait_for_selector('#app-login', state='visible', timeout=20_000)
    pg.wait_for_timeout(500)
    assert pg.url.endswith('app.html?login=1')


# ---------- 신호가 약할 때 — 위 막대만 보인 채 멈추지 않는다 ----------

def test_weak_signal_shows_retry(opened, repo_url):
    """store.js(파이어베이스로 가는 길)를 못 받으면 8초쯤 뒤 로그인 상자에 연결 안내와 '다시 시도'. 누르면 다시 연다."""
    pg = opened()
    pg.route(STORE_JS, lambda r: r.abort())
    open_app(pg, repo_url)
    retry = pg.get_by_role('button', name=RETRY)
    retry.wait_for(state='visible', timeout=12_000)
    assert pg.locator('#app-net').is_visible()
    assert pg.locator('#app-net').inner_text() == '인터넷 연결을 확인해 주세요'
    assert pg.locator('.app-tile:visible').count() == 0
    # 휴대폰 폭 — 넘침 0 · 누르는 자리 44px 이상 · '다시 시도' 가 한 줄(낱말 중간에서 안 끊김).
    # html · body 가 overflow-x:hidden 이라 문서 scrollWidth 는 넘침을 못 본다 — 요소마다 오른쪽 끝을 잰다.
    # 그 재기가 넘침을 볼 수 있는지 같은 실행에서 대조(600px 상자를 잠깐 넣었다 뺀다)
    measure = """() => { const de = document.documentElement, b = document.getElementById('app-retry');
        const right = () => Math.max(...[...document.body.querySelectorAll('*')].map((e) => e.getBoundingClientRect().right));
        const r = document.createRange(); r.selectNodeContents(b);
        const tops = new Set([...r.getClientRects()].map((x) => Math.round(x.top)));
        const probe = document.createElement('div'); probe.style.width = '600px'; probe.style.height = '1px';
        document.body.append(probe); const ctl = right() > de.clientWidth; probe.remove();
        return { cw: de.clientWidth, over: Math.ceil(right() - de.clientWidth), h: b.getBoundingClientRect().height,
                 lines: tops.size, ctl }; }"""
    for w in (320, 360, 390):
        pg.set_viewport_size({'width': w, 'height': 844})
        got = pg.evaluate(measure)
        assert got['cw'] == w and got['ctl'] is True, got
        assert got['over'] <= 0 and got['h'] >= 44 and got['lines'] == 1, (w, got)
    with pg.expect_navigation(timeout=10_000):
        retry.click()


def test_weak_signal_late_decision_hides_retry(opened, repo_url):
    """판정이 8초 넘어 늦게 나도 — 그때 맞는 화면(로그인 안 함 → 로그인 상자)으로 바뀌고 '다시 시도' · 연결 안내는 숨는다."""
    held = []
    pg = opened()
    pg.route(STORE_JS, lambda r: held.append(r))
    pg.goto(f'{repo_url}app.html', wait_until='commit')   # 모듈이 안 오면 DOMContentLoaded 도 안 온다(모듈은 그 전에 돈다)
    retry = pg.get_by_role('button', name=RETRY)
    retry.wait_for(state='visible', timeout=12_000)
    held[0].continue_()
    retry.wait_for(state='hidden', timeout=20_000)
    assert pg.locator('#app-login').is_visible()
    assert pg.locator('#app-net').is_hidden()


# ---------- '‹ 푸드벨' 단추가 방문 기록을 쌓지 않는다 ----------

def test_back_button_goes_back_to_app(opened, repo_url, custom_token):
    """앱 → 서류 → '‹ 푸드벨': 기록이 늘지 않고(뒤로) 앱 첫 화면으로. 늘면 휴대폰 '뒤로' 가 방금 본 서류로 돌아간다."""
    pg = opened()
    pg.route(STUBBED, _stub_back)
    open_owner(pg, repo_url, custom_token)
    tile(pg, '손님께 보낼 서류').click()
    big_docs(pg).filter(has_text='거래명세서').click()
    pg.wait_for_url('**/statement.html', timeout=10_000)
    n = pg.evaluate('history.length')
    pg.locator('#app-back button').click()
    pg.wait_for_url(is_app, timeout=10_000)
    pg.wait_for_selector('.app-tile', state='visible', timeout=20_000)
    assert pg.evaluate('history.length') == n


def test_back_button_after_moving_inside_docs_replaces(opened, repo_url):
    """서류 안에서 한 번 옮긴 뒤(목록 → 서류, location.href) '‹ 푸드벨': 뒤로가 아니라 앱으로 바꿔 넣기 — 기록 수 그대로."""
    pg = opened()
    pg.route(STUBBED, _stub_back)
    open_app(pg, repo_url)
    pg.wait_for_selector('#app-login', state='visible', timeout=20_000)
    pg.evaluate("() => { location.href = 'statement.html'; }")
    pg.wait_for_url('**/statement.html', timeout=10_000)
    pg.evaluate("() => { location.href = 'sije-quote.html'; }")
    pg.wait_for_url('**/sije-quote.html', timeout=10_000)
    n = pg.evaluate('history.length')
    pg.locator('#app-back button').click()
    pg.wait_for_url(is_app, timeout=10_000)
    pg.wait_for_selector('#app-login', state='visible', timeout=20_000)
    assert pg.evaluate('history.length') == n


# ---------- 서류 화면의 '‹ 푸드벨' 단추(js/app-back.js) · today.html 의 '사무실 로그인' 줄 — 설계 3-5 · 3-6 ----------
# 서류 화면 · today.html 은 진짜로 연다(로그인 안 함 — 단추는 로그인 전에도 그려진다). app.html 만 가짜 한 장(이동만 본다).

BACK_PAGES = sorted(p.name for p in ROOT.glob('*.html') if 'js/app-back.js?v=' in p.read_text(encoding='utf-8'))
APP_MARK = "try { sessionStorage.setItem('foodbell-app', '1'); } catch (e) {}"   # 앱 창(app.html)에서 넘어온 것처럼


@pytest.fixture
def real(browser):
    made = []

    def make(*, mark):
        ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True,
                                  service_workers='block')
        if mark:
            ctx.add_init_script(APP_MARK)
        ctx.route(re.compile(r'/app\.html'), _stub)
        pg = ctx.new_page()
        pg.errors = []
        pg.on('pageerror', lambda e: pg.errors.append(str(e)))
        made.append((ctx, pg))
        return pg

    yield make
    errors = [e for _, pg in made for e in pg.errors]
    for ctx, _ in made:
        ctx.close()
    assert errors == [], errors


def open_doc_page(real, repo_url, file, *, mark):
    pg = real(mark=mark)
    pg.goto(f'{repo_url}{file}', wait_until='load')   # app-back.js 는 body 끝에서 돈다 — load 면 이미 그렸다
    if mark:
        pg.locator('#app-back button').wait_for(state='visible', timeout=10_000)
    return pg


def test_app_back_pages_are_seven():
    """단추를 붙인 서류 화면은 7개 — 아래 시험의 화면 목록은 이 코드 읽기에서 받는다."""
    assert len(BACK_PAGES) == 7, BACK_PAGES


@pytest.mark.parametrize('file', BACK_PAGES)
def test_app_back_only_with_app_mark(real, repo_url, file):
    """표시가 없으면(브라우저로 바로 연 경우) 단추 요소가 아예 없고, 있으면 '‹ 푸드벨' 이 보이고 누르면 app.html 로."""
    plain = open_doc_page(real, repo_url, file, mark=False)
    assert plain.locator('#app-back').count() == 0
    pg = open_doc_page(real, repo_url, file, mark=True)
    btn = pg.locator('#app-back button')
    assert btn.inner_text() == '‹ 푸드벨'
    assert btn.bounding_box()['height'] >= 44
    btn.click()
    pg.wait_for_url('**/app.html', timeout=10_000)


@pytest.mark.parametrize('file', BACK_PAGES)
def test_app_back_hidden_in_print(real, repo_url, file):
    """인쇄(@media print)에서는 단추가 숨는다 — 화면에서는 보이는 것과 대조."""
    pg = open_doc_page(real, repo_url, file, mark=True)
    pg.emulate_media(media='print')
    assert pg.locator('#app-back').is_hidden()
    pg.emulate_media(media='screen')
    assert pg.locator('#app-back').is_visible()


def test_app_back_not_in_photo(real, repo_url):
    """사진 저장에 안 찍힌다 — 화면이 부르는 html2canvas 로 body 전체를 찍어, 사진을 그리는 사본에 단추가 없는지 본다.
    html2canvas 는 찍을 요소와 상관없이 문서 전체를 사본으로 떠서 그리므로, data-html2canvas-ignore 가 빠지면 사본에 단추가 남는다.
    (화면의 '파일로 저장'은 로그인 + 새 서류가 있어야 눌리고, .sheet 만 찍어 body 맨 앞의 단추는 원래 범위 밖이다.)"""
    pg = open_doc_page(real, repo_url, 'sije-quote.html', mark=True)
    pg.wait_for_function("typeof html2canvas === 'function'", timeout=20_000)
    got = pg.evaluate("""() => new Promise((ok, no) => { const seen = {};
        html2canvas(document.body, { logging: false, onclone: (d) => {
            seen.back = d.getElementById('app-back') !== null; seen.sheet = d.querySelector('.sheet') !== null; } })
          .then((c) => ok({ ...seen, w: c.width, h: c.height })).catch((e) => no(String(e))); })""")
    assert got['sheet'] and got['w'] > 0 and got['h'] > 0, got   # 사본이 제대로 떠졌다 (대조)
    assert got['back'] is False, got
    assert pg.locator('#app-back').is_visible()                    # 화면에는 그대로 있다


def test_today_office_login_only_with_app_mark(real, repo_url):
    """today.html: 앱 창에서 왔을 때만 맨 아래 '사무실 로그인'(app.html?login=1). 단톡방 링크로 열면 요소가 없다."""
    plain = real(mark=False)
    plain.goto(f'{repo_url}today.html', wait_until='load')
    assert plain.locator('#office-login').count() == 0
    pg = real(mark=True)
    pg.goto(f'{repo_url}today.html', wait_until='load')
    link = pg.locator('#office-login a')
    link.wait_for(state='visible', timeout=10_000)
    assert link.inner_text() == '사무실 로그인'
    assert link.get_attribute('href') == 'app.html?login=1'
    link.click()
    pg.wait_for_url(lambda u: u.endswith('app.html?login=1'), timeout=10_000)
