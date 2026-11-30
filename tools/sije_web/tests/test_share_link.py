"""직원 게시판 관리 도구 시험 — 시험 프로젝트에서 암호를 새로 만들고 바꾼다. 끝나면 쓸 수 있는 게시판 하나를 남긴다
(다른 시험 · 화면이 config/share 의 암호를 쓴다)."""
import datetime

from tools.sije_web import fsdb, share_link


def test_new_moves_entries_and_removes_old(test_db):
    first = share_link.new_key(test_db)
    board = test_db.collection('share')
    # 통째로 덮어 칸 하나만 — 다른 일정표 시험이 시험 게시판에 남긴 칸이 섞이지 않게 (전체 시험에서 실제로 섞였다)
    board.document(first).set({'entries': {'docmove': {'date': '2026-10-22', 'label': '가짜일'}}})
    second = share_link.new_key(test_db)
    assert len(first) == 32 and len(second) == 32 and first != second
    assert share_link.current_key(test_db) == second
    assert not board.document(first).get().exists                      # 옛 링크는 더 안 열린다
    assert board.document(second).get().get('entries') == {'docmove': {'date': '2026-10-22', 'label': '가짜일'}}
    board.document(second).update({'entries': {}})                      # 다음 시험을 위해 비워 둔다


def test_new_moves_marks_and_removes_old(test_db):
    """직원 확인 기록(share/{암호}/marks)도 새 게시판으로 옮기고 옛 것은 지운다 — 옛 게시판을 지워도 그 아래 묶음은
    저장소가 같이 안 지워서, 그만둔 직원이 옛 링크로 이름 · 시각을 볼 수 있었다 (설계 2026-11-04 3-6)."""
    first = share_link.new_key(test_db)
    board = test_db.collection('share')
    board.document(first).set({'entries': {'docmark': {'date': '2026-11-06', 'names': ['가짜하나']}}})
    at = datetime.datetime(2026, 11, 5, 7, 12, tzinfo=datetime.timezone.utc)
    mark = {'sid': 'docmark', 'name': '가짜하나', 'at': at}
    board.document(first).collection('marks').document('docmark~가짜하나').set(mark)
    # 열어본 기록(share/{암호}/opens)도 같이 — 휴대폰표는 가짜 (설계 2026-11-30 6절)
    opened = {'sid': 'docmark', 'dev': 'fakeDev_0001', 'name': '가짜하나', 'at': at}
    board.document(first).collection('opens').document('docmark~fakeDev_0001').set(opened)
    second = share_link.new_key(test_db)
    try:
        assert list(board.document(first).collection('marks').list_documents()) == []   # 옛 링크로는 안 보인다
        assert board.document(second).collection('marks').document('docmark~가짜하나').get().to_dict() == mark
        assert list(board.document(first).collection('opens').list_documents()) == []
        assert board.document(second).collection('opens').document('docmark~fakeDev_0001').get().to_dict() == opened
    finally:
        board.document(second).collection('marks').document('docmark~가짜하나').delete()
        board.document(second).collection('opens').document('docmark~fakeDev_0001').delete()
        board.document(first).collection('opens').document('docmark~fakeDev_0001').delete()   # 고치기 전 코드면 옛 게시판에 남는다
        board.document(second).update({'entries': {}})                  # 다음 시험을 위해 비워 둔다


def test_show_without_board_prints_on_korean_console(monkeypatch):
    """게시판이 아직 없을 때의 안내 — 윈도우 한글 창(cp949)에서 못 찍는 글자(—)가 있으면 도구가 멈췄다 (10-21 실제)."""
    import io
    import sys
    monkeypatch.setattr(share_link.fsdb, 'open_db', lambda key: None)
    monkeypatch.setattr(share_link, 'current_key', lambda db: None)
    raw = io.BytesIO()
    monkeypatch.setattr(sys, 'stdout', io.TextIOWrapper(raw, encoding='cp949'))
    share_link.main(['show', '--key', 'x'])
    sys.stdout.flush()
    assert raw.getvalue().decode('cp949').strip() == '아직 없음 - new 로 만드세요'


def test_show_prints_link(test_db, capsys):
    key = share_link.current_key(test_db) or share_link.new_key(test_db)
    share_link.main(['show', '--key', str(fsdb.KEY_TEST)])
    assert capsys.readouterr().out.strip() == 'https://foodbell.kr/today.html#' + key
