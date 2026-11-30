"""보안 규칙 시험 — 시험 프로젝트에 실제 요청(Firestore REST + ID 토큰)을 보내 허락 · 거부를 본다."""
import uuid
from datetime import datetime, timezone
from urllib.parse import quote

import pytest
import requests
from firebase_admin import firestore

from conftest import fake_event as make_fake_event
from tools.sije_web.staff_sheets import staff_view

ALLOWED = 'rules-allowed@example.com'
DENIED = 'rules-denied@example.com'


@pytest.fixture
def base(test_db):
    return f'https://firestore.googleapis.com/v1/projects/{test_db.project}/databases/(default)/documents'


def _fake(test_db, collection, data):
    doc_id = 'rules-' + uuid.uuid4().hex[:8]
    ref = test_db.collection(collection).document(doc_id)
    ref.set(data)
    return doc_id, ref


@pytest.fixture
def fake_event(test_db):
    doc_id, ref = _fake(test_db, 'events', {'status': '확정', 'place': '가짜동 1-1', 'memo': ''})
    yield doc_id
    ref.delete()


@pytest.fixture
def fake_template(test_db):
    doc_id, ref = _fake(test_db, 'templates', {'name': '가짜상', 'items': {}})
    yield doc_id
    ref.delete()


def call(method, url, token=None, **kw):
    headers = {'Authorization': f'Bearer {token}'} if token else {}
    return requests.request(method, url, headers=headers, timeout=30, **kw)


def patch(base, path, token, field, value):
    """칸 하나만 고친다 (updateMask) — 화면이 하는 칸 단위 저장과 같다."""
    return call('PATCH', f'{base}/{path}', token, params={'updateMask.fieldPaths': field},
                json={'fields': {field: {'stringValue': value}}})


def test_allowed_can_read_and_update_event(base, fake_event, id_token):
    token = id_token(ALLOWED, allowed=True)
    assert call('GET', f'{base}/events/{fake_event}', token).status_code == 200
    assert patch(base, f'events/{fake_event}', token, 'memo', '고친 메모').status_code == 200


def test_denied_user_gets_403_on_read(base, fake_event, id_token):
    token = id_token(DENIED, allowed=False)
    assert call('GET', f'{base}/events/{fake_event}', token).status_code == 403
    assert patch(base, f'events/{fake_event}', token, 'memo', '몰래').status_code == 403


def test_signed_out_gets_403(base, fake_event):
    assert call('GET', f'{base}/events/{fake_event}').status_code == 403


def test_allowed_cannot_delete_event(base, fake_event, id_token):
    token = id_token(ALLOWED, allowed=True)
    assert call('GET', f'{base}/events/{fake_event}', token).status_code == 200  # 읽기는 되는 사람인데
    assert call('DELETE', f'{base}/events/{fake_event}', token).status_code == 403


def test_status_must_be_one_of_three(base, fake_event, id_token):
    token = id_token(ALLOWED, allowed=True)
    assert patch(base, f'events/{fake_event}', token, 'status', '미확정').status_code == 200  # 세 가지 중 하나는 되고
    assert patch(base, f'events/{fake_event}', token, 'status', '취소').status_code == 403


def test_templates_read_only_for_allowed(base, fake_template, id_token):
    token = id_token(ALLOWED, allowed=True)
    assert call('GET', f'{base}/templates/{fake_template}', token).status_code == 200
    assert patch(base, f'templates/{fake_template}', token, 'name', '바꿈').status_code == 403


def test_allow_collection_unreadable(base, id_token):
    """남의 허락 문서는 못 읽는다 (자기 것은 읽힌다 — 아래 test_own_allow_and_viewer_doc_readable_others_not)."""
    id_token(DENIED, allowed=False)
    token = id_token(ALLOWED, allowed=True)
    assert call('GET', f'{base}/allow/{ALLOWED}', token).status_code == 200      # 자기 것은 되고
    assert call('GET', f'{base}/allow/{DENIED}', token).status_code in (403,)     # 남의 것은 막힘


# ---------- 2단계: 서류 5종 (docs) ----------

@pytest.fixture
def doc_id(test_db):
    """시험이 만들 서류 id — 끝나면 관리자 열쇠로 지운다."""
    doc_id = 'rules-doc-' + uuid.uuid4().hex[:8]
    yield doc_id
    test_db.collection('docs').document(doc_id).delete()


def put_doc(base, doc_id, token, kind='sije-quote', html='<p>○○ 김씨 문중 종친회</p>'):
    """서류 한 장을 통째로 쓴다 (없으면 만들기, 있으면 고치기) — 화면의 createDoc 과 같은 칸."""
    return call('PATCH', f'{base}/docs/{doc_id}', token, json={'fields': {
        'kind': {'stringValue': kind}, 'html': {'stringValue': html},
        'label': {'stringValue': '○○ 김씨 문중 종친회'}, 'issue': {'stringValue': '2026년 10월 17일'},
        'total': {'stringValue': ''}}})


def test_docs_allowed_can_create_read_update_delete(base, doc_id, id_token):
    token = id_token(ALLOWED, allowed=True)
    assert put_doc(base, doc_id, token).status_code == 200
    assert call('GET', f'{base}/docs/{doc_id}', token).status_code == 200
    assert patch(base, f'docs/{doc_id}', token, 'html', '<p>고친 견적서</p>').status_code == 200
    assert call('DELETE', f'{base}/docs/{doc_id}', token).status_code == 200
    assert call('GET', f'{base}/docs/{doc_id}', token).status_code == 404


def test_docs_denied_cannot_read_or_create(base, doc_id, id_token):
    allowed = id_token(ALLOWED, allowed=True)
    assert put_doc(base, doc_id, allowed).status_code == 200            # 서류는 있고
    assert call('GET', f'{base}/docs/{doc_id}', allowed).status_code == 200  # 허락된 사람은 읽는다
    denied = id_token(DENIED, allowed=False)
    assert call('GET', f'{base}/docs/{doc_id}', denied).status_code == 403
    assert put_doc(base, doc_id + '-x', denied).status_code == 403
    assert call('DELETE', f'{base}/docs/{doc_id}', denied).status_code == 403
    assert call('GET', f'{base}/docs/{doc_id}').status_code == 403        # 로그인 안 함


def test_docs_unknown_kind_rejected(base, doc_id, id_token):
    token = id_token(ALLOWED, allowed=True)
    assert put_doc(base, doc_id, token, kind='other').status_code == 403
    assert put_doc(base, doc_id, token, kind='staff-pay').status_code == 200  # 다섯 가지 중 하나는 된다


def test_docs_html_too_long_rejected(base, doc_id, id_token):
    token = id_token(ALLOWED, allowed=True)
    assert put_doc(base, doc_id, token, html='a' * 300_000).status_code == 403
    assert put_doc(base, doc_id, token, html='a' * 299_999).status_code == 200


def test_docs_update_to_unknown_kind_rejected(base, doc_id, id_token):
    token = id_token(ALLOWED, allowed=True)
    assert put_doc(base, doc_id, token).status_code == 200
    assert patch(base, f'docs/{doc_id}', token, 'kind', 'other').status_code == 403


# ---------- 일일 일정표 · 직원 보기 명단 (viewers) ----------

VIEWER = 'rules-viewer@example.com'


def test_docs_daily_schedule_kind_allowed(base, doc_id, id_token):
    token = id_token(ALLOWED, allowed=True)
    assert put_doc(base, doc_id, token, kind='daily-schedule').status_code == 200


def test_viewer_reads_daily_schedule_only(base, doc_id, id_token):
    owner = id_token(ALLOWED, allowed=True)
    assert put_doc(base, doc_id, owner, kind='daily-schedule').status_code == 200
    assert put_doc(base, doc_id + '-pay', owner, kind='staff-pay').status_code == 200
    viewer = id_token(VIEWER, allowed=False, viewer=True)
    try:
        assert call('GET', f'{base}/docs/{doc_id}', viewer).status_code == 200          # 일정표는 읽고
        assert call('GET', f'{base}/docs/{doc_id}-pay', viewer).status_code == 403      # 다른 서류는 막힘
    finally:
        call('DELETE', f'{base}/docs/{doc_id}-pay', owner)


def test_viewer_cannot_write_or_delete(base, doc_id, id_token):
    owner = id_token(ALLOWED, allowed=True)
    assert put_doc(base, doc_id, owner, kind='daily-schedule').status_code == 200
    viewer = id_token(VIEWER, allowed=False, viewer=True)
    assert call('GET', f'{base}/docs/{doc_id}', viewer).status_code == 200              # 읽기는 되는 사람인데
    assert patch(base, f'docs/{doc_id}', viewer, 'html', '<p>몰래 고침</p>').status_code == 403
    assert put_doc(base, doc_id + '-new', viewer, kind='daily-schedule').status_code == 403
    assert call('DELETE', f'{base}/docs/{doc_id}', viewer).status_code == 403
    assert patch(base, f'docs/{doc_id}', owner, 'html', '<p>사장님 고침</p>').status_code == 200   # 주인은 된다


def test_own_allow_and_viewer_doc_readable_others_not(base, id_token):
    """화면이 '나는 보기 전용인가'를 알도록 자기 allow · viewers 문서만 읽힌다."""
    owner = id_token(ALLOWED, allowed=True)
    viewer = id_token(VIEWER, allowed=False, viewer=True)
    assert call('GET', f'{base}/viewers/{VIEWER}', viewer).status_code == 200
    assert call('GET', f'{base}/allow/{ALLOWED}', owner).status_code == 200
    assert call('GET', f'{base}/allow/{ALLOWED}', viewer).status_code == 403
    assert call('GET', f'{base}/viewers/{VIEWER}', owner).status_code == 403


# ---------- 직원 게시판 (today.html — 로그인 없이 암호로 읽는 한 장) ----------

def marks_of(test_db, key):
    """그 게시판의 확인 기록 전부(관리자 열쇠) — {문서 이름: 칸}."""
    return {s.id: s.to_dict() for s in test_db.collection('share').document(key).collection('marks').stream()}


def drop_marks(test_db, key):
    """그 게시판의 확인 기록 · 열어본 기록을 관리자 열쇠로 지운다 — 저장소는 게시판을 지워도 아래 묶음(marks · opens)을 같이 지우지 않는다."""
    for col in ('marks', 'opens'):
        for s in test_db.collection('share').document(key).collection(col).stream():
            s.reference.delete()


@pytest.fixture
def board(test_db):
    """시험용 게시판 한 장 — 이름(암호)은 시험마다 새로, 끝나면 확인 기록(marks) · 열어본 기록(opens)까지 지운다."""
    key = 'rules-' + uuid.uuid4().hex[:8]
    ref = test_db.collection('share').document(key)
    ref.set({'entries': {}})
    yield key
    drop_marks(test_db, key)
    ref.delete()


@pytest.fixture
def share_config(test_db):
    """config/share 가 있게 — 이미 있으면 그대로 두고(다른 시험이 그 암호를 쓴다), 없을 때만 만들었다 지운다."""
    ref = test_db.collection('config').document('share')
    made = not ref.get().exists
    if made:
        ref.set({'key': 'rules-config'})
    yield
    if made:
        ref.delete()


def patch_entries(base, path, token, day='2026-10-22'):
    """게시판의 entries 칸을 고친다 — 화면이 일정표 한 장을 올리는 것과 같은 칸."""
    entry = {'mapValue': {'fields': {'date': {'stringValue': day}}}}
    return call('PATCH', f'{base}/{path}', token, params={'updateMask.fieldPaths': 'entries'},
                json={'fields': {'entries': {'mapValue': {'fields': {'docrules': entry}}}}})


def test_share_board_readable_without_login_not_writable(base, board, id_token):
    assert call('GET', f'{base}/share/{board}').status_code == 200            # 로그인 없이 읽기는 되는데
    assert patch_entries(base, f'share/{board}', None).status_code == 403     # 같은 사람이 쓰기는 막힌다
    owner = id_token(ALLOWED, allowed=True)
    assert patch_entries(base, f'share/{board}', owner).status_code == 200    # 사장님은 된다 (대조)


def test_share_board_list_denied(base, board, id_token):
    assert call('GET', f'{base}/share/{board}').status_code == 200            # 이름을 알면 되는 사람이
    assert call('GET', f'{base}/share').status_code == 403                    # 목록은 못 본다
    assert call('GET', f'{base}/share', id_token(ALLOWED, allowed=True)).status_code == 403


def test_share_config_only_for_owner(base, share_config, id_token):
    assert call('GET', f'{base}/config/share').status_code == 403
    assert call('GET', f'{base}/config/share', id_token(DENIED, allowed=False)).status_code == 403
    assert call('GET', f'{base}/config/share', id_token(ALLOWED, allowed=True)).status_code == 200


@pytest.fixture
def staff_sheet(test_db):
    """시험용 담당자 내역서 한 장 — 이름(암호)은 시험마다 새로, 끝나면 지운다."""
    key = 'rules-' + uuid.uuid4().hex[:8]
    ref = test_db.collection('staffSheets').document(key)
    ref.set(staff_view(make_fake_event()))
    yield key
    ref.delete()


def test_staff_sheet_readable_without_login_not_listable_not_writable(base, staff_sheet, id_token):
    assert call('GET', f'{base}/staffSheets/{staff_sheet}').status_code == 200   # 이름을 알면 로그인 없이 읽고
    assert call('GET', f'{base}/staffSheets').status_code == 403                # 목록은 못 보고
    owner = id_token(ALLOWED, allowed=True)
    assert patch(base, f'staffSheets/{staff_sheet}', owner, 'memo', '몰래').status_code == 403  # 사장님 토큰도 쓰기는 막힌다


def test_share_update_only_entries(base, board, id_token):
    owner = id_token(ALLOWED, allowed=True)
    assert patch(base, f'share/{board}', owner, 'x', '몰래').status_code == 403   # entries 아닌 칸은 막히고
    assert patch_entries(base, f'share/{board}', owner).status_code == 200       # entries 는 된다 (대조)


# ---------- 직원 확인 기록 (share/{key}/marks — today.html 이름 단추, 설계 2026-11-04 3-6 · 5절) ----------

SID = 'docrules'
NAMES = ['가짜갑', '가짜을']   # 가짜 담당 이름


@pytest.fixture
def mark_board(test_db, board):
    """담당 이름 목록(names)이 있는 일정표 한 칸을 올린 시험용 게시판 — 정리는 board 가 한다(marks 포함)."""
    test_db.collection('share').document(board).set({'entries': {SID: {'date': '2026-10-22', 'names': NAMES}}})
    return board


def put_mark(base, key, sid, name, token=None, *, doc=None, extra=None, phone_time=False):
    """확인 기록 한 장을 쓴다 (documents:commit) — 화면의 confirmMark 와 같은 모양: 문서 이름 sid~name, 칸 sid · name · at.
    at 은 서버 시각(updateTransforms REQUEST_TIME). doc · extra · phone_time 은 막혀야 하는 모양을 만들 때만 준다."""
    doc = doc or f'{sid}~{name}'
    fields = {'sid': {'stringValue': sid}, 'name': {'stringValue': name}, **(extra or {})}
    path = base.split('/v1/', 1)[1]   # projects/…/databases/(default)/documents
    write = {'update': {'name': f'{path}/share/{key}/marks/{doc}', 'fields': fields}}
    if phone_time:
        fields['at'] = {'timestampValue': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')}
    else:
        write['updateTransforms'] = [{'fieldPath': 'at', 'setToServerValue': 'REQUEST_TIME'}]
    return call('POST', f'{base}:commit', token, json={'writes': [write]})


def mark_url(base, key, doc):
    return f'{base}/share/{key}/marks/{quote(doc)}'


def test_mark_signed_out_listed_name_server_time(base, mark_board, test_db):
    r = put_mark(base, mark_board, SID, NAMES[0])
    assert r.status_code == 200, r.text
    saved = marks_of(test_db, mark_board)
    assert list(saved) == [f'{SID}~{NAMES[0]}']
    assert set(saved[f'{SID}~{NAMES[0]}']) == {'sid', 'name', 'at'}


def test_mark_rewrite_same_doc_allowed(base, mark_board, test_db):
    """'다시 확인' 단추 — 같은 문서를 서버 시각으로 다시 쓴다 (update)."""
    doc = f'{SID}~{NAMES[1]}'
    assert put_mark(base, mark_board, SID, NAMES[1]).status_code == 200
    first = marks_of(test_db, mark_board)[doc]['at']
    r = put_mark(base, mark_board, SID, NAMES[1])
    assert r.status_code == 200, r.text
    assert marks_of(test_db, mark_board)[doc]['at'] >= first


DENIED_MARKS = {
    '목록에 없는 이름': dict(name='가짜병'),
    '다른 칸이 더 있음': dict(extra={'memo': {'stringValue': '몰래'}}),
    '휴대폰 시각': dict(phone_time=True),
    '문서 이름과 칸 다름': dict(name=NAMES[1], doc=f'{SID}~{NAMES[0]}'),
    '없는 게시판': dict(no_board=True),
    '다른 일정표 id': dict(sid='docother'),
}


@pytest.mark.parametrize('case', list(DENIED_MARKS))
def test_mark_denied_signed_out(base, mark_board, test_db, case):
    kw = dict(DENIED_MARKS[case])
    key = 'rules-' + uuid.uuid4().hex[:8] if kw.pop('no_board', False) else mark_board
    try:
        r = put_mark(base, key, kw.pop('sid', SID), kw.pop('name', NAMES[0]), **kw)
        assert r.status_code == 403, r.text
        assert marks_of(test_db, key) == {}
    finally:
        if key != mark_board:   # 없는 게시판 — 혹시 써졌으면 지운다 (board 고정물이 모르는 이름)
            drop_marks(test_db, key)


def test_mark_delete_only_owner(base, mark_board, test_db, id_token):
    doc = f'{SID}~{NAMES[0]}'
    assert put_mark(base, mark_board, SID, NAMES[0]).status_code == 200
    assert call('DELETE', mark_url(base, mark_board, doc)).status_code == 403          # 로그인 없으면 막히고
    assert doc in marks_of(test_db, mark_board)
    r = call('DELETE', mark_url(base, mark_board, doc), id_token(ALLOWED, allowed=True))
    assert r.status_code == 200, r.text                                                # 사장님은 된다
    assert marks_of(test_db, mark_board) == {}


def test_marks_readable_without_login(base, mark_board, test_db):
    doc = f'{SID}~{NAMES[0]}'
    test_db.collection('share').document(mark_board).collection('marks').document(doc).set(
        {'sid': SID, 'name': NAMES[0], 'at': firestore.SERVER_TIMESTAMP})
    listed = call('GET', f'{base}/share/{mark_board}/marks')
    assert listed.status_code == 200, listed.text                                      # 목록도 되고
    assert [d['name'].rsplit('/', 1)[1] for d in listed.json().get('documents', [])] == [doc]
    assert call('GET', mark_url(base, mark_board, doc)).status_code == 200            # 한 장도 된다


# ---------- 직원 열어본 기록 (share/{key}/opens — today.html 이 일정표를 띄울 때, 설계 2026-11-30 5절) ----------

DEV = 'devTest1234'   # 가짜 휴대폰표 — 영문 · 숫자 · _ - 8~40자


def opens_of(test_db, key):
    """그 게시판의 열어본 기록 전부(관리자 열쇠) — {문서 이름: 칸}."""
    return {s.id: s.to_dict() for s in test_db.collection('share').document(key).collection('opens').stream()}


def put_open(base, key, sid, dev, name, token=None, *, doc=None, extra=None, phone_time=False):
    """열어본 기록 한 장을 쓴다 — 화면의 markOpen 과 같은 모양: 문서 이름 sid~dev, 칸 sid · dev · name · at(서버 시각)."""
    doc = doc or f'{sid}~{dev}'
    fields = {'sid': {'stringValue': sid}, 'dev': {'stringValue': dev}, 'name': {'stringValue': name}, **(extra or {})}
    path = base.split('/v1/', 1)[1]
    write = {'update': {'name': f'{path}/share/{key}/opens/{doc}', 'fields': fields}}
    if phone_time:
        fields['at'] = {'timestampValue': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')}
    else:
        write['updateTransforms'] = [{'fieldPath': 'at', 'setToServerValue': 'REQUEST_TIME'}]
    return call('POST', f'{base}:commit', token, json={'writes': [write]})


def open_url(base, key, doc):
    return f'{base}/share/{key}/opens/{quote(doc)}'


@pytest.mark.parametrize('name', ['', NAMES[0]])
def test_open_signed_out_blank_or_listed_name(base, mark_board, test_db, name):
    r = put_open(base, mark_board, SID, DEV, name)
    assert r.status_code == 200, r.text
    saved = opens_of(test_db, mark_board)
    assert list(saved) == [f'{SID}~{DEV}']
    assert set(saved[f'{SID}~{DEV}']) == {'sid', 'dev', 'name', 'at'} and saved[f'{SID}~{DEV}']['name'] == name


def test_open_rewrite_same_doc_allowed(base, mark_board, test_db):
    """다시 볼 때 · 이름 단추를 누른 뒤 — 같은 문서를 서버 시각 · 이름으로 덮어쓴다 (update)."""
    doc = f'{SID}~{DEV}'
    assert put_open(base, mark_board, SID, DEV, '').status_code == 200
    first = opens_of(test_db, mark_board)[doc]['at']
    r = put_open(base, mark_board, SID, DEV, NAMES[1])
    assert r.status_code == 200, r.text
    saved = opens_of(test_db, mark_board)[doc]
    assert saved['name'] == NAMES[1] and saved['at'] >= first


DENIED_OPENS = {
    '목록에 없는 이름': dict(name='가짜병'),
    '다른 칸이 더 있음': dict(extra={'memo': {'stringValue': '몰래'}}),
    '휴대폰 시각': dict(phone_time=True),
    '문서 이름과 칸 다름': dict(doc=f'{SID}~devOther9999'),
    '없는 게시판': dict(no_board=True),
    '게시판에 없는 일정표': dict(sid='docother'),
    '휴대폰표 모양 틀림': dict(dev='짧음'),
}


@pytest.mark.parametrize('case', list(DENIED_OPENS))
def test_open_denied_signed_out(base, mark_board, test_db, case):
    kw = dict(DENIED_OPENS[case])
    key = 'rules-' + uuid.uuid4().hex[:8] if kw.pop('no_board', False) else mark_board
    try:
        r = put_open(base, key, kw.pop('sid', SID), kw.pop('dev', DEV), kw.pop('name', ''), **kw)
        assert r.status_code == 403, r.text
        assert opens_of(test_db, key) == {}
    finally:
        if key != mark_board:
            drop_marks(test_db, key)


def test_open_read_and_delete_only_owner(base, mark_board, test_db, id_token):
    doc = f'{SID}~{DEV}'
    assert put_open(base, mark_board, SID, DEV, '').status_code == 200
    assert call('GET', f'{base}/share/{mark_board}/opens').status_code == 403          # 로그인 없으면 목록도
    assert call('GET', open_url(base, mark_board, doc)).status_code == 403             # 한 장도 막히고
    assert call('DELETE', open_url(base, mark_board, doc)).status_code == 403          # 지우기도 막힌다
    owner = id_token(ALLOWED, allowed=True)
    listed = call('GET', f'{base}/share/{mark_board}/opens', owner)
    assert listed.status_code == 200, listed.text                                      # 사장님은 읽고 (대조)
    assert [d['name'].rsplit('/', 1)[1] for d in listed.json().get('documents', [])] == [doc]
    r = call('DELETE', open_url(base, mark_board, doc), owner)
    assert r.status_code == 200, r.text                                                # 지운다
    assert opens_of(test_db, mark_board) == {}
