"""이 PC 점검(PC점검.py) 의 작은 판정 함수 시험 — 이 저장소의 시험이 모두 여기 있어 같이 둔다 (2026-11-05).
실제 저장소 · 파일은 건드리지 않는다. 함수에 git 이 내는 글을 그대로 넣어 본다.
- 저장소 줄(기록장 #103): vibe-study 의 안 올린 변경이 대화가 쓴 기록뿐이면 '정상', 다른 파일이 하나라도 섞이면 '확인'.
- MCP 이름(기록장 #81 · #82): 이름 안의 ':'(plugin:…)를 첫 ':' 에서 자르지 않는다."""
import datetime
import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location('pc_check', REPO / 'PC점검.py')
pc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pc)

# 2026-11-05 사무실 PC, 이 대화 중 vibe-study 에서 실제로 나온 git status --porcelain (core.quotepath=false)
NOW = (' M handoff/진행중.md\n'
       ' M skill-observations/activation-tiers.txt\n'
       ' M skill-updates/PENDING.md\n'
       '?? handoff/2026-11-05-기록장정리.md\n'
       '?? skill-updates/2026-11-05/\n')
# 기록장 #103 의 노트북 경우 (2026-10-31): 시작 점검이 쓴 한 줄뿐
LAPTOP = ' M skill-observations/checkpoints.log\n'


def own(out):
    return pc.session_writes_only(pc.porcelain_paths(out))


def test_paths_from_porcelain():
    assert pc.porcelain_paths(NOW) == ['handoff/진행중.md', 'skill-observations/activation-tiers.txt', 'skill-updates/PENDING.md',
                                       'handoff/2026-11-05-기록장정리.md', 'skill-updates/2026-11-05/']
    assert pc.porcelain_paths('?? "handoff/a b.md"\n') == ['handoff/a b.md']
    assert pc.porcelain_paths('R  tools/x.sh -> handoff/x.sh\n') == ['tools/x.sh', 'handoff/x.sh']


def test_session_writes_only_is_ok():   # 양성 — 이 대화가 쓴 것만
    assert own(NOW)
    assert own(LAPTOP)
    assert own(' M skill-observations/observation-log/0110-x.md\n')


def test_other_tracked_file_stays_check():   # 음성 — 다른 파일이 하나라도 섞이면 '확인'
    assert not own(NOW + ' M tools/pc-sync.sh\n')
    assert not own(LAPTOP + ' M 작업원칙.md\n')
    assert not own(' M tools/claude-global/CLAUDE.md\n')
    assert not own(' M tools/handoff/x.md\n')                    # handoff/ 가 맨 앞이 아니면 아님
    assert not own('?? skill-observations-old/x.md\n')           # 이름만 비슷한 폴더
    assert not own('R  skill-updates/a.md -> tools/a.md\n')      # 이름 바꿈의 뒤쪽이 밖이면 아님
    assert not own('')                                           # 변경 없음은 이 함수가 판정하지 않는다


# 2026-11-05 사무실 PC 에서 실제로 나온 claude mcp list 줄 (확장 2.1.314)
MCP_LINES = [
    'claude.ai Google Drive: https://drivemcp.googleapis.com/mcp/v1 - √ Connected',
    'plugin:episodic-memory:episodic-memory: node C:/Users/USER/.claude/plugins/cache/superpowers-marketplace/episodic-memory/1.6.0/cli/mcp-server-wrapper.js - √ Connected',
    'context7: https://mcp.context7.com/mcp (HTTP) - √ Connected',
    r'excel: C:\Users\USER\AppData\Local\mcp-servers\excel\Scripts\python.exe -m excel_mcp stdio - √ Connected',
]


def test_mcp_name_keeps_colons_in_name():
    assert [pc.mcp_name(l) for l in MCP_LINES] == ['claude.ai Google Drive', 'plugin:episodic-memory:episodic-memory', 'context7', 'excel']
    assert MCP_LINES[1].split(':')[0] == 'plugin'   # 대조 — 옛 자르기는 'plugin' 만 남겼다


# 기록장 #131 (2026-11-22): agent.log 오류는 줄 앞 시각으로 최근 24시간만 본다 — '마지막 500줄' 은 하루 몇 줄 쌓이는 기록이라
# 일주일 지난 11-14 오류를 계속 '확인' 으로 띄웠다. 한 차례가 1시간에 3번 넘게 실패하면 '문제'(11-13 은 5분마다 실패했다).
NOW_T = datetime.datetime(2026, 11, 22, 4, 22)
LOG = [   # 2026-11-22 사무실 PC agent.log 에서 실제로 있던 줄 모양
    '2026-11-14 19:43:57,228 ERROR 담당자 내역서 차례 실패 (다음 차례에 다시)',
    'Traceback (most recent call last):',
    '2026-11-18 05:02:06,496 ERROR 시제행사 내역서 폴더가 없습니다: C:\\Users\\USER\\AppData\\Local\\Temp\\pytest-of-USER\\pytest-177\\x — --work-root 로 알려 주세요',
    '2026-11-21 21:25:26,884 INFO 시작 (열쇠 sije-admin.json, 300초마다)',
]


def test_old_agent_error_is_not_flagged():
    assert pc.agent_log_row(LOG, NOW_T)[0] == '정상'


def test_recent_agent_error_is_check():
    state, detail = pc.agent_log_row(LOG + ['2026-11-22 01:00:00,000 ERROR 옵시디언 차례 실패 (다음 차례에 다시)'], NOW_T)
    assert state == '확인' and '옵시디언 차례 실패' in detail


def test_recent_pytest_noise_is_not_flagged():
    assert pc.agent_log_row(LOG + [LOG[2].replace('2026-11-18 05:02', '2026-11-22 04:02')], NOW_T)[0] == '정상'


def test_step_failing_every_cycle_is_problem():
    burst = [f'2026-11-22 {h:02d}:{m:02d}:00,000 ERROR 담당자 내역서 차례 실패 (다음 차례에 다시)'
             for h in (3, 4) for m in range(0, 60, 5) if (3, 25) <= (h, m) <= (4, 20)]
    state, detail = pc.agent_log_row(LOG + burst, NOW_T)
    assert state == '문제' and '담당자 내역서 차례 실패' in detail and '12번' in detail


def test_put_aside_warning_is_check():
    line = '2026-11-22 04:00:00,000 WARNING 기록 파일이 망가져 옆으로 치우고 다시 시작합니다: a.json → a.json.broken-20261122-040000'
    state, detail = pc.agent_log_row(LOG + [line], NOW_T)
    assert state == '확인' and '망가져' in detail


# 기록장 #131 (2026-11-22): 강제 종료(정전 · 전원 단추) 뒤에는 기록 파일이 0 으로 찰 수 있다(11-13) — 7일 안의 것을 한 줄로.
def test_no_shutdown_is_ok():
    assert pc.shutdown_row({'ev': []}, [])[0] == '정상'


def test_shutdown_with_button_is_check_and_names_time():
    got = {'ev': [{'t': '2026-11-21T21:24:39.1234567+09:00', 'button': True}]}
    state, detail = pc.shutdown_row(got, [('state-sije-admin-staff.json', True)])
    assert state == '확인' and '11-21 21:24' in detail and '전원 단추' in detail and '모두 읽힘' in detail


def test_broken_state_file_is_problem():
    state, detail = pc.shutdown_row({'ev': []}, [('state-sije-admin-staff.json', False), ('state-sije-admin.json', True)])
    assert state == '문제' and 'state-sije-admin-staff.json' in detail


def test_shutdown_measure_failure_is_not_ok():   # 측정 실패는 '정상' 이 아니다
    assert pc.shutdown_row({'err': '읽기 거부'}, [])[0] == '확인'
    assert pc.shutdown_row(None, [])[0] == '확인'


# 기록장 #120: 규칙이 다르면 어느 쪽이 움직였는지 — 저장본이 앞선 것(올리기 기다림)과 바깥(콘솔)에서 고친 것은 반대 상황이다.
OLD_RULES = 'rules_version = "2";\nservice cloud.firestore {\n  match /a { allow read: if true; }\n}\n'
NEW_RULES = OLD_RULES.replace('}\n}', '}\n  match /b { allow read: if true; }\n}')
HIST = [('bbbbbbb', '2026-11-04', NEW_RULES), ('aaaaaaa', '2026-10-27', OLD_RULES)]


def test_rules_same_is_ok():
    assert pc.rules_verdict(NEW_RULES.replace('\n', '\r\n'), NEW_RULES, HIST)[0] == '정상'


def test_rules_live_is_older_revision_is_check():
    state, detail = pc.rules_verdict(OLD_RULES, NEW_RULES, HIST)
    assert state == '확인' and 'aaaaaaa' in detail and '+1' in detail and '올리기 기다림' in detail


def test_rules_edited_outside_repo():
    edited = OLD_RULES + '// 콘솔에서 고침\n'
    assert pc.rules_verdict(edited, NEW_RULES, HIST)[0] == '문제'
    assert pc.rules_verdict(edited, NEW_RULES, HIST, outside='확인')[0] == '확인'   # 시험 프로젝트는 '확인'(예전 그대로)


# 기록장 #172 (2026-12-02 사무실): 휴대폰용 PDF 132 중 126 이 사흘째 없었는데 '확인 · 방금 고쳤으면 5분 뒤 다시' 였다.
def test_many_old_missing_pdfs_is_problem_without_wait_hint():
    state, detail = pc.pdf_row(132, 6, 126, 126, 0)
    assert state == '문제' and '5분' not in detail and '126' in detail


def test_few_or_recent_missing_pdfs_stay_check():   # 대조 — 방금 고친 것(인쇄 묶음 44개 옮기기 포함)은 기다릴 일
    assert pc.pdf_row(132, 131, 1, 0, 0)[0] == '확인' and '5분' in pc.pdf_row(132, 131, 1, 0, 0)[1]
    assert pc.pdf_row(132, 88, 44, 0, 0)[0] == '확인'
    assert pc.pdf_row(132, 132, 0, 0, 0) == ('정상', '행사 132 · PDF 132')


# 기록장 #175 (2026-12-04 노트북): behind 1 인 PC 에서 '서버 = 저장본 — 다름: privacy.html, sije-list.html' 이 '문제' 였다.
def test_server_same_as_github_while_pc_behind_is_check():
    state, detail = pc.server_row([], 99999, 1)
    assert state == '확인' and '아직 안 받음' in detail


def test_server_differs_from_github_is_still_problem():   # 대조 — 깃허브 최신과도 다르면 그대로 '문제'
    assert pc.server_row(['privacy.html'], 99999, 1)[0] == '문제'
    assert pc.server_row(['privacy.html'], 99999, 0)[0] == '문제'
    assert pc.server_row(['privacy.html'], 60, 1)[0] == '확인'
    assert pc.server_row([], 99999, 0) == ('정상', '모두 같음')


# 기록장 #175: 플러그인 '이상' 이 이름만 보여 줘서 손으로 plugin list 를 다시 돌려야 했다 — 그때 나온 모양 그대로.
PLUGINS = ('Installed plugins:\n\n'
           '  ❯ superpowers@anthropic-plugin-directory\n    Version: 5.0.7\n    Scope: project\n'
           '    Status: ✘ failed to load\n    Error: Marketplace anthropic-plugin-directory not found\n\n'
           '  ❯ episodic-memory@superpowers-marketplace\n    Version: 1.6.0\n    Scope: user\n    Status: ✔ enabled\n\n'
           '  ❯ park-skills@synced\n    Version: 1.0.0\n    Status: loaded\n')


def test_plugin_blocks_keep_error_text():
    got = pc.plugin_blocks(PLUGINS)
    assert got[0] == ('superpowers@anthropic-plugin-directory', '✘ failed to load', 'Marketplace anthropic-plugin-directory not found')
    assert [n for n, _, e in got if e] == ['superpowers@anthropic-plugin-directory']   # 대조 — 멀쩡한 것은 오류 글이 없다
    assert got[2] == ('park-skills@synced', 'loaded', '')


# 기록장 #203 (2026-12-13 사무실): 파워셸에서 부르면 같은 판(2.1.346)이 '❯' 대신 '>' · '√' · '×' 로 찍는다 — 옛 코드는 0개를 '정상' 으로 냈다
PLUGINS_PS = ('Installed plugins:\n\n'
              '  > blender-skills@blender-skills\n    Version: 1.0.0\n    Scope: user\n    Status: √ enabled\n\n'
              '  > cli-anything@cli-anything\n    Version: 0.1.0\n    Scope: user\n    Status: × disabled\n')


def test_plugin_blocks_read_powershell_marker():
    got = pc.plugin_blocks(PLUGINS_PS)
    assert got == [('blender-skills@blender-skills', '√ enabled', ''), ('cli-anything@cli-anything', '× disabled', '')]
    assert len(got) == PLUGINS_PS.count('Status:') == PLUGINS.count('Status:') - 1   # 읽은 수 = 따로 센 수 (점검의 '못 읽음' 기준)


def test_plugin_blocks_ignore_arrow_inside_text():   # 대조 — 줄 가운데의 '>' 는 새 플러그인이 아니다
    got = pc.plugin_blocks(PLUGINS_PS.replace('Scope: user', 'Scope: a > b', 1))
    assert [n for n, _, _ in got] == ['blender-skills@blender-skills', 'cli-anything@cli-anything']


# 기록장 #175 (2.1.337 부터): 믿는 폴더가 아니면 로컬 MCP 를 'Not checked' 로 — 대화에서는 다 쓰이고 있었다.
MCP_NOW = MCP_LINES[:3] + [
    'playwright: npx @playwright/mcp@latest - Not checked (folder not trusted; run claude here)',
    'excel: C:\\x\\python.exe -m excel_mcp stdio - Not checked (folder not trusted; run claude here)',
    'claude.ai Notion: https://mcp.notion.com/mcp - ! Needs authentication']


def test_mcp_not_checked_is_counted_apart_with_reason():
    state, detail, bad = pc.mcp_row(MCP_NOW)
    assert bad == ['claude.ai Notion'] and state == '확인'               # 진짜 안 되는 것만 '안 됨'
    assert '3/6 연결' in detail and '안 잼 2개: playwright, excel' in detail and 'folder not trusted' in detail
    assert 'playwright' not in detail.split('안 잼')[0]


def test_mcp_all_connected_is_ok():   # 대조
    assert pc.mcp_row(MCP_LINES) == ('정상', '4/4 연결', [])


def test_mcp_not_checked_does_not_read_as_healthy():   # 기록장 #208 — 노트북 12-16, '안 잼' 여덟 중 blender 는 정말 안 켜졌다
    detail = pc.mcp_row(MCP_NOW)[1]
    assert '고장이 아니라' not in detail and '되는지 모름' in detail


# 기록장 #203: 기호가 아니라 글 자체가 비면 Status 세기도 0 — 다른 세기(설치 기록 파일)와 대 본다.
def test_installed_plugin_count_reads_file(tmp_path):
    f = tmp_path / 'installed_plugins.json'
    f.write_text('{"version": 2, "plugins": {"a@x": [], "b@y": []}}', encoding='utf-8')
    assert pc.installed_plugin_count(f) == 2
    assert pc.installed_plugin_count(tmp_path / 'none.json') == 0   # 대조 — 파일이 없으면 0 (그때는 '0개 정상' 이 맞다)


# 기록장 #194 (집 PC 12-11): 이름만 찍어 지난 대화 찾기가 멈춘 줄 몰랐다. 경로는 3077 의 Properties[1] 모양 그대로.
SQ = '\\Device\\HarddiskVolume3\\Users\\u\\.claude\\plugins\\cache\\superpowers-marketplace\\episodic-memory\\1.6.0\\node_modules\\better-sqlite3\\build\\Release\\better_sqlite3.node'
CHOCO = '\\Device\\HarddiskVolume3\\ProgramData\\chocolatey\\bin\\python3.14.exe'
OTHER = '\\Device\\HarddiskVolume3\\Users\\u\\tool\\thing.dll'


def test_blocked_known_feature_is_problem_and_named():
    state, detail = pc.blocked_row(3, [SQ, CHOCO, SQ])
    assert state == '문제' and '지난 대화 찾기' in detail and '영향 없음' in detail
    assert detail.count('better_sqlite3.node') == 1   # 같은 것은 한 번만


def test_blocked_harmless_or_unknown_stays_check_with_full_path():   # 대조
    state, detail = pc.blocked_row(2, [CHOCO, OTHER])
    assert state == '확인' and OTHER in detail
    assert pc.blocked_row(0, []) == ('정상', '0건')


# 기록장 #204: 사무실 12-13 · 12-17 — 원격이 지워진 판 폴더로 돌고 있었는데 점검은 문제 0.
def test_remote_from_deleted_folder_is_problem():
    exe = 'C:\\Users\\u\\.vscode\\extensions\\anthropic.claude-code-2.1.335-win32-x64\\resources\\native-binary\\claude.exe'
    state, detail = pc.remote_row({'procs': [{'exe': exe, 'ok': False, 's': '2026-12-04T19:20:00+09:00'}]})
    assert state == '문제' and '2.1.335' in detail and '2026-12-04' in detail


def test_remote_ok_none_or_unreadable():   # 대조 — 한 개면 목록이 아니라 dict 로 올 수 있다 · 못 읽음은 정상이 아니다
    exe = 'C:\\x\\anthropic.claude-code-2.1.348-win32-x64\\claude.exe'
    assert pc.remote_row({'procs': {'exe': exe, 'ok': True, 's': ''}})[0] == '정상'
    assert pc.remote_row({'procs': []})[0] == '정상'
    assert pc.remote_row(None)[0] == '확인' and pc.remote_row({'err': 'x'})[0] == '확인'


# 기록장 #205: 사무실 12-09~14 랜선이 975번 끊겼는데 '지금 붙어 있나' 만 봐서 못 봤다.
NOW_UTC = datetime.datetime(2026, 12, 14, 4, 30, tzinfo=datetime.timezone.utc)


def test_link_flapping_is_problem():
    got = {'nic': ['e1dexpress'], 'drops': 86, 'by': 'e1dexpress', 'prof': 72, 'last': '2026-12-14T04:29:00+00:00'}
    state, detail = pc.link_row(got, NOW_UTC)
    assert state == '문제' and '86번' in detail


def test_link_quiet_is_ok_but_stale_log_is_not():   # 대조 — 기록이 멈춰서 나온 0 은 믿지 않는다
    got = {'nic': 'e1dexpress', 'drops': 0, 'by': [], 'prof': 0, 'last': '2026-12-14T04:00:00+00:00'}
    assert pc.link_row(got, NOW_UTC)[0] == '정상'
    assert pc.link_row(dict(got, last='2026-12-10T04:00:00+00:00'), NOW_UTC)[0] == '확인'
    assert pc.link_row({'err': 'x'}, NOW_UTC)[0] == '확인'


# 기록장 #175: '푸드벨 폴더 15개' 가 정상이었는데 14개 + 상관없는 것 하나, 전자명함이 빠져 있었다.
ICONS = ['푸드벨 시작', '푸드벨 저장', '푸드벨 전자명함']


def test_icon_missing_from_script_list_is_check():
    food = ['푸드벨 시작.lnk', '푸드벨 저장.lnk', 'AI-Agent-Wiki-Template-v1.0.0\\x.lnk']
    state, detail = pc.icon_row(ICONS, food, [], 29)
    assert state == '확인' and '빠짐: 푸드벨 전자명함' in detail and '2/3' in detail


def test_icons_all_there_is_ok():   # 대조
    assert pc.icon_row(ICONS, [n + '.lnk' for n in ICONS], [], 29)[0] == '정상'


# 기록장 #175 (2026-12-05 집 PC): behind 18 인데 안 올린 한 파일이 받을 쪽에도 있어 나흘 동안 못 받았다.
def test_dirty_file_also_incoming_blocks_pull():
    assert pc.pull_blocked(' M skill-observations/checkpoints.log\n', ['skill-observations/checkpoints.log', 'tools/a.py']) == [
        'skill-observations/checkpoints.log']
    assert pc.pull_blocked('?? skill-updates/2026-12-05/\n', ['skill-updates/2026-12-05/a.md']) == ['skill-updates/2026-12-05/a.md']


def test_dirty_file_not_incoming_does_not_block():   # 대조
    assert pc.pull_blocked(' M handoff/진행중.md\n', ['tools/a.py']) == []


# 2026-12-27 노트북 — 갑자기 꺼져 맞춤 표시가 빈 글자 26개로 찬 것을 나흘 동안 몰랐다
def test_broken_sync_stamp_is_problem():
    assert pc.sync_row(b'\0' * 26, 3600)[0] == '문제'
    assert pc.sync_row(b'', 0)[0] == '문제'


def test_sync_stamp_ok_or_old():   # 대조
    assert pc.sync_row(b'v1 6ce837f bb77fb6 d720322', 3600)[0] == '정상'
    assert pc.sync_row(b'v1 6ce837f bb77fb6 d720322', 5 * 86400)[0] == '확인'


# 기록장 #238 — 도구는 붙어 있는데 찾기가 안 되는 것을 기록 파일의 마지막 실행으로 안다
OK_RUN = b'Syncing conversations...\n  Indexed: 3\n\xe2\x9c\x85 Sync complete!\n'
BAD_RUN = ('Syncing conversations...\n  Errors: 1\n    Semantic indexing skipped — embedding backend unavailable: '
           "Cannot find package 'onnxruntime-common'\n✅ Sync complete!\n").encode()


def test_memory_search_broken_in_last_run_is_problem():
    state, why = pc.memory_row(OK_RUN + b'\0\0' + BAD_RUN)
    assert state == '문제' and 'onnxruntime-common' in why


def test_memory_search_ok_or_fixed_or_unknown():   # 대조 — 고친 뒤 · 아직 도는 실행 · 모르는 모양
    assert pc.memory_row(OK_RUN)[0] == '정상'
    assert pc.memory_row(BAD_RUN + OK_RUN)[0] == '정상'
    assert pc.memory_row(BAD_RUN + b'Syncing conversations...\n')[0] == '문제'
    assert pc.memory_row(b'')[0] == '확인'


def test_system_locale():
    assert pc.locale_row('ko-KR')[0] == '정상'
    assert pc.locale_row('en-US')[0] == '확인' and pc.locale_row('')[0] == '확인'


# 노트북 12-26 배터리 기록 그대로 — 꽂힌 채 2시간 22분에 54,162 mWh 줄고, 그 뒤에는 찼다
def test_battery_draining_while_plugged_is_check():
    state, why = pc.battery_row([('2026-12-26T08:24:13', 8555, True, 54162), ('2026-12-26T11:15:35', 7486, True, -51307)], 72004)
    assert state == '확인' and '12-26 08:24' in why


def test_battery_normal_use_is_ok():   # 대조 — 뽑고 쓴 것 · 짧은 것 · 차는 것
    assert pc.battery_row([('2026-12-26T10:46:48', 8000, False, 30000), ('2026-12-26T10:50:38', 779, True, 9247),
                           ('2026-12-26T11:15:35', 7486, True, -51307)], 72004)[0] == '정상'
