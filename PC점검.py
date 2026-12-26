"""이 PC 점검 — 네 PC 공통 (foodbell-site-dev 스킬 8절). 사용: python -X utf8 PC점검.py [--tests]
읽기만 한다(아무것도 고치지 않는다). 줄마다 '정상' · '확인'(살펴볼 것) · '문제' 를 숫자와 함께 찍고, 끝에 모아 보여 준다.
2026-10-28: 점검할 때마다 목록을 손으로 다시 짜던 것을(기록장 #40, 일곱 번) 한 번에. 그날 걸린 측정 함정 넷을 피한다 —
  · node --test 에 폴더를 주면 0개 돌고 '실패 1' 로 나온다 → 파일 목록(*.test.mjs)을 준다
  · git 이 한글 경로를 \\354… 로 내보낸다 → core.quotepath=false
  · 이 PC 파일은 줄바꿈이 CRLF 로 풀려 있어 서버와 늘 다르게 나온다 → 서버와는 저장본(git show HEAD:)을 비교한다
  · PDF 프로그램의 '옛 코드' 는 저장(커밋) 시각이 아니라 그 프로그램이 부르는 파일을 고친 시각으로 판단한다
--tests 를 주면 시험 전체(JS + 파이썬, 15분쯤)도 돈다. 서류 시험은 시험 프로젝트를 쓰므로 다른 서류 시험과 겹쳐 돌리지 않는다."""
import argparse
import collections
import datetime
import difflib
import glob
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import winreg
import xml.etree.ElementTree as ET
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')
REPO = Path(__file__).resolve().parent
DEV = Path(r'C:\dev')
HOME = Path.home()
CLAUDE = HOME / '.claude'
KEYS = Path(r'C:\foodbell-keys')
SITE = 'https://foodbell.kr/'
rows = []


def row(group, name, state, detail=''):
    rows.append((state, group, name, detail))
    print(f'{state}  [{group}] {name}' + (f' — {detail}' if detail else ''), flush=True)


def run(cmd, timeout=120):
    r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    return r.returncode, r.stdout.decode('utf-8', 'replace'), r.stderr.decode('utf-8', 'replace')


def git(repo, *args, timeout=60):
    return run(['git', '-C', str(repo), '-c', 'core.quotepath=false', *args], timeout=timeout)


def ps_json(script, timeout=90):
    """파워셸 결과를 JSON 목록으로 (한 개면 목록으로 감싼다)."""
    _, out, _ = run(['powershell', '-NoProfile', '-Command',
                     '[Console]::OutputEncoding=[Text.Encoding]::UTF8; ' + script + ' | ConvertTo-Json -Compress -Depth 3'], timeout)
    out = out.strip()
    if not out:
        return []
    data = json.loads(out)
    return data if isinstance(data, list) else [data]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


WEB = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))


def http(url):
    """(상태 번호, 넘겨주는 주소, 본문). 넘겨주기(308)는 따라가지 않는다."""
    try:
        r = WEB.open(url, timeout=25)
        return r.status, r.headers.get('Location'), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get('Location'), b''
    except Exception as e:
        return None, f'{type(e).__name__}: {e}', b''


# ---------------------------------------------------------------- 1. PC · 저장소
SESSION_DIRS = ('skill-observations/', 'handoff/', 'skill-updates/')   # vibe-study 에서 대화가 쓰는 곳 — 기록장 · 인수인계 · 대기 사본 (기록장 #103)


def porcelain_paths(out):
    """git status --porcelain 결과 → 경로 목록. 이름 바꿈(앞 -> 뒤)은 둘 다, 띄어쓰기 든 경로의 따옴표는 벗긴다."""
    return [p.strip('"') for l in out.splitlines() if l for p in l[3:].split(' -> ')]


def session_writes_only(paths):
    """안 올린 변경이 모두 대화가 쓰는 곳인가 — 그러면 답이 끝날 때 자동 저장이 올리니 '확인' 거리가 아니다 (기록장 #103)."""
    return bool(paths) and all(p.startswith(SESSION_DIRS) for p in paths)


def pull_blocked(out, incoming):
    """안 올린 변경(git status --porcelain) 가운데 받을 파일(git diff --name-only HEAD @{u})과 겹치는 것 — 그러면 받기(pull)가 막힌다.
    집 PC 12-05: 'behind 18 · 이 대화가 쓴 기록 1개' 로 가벼워 보였는데 그 한 파일 때문에 나흘째 못 받고 있었다 (기록장 #175)."""
    mine = porcelain_paths(out)
    return [f for f in incoming if any(f == p or (p.endswith('/') and f.startswith(p)) for p in mine)]


def pc_and_repos():
    row('PC', '이름', '정상', f"{os.environ.get('COMPUTERNAME')} · 커밋 이름 {git(REPO, 'config', 'user.name')[1].strip()}")
    dirs = [REPO]
    for p in sorted(p for p in DEV.iterdir() if p.is_dir()):
        inner = [] if (p / '.git').exists() else sorted(q for q in p.iterdir() if (q / '.git').exists())
        dirs += inner or [p]   # expo 처럼 저장소를 모아 둔 폴더는 그 안의 저장소를 본다
    for d in dirs:
        if not (d / '.git').exists():
            row('저장소', d.name, '확인', 'git 저장소가 아님 — 자동 저장으로 다른 PC 에 안 따라감')
            continue
        git(d, 'fetch', '-q', timeout=60)
        head = git(d, 'status', '-sb')[1].splitlines()[0]
        out = git(d, 'status', '--porcelain')[1]
        dirty = len([l for l in out.splitlines() if l])
        lag = re.findall(r'(ahead|behind) (\d+)', head)
        own = d == DEV / 'vibe-study' and session_writes_only(porcelain_paths(out))
        blocked = pull_blocked(out, git(d, 'diff', '--name-only', 'HEAD', '@{u}')[1].splitlines()) if dirty and 'behind' in head else []
        state = '문제' if blocked else '정상' if not lag and (dirty == 0 or own) else '확인'
        note = (f' · 이 대화가 쓴 기록 {dirty}개(답이 끝나면 자동 저장)' if own else f' · 안 올린 변경 {dirty}개') if dirty else ''
        if blocked:
            note += f' · 받기가 막힘 — {", ".join(blocked[:5])} (안 올린 고침이 받을 파일과 겹쳐 그냥 git pull 은 멈춘다 — 이 저장소와 비교한 줄은 옛 사본 기준)'
        row('저장소', d.name, state, head.replace('## ', '') + note)


# ---------------------------------------------------------------- 2. 클로드 설정 · 스킬
def claude_setup():
    user = (CLAUDE / 'settings.json').read_text(encoding='utf-8')
    proj = (REPO / '.claude' / 'settings.json').read_text(encoding='utf-8')
    miss = [h for h in ('git-auto-sync', 'korean-reminder', 'korean-reply-check') if h not in user]
    miss += [h for h in ('auto-save', 'cache-reminder', 'index-guard') if h not in proj]
    row('클로드', '자동 규칙(훅)', '문제' if miss else '정상', f'빠짐: {", ".join(miss)}' if miss else '자동 저장 · 한국어 · 캐시 번호 · index 지킴이 모두 있음')
    master = DEV / 'vibe-study' / 'tools' / 'claude-global' / 'CLAUDE.md'
    same = master.exists() and (CLAUDE / 'CLAUDE.md').read_bytes() == master.read_bytes()
    row('클로드', '전역 CLAUDE.md = 원본', '정상' if same else '확인', '' if same else '다름 — 대화를 두 번 열면 pc-sync 가 맞춘다')
    stamp = CLAUDE / 'pc-sync.stamp'
    row('클로드', '네 PC 맞춤이 끝까지 되나', *sync_row(stamp.read_bytes() if stamp.exists() else b'', time.time() - stamp.stat().st_mtime if stamp.exists() else 0))
    mem = os.path.realpath(CLAUDE / 'projects' / 'c--galleypark' / 'memory')
    row('클로드', '기억 연결', '정상' if 'vibe-study' in mem else '문제', mem)
    old = [p.name for p in (CLAUDE / 'skill-observations', CLAUDE / 'task-observer-workspace') if p.exists()]
    row('클로드', '옛 기록장 폴더', '확인' if old else '정상', f'남아 있음: {old} — 작업원칙.md 대로 합친 뒤 물어보고 지움' if old else '없음')

    masters = [REPO / '.claude' / 'skills', DEV / 'vibe-study' / 'tools' / 'skills', DEV / 'park-obsidian-save' / '.claude' / 'skills']
    benign = {('obsidian-save', 'obsidian_save.py')}   # 설치 때만 복사되는 파일 (스킬 글에 그렇게 적혀 있음)
    same, bad = 0, []
    for m in masters:
        for s in sorted(p for p in m.iterdir() if p.is_dir()) if m.exists() else []:
            inst = CLAUDE / 'skills' / s.name
            if not inst.exists():
                bad.append(f'{s.name} 설치 안 됨')
                continue
            a = {str(f.relative_to(s)) for f in s.rglob('*') if f.is_file() and '__pycache__' not in f.parts}
            b = {str(f.relative_to(inst)) for f in inst.rglob('*') if f.is_file() and '__pycache__' not in f.parts}
            diff = [f for f in a if f not in b or (s / f).read_bytes() != (inst / f).read_bytes()]
            diff += [f for f in b - a if (s.name, f) not in benign]
            if diff:
                bad.append(f'{s.name} 다름({diff[0]} 등 {len(diff)}개)')
            else:
                same += 1
    row('클로드', '스킬 설치본 = 원본(세 곳)', '확인' if bad else '정상', f'같음 {same}개' + (f' · {"; ".join(bad)}' if bad else ''))


def sync_row(raw, age):
    """(상태, 설명). raw = 맞춤이 끝까지 됐을 때만 적는 표시(pc-sync.stamp), age = 적은 지 몇 초.
    노트북 12-23 ~ 27: 갑자기 꺼져 표시가 빈 글자(0)로 차고 맞춤이 대화마다 '일부 실패' 였는데, 점검은 나흘 동안 '정상' 이었다."""
    if not raw.strip(b'\0 \r\n'):
        return '문제', '맞춤 표시가 비었거나 깨짐 — 대화를 새로 열어도 그대로면 pc-sync.sh pull 을 돌려 실패한 단계를 볼 것'
    return ('확인' if age > 3 * 86400 else '정상'), f'마지막으로 끝까지 된 때 {age / 3600:.0f}시간 전' + (' — 사흘 넘음, 대화 시작 알림에 "일부 실패" 가 있는지 볼 것' if age > 3 * 86400 else '')


def mcp_name(line):
    """'claude mcp list' 한 줄의 이름. 이름 안의 ':'(plugin:episodic-memory:episodic-memory)는 두고, 뒤에 띄어쓰기가 오는 첫 ': ' 에서 자른다 (기록장 #81 · #82)."""
    return line.split(': ', 1)[0].strip()


def mcp_row(lines):
    """(상태, 설명, 안 됨 이름들). 'Not checked (까닭)' 은 '안 됨' 이 아니라 '안 잼' 으로 따로 센다 — 클로드 코드 2.1.337 부터
    믿는 폴더가 아니면 로컬 MCP 를 재지 않는데, 지금 대화에서는 다 쓰이고 있었다(기록장 #175, 세 PC 다섯 번)."""
    unchecked = [l for l in lines if 'Not checked' in l]
    bad = [mcp_name(l) for l in lines if l not in unchecked and not l.rstrip().endswith(' Connected')]   # 표시 글자는 PC 마다 다르다(✔ · √) — 낱말로 본다 (기록장 #81)
    detail = f'{len(lines) - len(bad) - len(unchecked)}/{len(lines)} 연결' + (f' · 안 됨: {", ".join(bad)}' if bad else '')
    if unchecked:
        why = sorted({m.group(1) for l in unchecked if (m := re.search(r'Not checked \((.+?)\)', l))})
        # '안 잼' 은 통과가 아니다 — 노트북 12-16 에 여덟 개 중 하나(blender)는 정말 안 켜졌다 (기록장 #208)
        detail += (f' · 안 잼 {len(unchecked)}개: {", ".join(mcp_name(l) for l in unchecked)} (까닭: {"; ".join(why) or "표시 없음"}'
                   ' — 되는지 모름: 이 대화에서 그 도구가 붙었는지 직접 볼 것)')
    return ('확인' if bad or unchecked or not lines else '정상'), detail, bad


def uv_cert_problem(timeout=15):
    """uvx 는 윈도우 인증서 창고를 안 보고 제 목록만 쓴다 — 보안 연결을 다시 서명하는 백신(노트북의 Avast)이면 받기가 UnknownIssuer 로 죽는다.
    같은 처지를 흉내 낸다: 파이썬의 certifi 목록만으로 github.com 에 붙어 본다. 실패 글 · None(문제 없음) · '' (재지 못함) (기록장 #208)."""
    try:
        import certifi
        import socket
        ctx = ssl.create_default_context(cafile=certifi.where())
        with socket.create_connection(('github.com', 443), timeout=timeout) as s, ctx.wrap_socket(s, server_hostname='github.com'):
            return None
    except ssl.SSLCertVerificationError as e:
        return e.verify_message or str(e)
    except Exception:
        return ''


def uv_certs_set():
    if os.environ.get('UV_SYSTEM_CERTS') or os.environ.get('UV_NATIVE_TLS'):
        return True
    for n in ('UV_SYSTEM_CERTS', 'UV_NATIVE_TLS'):   # 방금 넣은 사용자 환경 변수는 이미 켜진 프로그램에 안 보인다 — 레지스트리도 본다
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment') as k:
                if winreg.QueryValueEx(k, n)[0]:
                    return True
        except OSError:
            pass
    return False


def plugin_blocks(out):
    """'claude plugin list' → [(이름, Status 글, Error 글)]. 플러그인마다 '❯ 이름' 아래 칸을 읽는다(Status 가 빠진 칸이 있어도 줄이 밀리지 않게).
    줄 앞 기호는 부른 창에 따라 다르다 — Git Bash 에서는 '❯', 파워셸에서는 '>' (2026-12-13 사무실, 기록장 #203)."""
    found = []
    for b in re.split(r'^[ \t]*(?:❯|>) ', out, flags=re.M)[1:]:
        status, error = (re.search(rf'{k}: (.+)', b) for k in ('Status', 'Error'))
        found.append((b.split()[0], status.group(1).strip() if status else '', error.group(1).strip() if error else ''))
    return found


def installed_plugin_count(path=CLAUDE / 'plugins' / 'installed_plugins.json'):
    """플러그인 목록을 따로 세는 길 — claude 가 아니라 설치 기록 파일로. 못 읽으면 0."""
    try:
        return len(json.loads(Path(path).read_text(encoding='utf-8')).get('plugins') or {})
    except (OSError, ValueError, AttributeError):
        return 0


def sac_state():
    """윈도우 스마트 앱 컨트롤 — 0 꺼짐 · 1 켜짐 · 2 평가 중 · None 값 없음 (기록장 #76)."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Control\CI\Policy') as k:
            return winreg.QueryValueEx(k, 'VerifiedAndReputablePolicyState')[0]
    except OSError:
        return None


def claude_tools():
    exes = glob.glob(str(HOME / '.vscode' / 'extensions' / 'anthropic.claude-code-*-win32-x64' / 'resources' / 'native-binary' / 'claude.exe'))
    ver = lambda p: tuple(int(x) for x in re.search(r'claude-code-(\d+)\.(\d+)\.(\d+)', p).groups())
    exe = max(exes, key=ver) if exes else shutil.which('claude')   # 확장 안 가장 새 것 먼저 — PATH 의 claude 는 옛 npm 판(수백 바이트 claude.CMD)일 수 있다 (기록장 #144)
    if not exe:
        row('클로드', '연결 도구(MCP)', '확인', 'claude 실행 파일을 못 찾음 — VS Code 확장이 없나?')
        return
    _, out, err = run([exe, 'mcp', 'list'], timeout=240)
    lines = [l for l in out.splitlines() if ' - ' in l]
    state, detail, bad = mcp_row(lines)
    if bad and ('uv_spawn' in out + err or sac_state() == 1):   # 집 PC 10-30: 서명 없는 exe 를 스마트 앱 컨트롤이 막자 uv_spawn 오류로 보였다 (기록장 #101)
        detail += ' (uv_spawn 오류면 스마트 앱 컨트롤이 그 실행 파일을 막은 것일 수 있음 — 파워셸 Start-Process 로 그 exe 를 켜 보면 윈도우 문구가 나옴)'
    uvx = [mcp_name(l) for l in lines if ' uvx ' in f' {l} ' and not l.rstrip().endswith(' Connected')]
    if uvx and not uv_certs_set() and (why := uv_cert_problem()):
        state = '문제'
        detail += (f' · {", ".join(uvx)}: uvx 로 켜는데 이 PC 는 백신 등이 보안 연결을 다시 서명함({why[:40]}) — uvx 가 못 받아 안 켜짐.'
                   ' 사장님 허락 뒤 사용자 환경 변수 UV_SYSTEM_CERTS=true')
    row('클로드', '연결 도구(MCP)', state, detail)
    script = DEV / 'vibe-study' / 'tools' / 'MCP-설치.ps1'
    if script.exists():
        want = re.findall(r"Add-Mcp '([\w-]+)'", script.read_text(encoding='utf-8-sig'))
        have = {mcp_name(l) for l in lines}
        miss = [w for w in want if w not in have]
        row('클로드', 'MCP-설치.ps1 목록이 다 있나', '확인' if miss else '정상', f'없음: {", ".join(miss)} (설치 조건이 없는 PC 면 정상)' if miss else f'{len(want)}개 모두')
    _, out, _ = run([exe, 'plugin', 'list'], timeout=120)
    plugins = plugin_blocks(out)
    states = [s for _, s, _ in plugins]
    # 'loaded' 는 계정 묶음(@synced)이 정상으로 올라온 상태 — '이상'으로 세지 않는다 (2026-12-02 사무실 · 노트북 헛경보 park-skills@synced)
    failed = [(n, e) for n, s, e in plugins if 'enabled' not in s and 'disabled' not in s and 'loaded' not in s]
    plist = DEV / 'vibe-study' / 'tools' / '플러그인-설치.ps1'
    ptext = plist.read_text(encoding='utf-8-sig') if plist.exists() else ''
    # @builtin 은 클로드 코드에 딸려 오는 기본 플러그인 — 설치 목록에 없는 것이 정상이라 뺀다 (2026-11-30 사무실 5개 · 집 2개 헛경보)
    off_list = [n for n, s, _ in plugins if 'enabled' in s and not n.endswith('@builtin') and n.split('@')[0] not in ptext]
    # 이상이면 그 오류 글과 잰 폴더를 붙인다 — 같은 설치가 여는 폴더 · 대화를 연 직후냐에 따라 달라졌다 (기록장 #175)
    why = '; '.join(f'{n}({e or "오류 글 없음"})' for n, e in failed)
    seen = out.count('Status:')   # 읽은 수와 따로 센 수 — 기호가 또 바뀌면 '0개 정상' 대신 '문제' 로 (기록장 #203)
    if seen != len(plugins):
        row('클로드', '플러그인', '문제', f'목록을 못 읽음 — Status 줄 {seen}개인데 읽은 플러그인 {len(plugins)}개 (claude plugin list 모양이 바뀐 듯)')
        return
    if not plugins and (listed := installed_plugin_count()):   # 0개는 '정상' 이 아니라 다른 세기와 대 본다 (기록장 #203)
        row('클로드', '플러그인', '문제', f'목록을 못 읽음 — 읽은 플러그인 0개인데 installed_plugins.json 에는 {listed}개 (claude plugin list 가 빈 글을 냄)')
        return
    row('클로드', '플러그인', '문제' if failed else '정상',
        f'켜짐 {sum("enabled" in s or "loaded" in s for s in states)} · 꺼짐 {sum("disabled" in s for s in states)}'
        + (f' · 이상: {why} · 잰 폴더 {os.getcwd()}' if failed else ''))
    if off_list:
        row('클로드', '플러그인 설치 목록', '확인', f'이 PC 에만 켜져 있고 플러그인-설치.ps1 에 없음: {", ".join(off_list)} — 다른 PC 에는 안 깔림')


def memory_row(raw):
    """지난 대화 찾기(episodic-memory)의 기록 파일 → (상태, 설명). 도구는 붙어 있는데 찾을 때마다 실패한 적이 있어(기록장 #238)
    마지막으로 끝난 실행이 무엇을 남겼는지 읽는다. 옛 실행의 실패는 보지 않는다 — 고친 뒤에도 기록에는 남는다."""
    runs = [r for r in raw.decode('utf-8', 'replace').split('Syncing conversations...')[1:]
            if 'Sync complete' in r or 'Semantic indexing skipped' in r]
    if not runs:
        return '확인', '기록에서 끝난 실행을 못 찾음 — 한 번도 안 돌았거나 기록 모양이 바뀐 듯'
    bad = re.search(r'Semantic indexing skipped[^\r\n]*', runs[-1])
    if bad:
        return '문제', f'지난 대화 찾기가 안 됨 — {bad.group(0)[:200]} (푸는 법: 기억 episodic-memory-windows-deps.md)'
    return '정상', f'마지막 실행에 찾기 오류 없음 (기록 속 실행 {len(runs)}번)'


def locale_row(name):
    """시스템 언어 → (상태, 설명). 한국어가 아니면 창을 거친 한글이 ?? 로 와서 설치 · 맞춤 도구의 '완료' 를 못 믿는다 (기록장 #209)."""
    if name == 'ko-KR':
        return '정상', name
    return '확인', f'{name or "못 읽음"} — 한국어(ko-KR)가 아니면 한글 결과가 ?? 로 깨져 설치 · 맞춤 도구의 "완료" 를 믿을 수 없음'


def memory_and_locale():
    log = HOME / '.config' / 'superpowers' / 'logs' / 'episodic-memory.log'
    row('클로드', '지난 대화 찾기', *(memory_row(log.read_bytes()) if log.exists() else ('확인', f'기록 파일 없음: {log}')))
    names = ps_json('Get-WinSystemLocale | Select-Object Name')
    row('PC', '시스템 언어', *locale_row(names[0].get('Name') if names else ''))


# ---------------------------------------------------------------- 3. 파이썬 · 열쇠 · 도구
# fitz(pymupdf)는 안쪽 부품 _mupdf.pyd 가 막혀도 'No module named mupdf' 로만 보인다 — pymupdf 가 첫 오류를 삼키고 다른 길로
# 다시 불러 보기 때문. 그래서 그 .pyd 를 직접 열어 진짜 오류(스마트 앱 컨트롤이면 정책 문구)를 받는다 (기록장 #101).
MUPDF_PROBE = '''
import importlib.util, pathlib
s = importlib.util.find_spec('pymupdf')
pyd = next(pathlib.Path(s.submodule_search_locations[0]).glob('_mupdf*.pyd'), None) if s else None
if not pyd:
    raise SystemExit('_mupdf.pyd 가 없음 — pymupdf 설치가 덜 됨')
try:
    importlib.util.module_from_spec(importlib.util.spec_from_file_location('_mupdf', pyd))
except Exception as e:
    raise SystemExit(f'{pyd.name} 직접 열기: {e}')
print(f'{pyd.name} 직접 열기는 됨 — 다른 원인')
'''

# 스마트 앱 컨트롤이 막은 기록(코드 무결성 3077) — 건수와 막힌 파일 경로. 읽기만 한다 (기록장 #76 · #82).
# 3077 의 두 번째 칸(Properties[1])이 막힌 파일 경로다(알림 글의 %2). 이름만 찍으면 무엇이 멈추는지 모른다 — 경로째 받는다 (기록장 #194).
CI_PS = ("& { $log = 'Microsoft-Windows-CodeIntegrity/Operational'; try { "
         "if (-not (Get-WinEvent -ListLog $log -ErrorAction Stop).IsEnabled) { return [pscustomobject]@{off=$true} }; "
         "$e = @(Get-WinEvent -FilterHashtable @{LogName=$log; Id=%d; StartTime=(Get-Date).AddDays(-%d)} -ErrorAction Stop); "
         "[pscustomobject]@{n=$e.Count; files=@($e | Select-Object -First 50 | ForEach-Object { [string]$_.Properties[1].Value })} "
         "} catch { if ($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound*') { [pscustomobject]@{n=0; files=@()} } "
         "else { [pscustomobject]@{err=$_.Exception.Message} } } }")


def blocked_files(event_id=3077, days=7):
    """{'n': 건수, 'files': [최근 것부터 이름]} · {'off': True} · {'err': 글}. 파워셸이 아무것도 안 내면 {'err': …}."""
    got = ps_json(CI_PS % (event_id, days), timeout=90)
    if not got:
        return {'err': '파워셸 결과가 비어 있음 — 측정 실패'}
    r = got[0]
    files = r.get('files') or []
    r['files'] = [files] if isinstance(files, str) else [f for f in files if f]
    return r


# 막힌 파일 경로 → 그 때문에 안 되는 것. (무늬, 설명, 영향 있음) — 집 PC 12-11: better_sqlite3.node 가 '확인' 한 줄에 묻혀
# 지난 대화 찾기가 안 되는 줄 몰랐다 (기록장 #194). 모르는 파일은 경로째 보여 준다.
KNOWN_BLOCKED = [
    (r'episodic-memory.*better_sqlite3\.node$', '지난 대화 찾기(episodic-memory 플러그인)가 안 됨', True),
    (r'[\\/]chocolatey[\\/]bin[\\/]python[^\\/]*\.exe$', '쓰지 않는 파이썬 사본(chocolatey) — 영향 없음', False),
    (r'software_reporter_tool\.exe$', '크롬 정리 도구 — 영향 없음', False),
]


def blocked_row(n, paths):
    """(상태, 설명). paths = 막힌 파일 경로(최근 것부터). 아는 파일은 무엇이 안 되는지, 모르는 파일은 경로째.
    영향 있는 것이 하나라도 있으면 '문제' — 그 기능이 지금 이 PC 에서 멈춰 있다."""
    if not n:
        return '정상', '0건'
    if not paths:
        return '확인', f'{n}건 · 파일 경로를 못 읽음'
    seen, parts, hurt = set(), [], False
    for p in paths:
        hit = next((k for k in KNOWN_BLOCKED if re.search(k[0], p, re.I)), None)
        key = hit[1] if hit else p
        if key in seen:
            continue
        seen.add(key)
        hurt |= bool(hit and hit[2])
        name = re.split(r'[\\/]', p)[-1]
        parts.append(f'{name}: {hit[1]}' if hit else p)
    more = f' 등 {len(parts)}종' if len(parts) > 5 else ''
    return ('문제' if hurt else '확인'), f'{n}건 · ' + ' / '.join(parts[:5]) + more


def python_and_keys():
    mods = ['playwright', 'pytest', 'firebase_admin', 'google.cloud.firestore', 'fitz', 'pandas', 'openpyxl', 'PIL', 'cv2']
    optional = {'cv2': 'python -m pip install opencv-python'}   # 시험 · 도구가 안 쓰고 사진 비교 · QR 읽기에만 — 없으면 '확인' (기록장 #81)
    sac = sac_state()
    bad, opt_bad = [], []
    for m in mods:   # 따로 띄워 본다 — 스마트 앱 컨트롤이 막으면 그 부품만 실패한다 (기록장 #76)
        code, _, err = run([sys.executable, '-X', 'utf8', '-c', f'import {m}'], timeout=60)
        if code:
            why = err.strip().splitlines()[-1][:60] if err.strip() else code
            if m == 'fitz' and "No module named 'mupdf'" in err:
                _, pout, perr = run([sys.executable, '-X', 'utf8', '-c', MUPDF_PROBE], timeout=60)
                why = ((perr.strip() or pout.strip()).splitlines() or ['직접 열기 결과 없음'])[-1][:120]
            (opt_bad if m in optional else bad).append(f'{m}({why})')
    detail = '; '.join([f'안 됨: {"; ".join(bad)}'] * bool(bad) + [f'사진 비교용만 없음: {"; ".join(opt_bad)} — 쓸 때 {" · ".join(optional[o.split("(")[0]] for o in opt_bad)}'] * bool(opt_bad))
    if (bad or opt_bad) and sac == 1:
        detail += ' (스마트 앱 컨트롤 켜짐 — 차단일 수 있음: 안쪽 부품을 직접 열어 확인)'
    row('파이썬', '부품', '문제' if bad else '확인' if opt_bad else '정상', detail or f'{len(mods)}개 모두 불러옴')
    row('파이썬', '스마트 앱 컨트롤', '확인' if sac in (1, 2) else '정상',
        {0: '꺼짐', 1: '켜짐 — 서명 없는 파이썬 부품이 막힐 수 있음', 2: '평가 중', None: '값 없음'}.get(sac, str(sac)))
    try:
        ci = blocked_files()
    except Exception as e:
        ci = {'err': f'{type(e).__name__}: {e}'}
    if 'err' in ci or ci.get('off'):
        why = '기록이 꺼져 있음' if ci.get('off') else f'기록을 못 읽음 ({str(ci["err"])[:80]})'
        row('파이썬', '막힌 기록(코드 무결성 3077, 7일)', '확인' if sac == 1 else '정상', why + ('' if sac == 1 else ' — 스마트 앱 컨트롤이 꺼져 있어 지금은 상관없음'))
    else:
        row('파이썬', '막힌 기록(코드 무결성 3077, 7일)', *blocked_row(ci['n'], list(dict.fromkeys(ci['files']))))   # 같은 파일은 한 번만, 최근 것부터
    keys = {KEYS / 'sije-admin.json': '실제 저장소 도구', KEYS / 'sije-test-admin.json': '서류 시험',
            KEYS / 'sije-calendar.txt': '캘린더 맞추기', HOME / '.config' / 'gws' / 'client_secret.json': 'gws',
            HOME / '.llm-council' / 'gemini-key.txt': '카운슬'}
    miss = [f'{p.name}({use})' for p, use in keys.items() if not p.exists()]
    row('열쇠', 'PC 마다 두는 비밀 파일', '확인' if miss else '정상', f'없음: {", ".join(miss)} — 그 기능만 이 PC 에서 안 됨' if miss else f'{len(keys)}개 모두 있음')
    g = shutil.which('gws')
    if g:
        code, _, err = run([g, 'drive', 'files', 'list', '--params', '{"pageSize": 1}', '--format', 'json'], timeout=60)
        row('열쇠', 'gws 로그인', '정상' if code == 0 else '문제', '드라이브 읽기 성공' if code == 0 else f'실패 — docs/클로드-참고.md gws 절의 로그인 명령 ({err.strip()[:80]})')
    else:
        row('열쇠', 'gws', '확인', '설치 안 됨 — docs/클로드-참고.md gws 절')
    free = shutil.disk_usage('C:\\').free / 2**30
    row('PC', 'C: 남은 공간', '정상' if free > 20 else '확인', f'{free:.0f}GB')


# ---------------------------------------------------------------- 4. 바탕화면 아이콘
def desktop():
    items = ps_json("$d=[Environment]::GetFolderPath('Desktop'); $sh=New-Object -ComObject WScript.Shell; "
                    "Get-ChildItem -Path $d -Recurse -Depth 1 -Include *.lnk,*.url | ForEach-Object { if ($_.Extension -eq '.lnk') { "
                    "$l=$sh.CreateShortcut($_.FullName); [pscustomobject]@{n=$_.FullName.Substring($d.Length); "
                    "ok=[bool]($(if ($l.TargetPath) { Test-Path -LiteralPath $l.TargetPath } else { "
                    "$f=(New-Object -ComObject Shell.Application).Namespace($_.DirectoryName).ParseName($_.Name); $f -and $f.GetLink.Target.Path }))} } else { [pscustomobject]@{n=$_.FullName.Substring($d.Length); ok=$true} } }")
    food = [i['n'][len('\\푸드벨\\'):] for i in items if i['n'].startswith('\\푸드벨\\')]
    broken = [i['n'] for i in items if not i['ok']]
    script = (REPO / '바탕화면-바로가기.ps1').read_text(encoding='utf-8-sig')
    row('바탕화면', '아이콘', *icon_row(re.findall(r"^New-(?:Url)?Link '([^']+)'", script, re.M), food, broken, len(items)))


def icon_row(expected, food, broken, total):
    """(상태, 설명). 개수가 아니라 바탕화면-바로가기.ps1 이 만드는 이름(New-Link · New-UrlLink)과 '푸드벨' 폴더를 맞춰 본다 —
    15개로 맞았는데 14개 + 상관없는 것 하나였고 전자명함이 빠져 있었다(기록장 #175, 노트북 · 집 PC)."""
    have = {f[:-4] for f in food if f.endswith('.lnk') and '\\' not in f}
    miss = [n for n in expected if n not in have]
    detail = f'푸드벨 폴더 {len(expected) - len(miss)}/{len(expected)}개 · 전체 {total}개'
    detail += f' · 빠짐: {", ".join(miss)} — 바탕화면-바로가기.bat 을 다시 실행' if miss else ''
    detail += f' · 대상 없음: {", ".join(broken)}' if broken else ''
    return ('확인' if miss or broken or not expected else '정상'), detail


# ---------------------------------------------------------------- 5. 사이트
def site():
    pages = ['', 'index.html', 'sije-quote.html', 'event-quote.html', 'sije-worksheet.html', 'statement.html', 'staff-pay.html',
             'daily-schedule.html', 'today.html', 'sije-list.html', 'sije-sheet.html', 'sije-view.html', 'privacy.html', 'sw.js']
    bad = [f'{p or "/"} {c}' for p in pages if (c := http(SITE + p)[0]) != 200]
    neg = http(SITE + 'no-such-file-zz91.html')[0]
    if neg != 404:
        row('사이트', '주소', '문제', f'측정 실패 — 없는 주소가 {neg} (404 여야 함)')
        return
    row('사이트', f'주소 {len(pages)}개', '문제' if bad else '정상', f'200 아님: {", ".join(bad)}' if bad else '모두 200 (없는 주소 404 대조 통과)')
    for name, url in (('www', 'https://www.foodbell.kr/'), ('푸드벨.kr', 'https://xn--hy1bx1mqsv.kr/')):
        c, loc, _ = http(url)
        row('사이트', f'{name} 넘겨주기', '정상' if c == 308 and loc == SITE else '문제', f'{c} → {loc}')
    files = git(REPO, 'ls-files')[1].splitlines()
    work = [f for f in files if f.endswith(('.py', '.bat', '.ps1', '.md'))][:12] + [f for f in files if f in ('firestore.rules', '.vercelignore', 'CLAUDE.md')]
    leak = [f for f in work if http(SITE + urllib.parse.quote(f))[0] != 404]
    row('사이트', f'작업 파일 {len(work)}개가 바깥에서 막힘', '문제' if leak else '정상', f'열림: {", ".join(leak)}' if leak else '모두 404')

    head = git(REPO, 'status', '-sb')[1].splitlines()[0]
    if 'ahead' in head:
        row('사이트', '서버 = 저장본', '확인', '아직 안 올린 저장이 있어 비교하지 않음')
        return
    behind = re.search(r'behind (\d+)', head)
    # 이 PC 가 아직 안 받았으면 서버는 깃허브 최신(@{u})과 비교한다 — 이 PC 저장본과 비교하면 받기만 밀린 것이 '문제' 로 나왔다(기록장 #175)
    ref = '@{u}' if behind else 'HEAD'
    pub = [f for f in git(REPO, 'ls-tree', '-r', '--name-only', ref)[1].splitlines()
           if (('/' not in f and f.endswith(('.html', '.webmanifest', '.js'))) or (f.startswith(('css/', 'js/')) and f.endswith(('.css', '.js'))))]
    diff = []
    for f in pub:
        blob = subprocess.run(['git', '-C', str(REPO), 'show', f'{ref}:{f}'], capture_output=True).stdout
        if http(SITE + urllib.parse.quote(f))[2] != blob:
            diff.append(f)
    probe = subprocess.run(['git', '-C', str(REPO), 'show', f'{ref}:index.html'], capture_output=True).stdout + b' '
    if probe == http(SITE + 'index.html')[2]:
        row('사이트', '서버 = 저장본', '문제', '측정 실패 — 일부러 바꾼 대조가 같게 나옴')
        return
    age = time.time() - int(git(REPO, 'log', '-1', '--format=%ct', ref)[1].strip() or 0)
    row('사이트', f'서버 = 저장본 (화면 파일 {len(pub)}개)', *server_row(diff, age, int(behind.group(1)) if behind else 0))


def server_row(diff, age, behind):
    """(상태, 설명). diff = 서버와 다른 화면 파일, age = 비교한 판을 올린 지 몇 초, behind = 이 PC 가 못 받은 저장 수(0 이면 이 PC 저장본과 비교)."""
    if not diff:
        return ('확인', f'이 PC 가 아직 안 받음(behind {behind}) — 서버는 깃허브 최신과 같음') if behind else ('정상', '모두 같음')
    against = ' (깃허브 최신과 비교)' if behind else ''
    if age < 300:
        return '확인', f'다름: {", ".join(diff[:5])}{against} — 방금 올려서 배포 중일 수 있음, 몇 분 뒤 다시'
    return '문제', f'다름: {", ".join(diff[:5])}{against}'


# ---------------------------------------------------------------- 6. 사무실 PC 만 — PDF 프로그램 · n8n · 실제 저장소
def agent_log_row(lines, now, hours=24):
    """(상태, 설명). 줄 앞 시각으로 최근 24시간의 ERROR 줄과 '기록 파일이 망가져' 줄만 본다 — 시험이 남긴 pytest-of- 줄은 뺀다.
    '마지막 500줄' 로 보던 때는 하루 몇 줄 쌓이는 기록이라 일주일 지난 오류가 계속 '확인' 이었다(기록장 #131, 2026-11-22).
    같은 실패가 최근 1시간에 3번 넘으면 '문제' — 그 차례가 5분마다 실패하고 있다(11-13 은 32시간 동안 387번)."""
    recent = []
    for l in lines:
        try:
            t = datetime.datetime.strptime(l[:19], '%Y-%m-%d %H:%M:%S')
        except ValueError:
            continue
        if now - t <= datetime.timedelta(hours=hours) and ('ERROR' in l or '기록 파일이 망가져' in l) and 'pytest-of-' not in l:
            recent.append((t, l.split(' ', 3)[-1]))
    if not recent:
        return '정상', '최근 24시간 없음'
    hour = collections.Counter(m.split(':')[0] for t, m in recent if now - t <= datetime.timedelta(hours=1))
    if hour and max(hour.values()) >= 3:
        m, n = hour.most_common(1)[0]
        return '문제', f'최근 1시간 {n}번: {m[:100]} — 그 차례가 5분마다 실패하고 있음'
    return '확인', f'최근 24시간 {len(recent)}줄 — 마지막: {recent[-1][1][:110]}'


# 갑자기 꺼졌다가 다시 켜진 기록(System 41, Kernel-Power) — 정전 · 전원 단추 길게 누름. 읽기만 한다 (기록장 #131).
# PowerButtonTimestamp 가 0 이 아니면 전원 단추로 끈 것. 찾은 것이 없으면 빈 목록을 내서 '측정 실패' 와 가른다.
SHUT_PS = ("& { try { $e = @(Get-WinEvent -FilterHashtable @{LogName='System'; Id=41; StartTime=(Get-Date).AddDays(-%d)} -ErrorAction Stop); "
           "[pscustomobject]@{ev=@($e | ForEach-Object { $x = [xml]$_.ToXml(); "
           "$b = ($x.Event.EventData.Data | Where-Object Name -eq 'PowerButtonTimestamp').'#text'; "
           "[pscustomobject]@{t=$_.TimeCreated.ToString('o'); button=[bool]($b -and $b -ne '0')} })} "
           "} catch { if ($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound*') { [pscustomobject]@{ev=@()} } "
           "else { [pscustomobject]@{err=$_.Exception.Message} } } }")


def shutdown_row(got, states):
    """(상태, 설명). got = SHUT_PS 결과, states = [(사무실 프로그램 기록 파일 이름, 읽히나)].
    기록 파일이 안 읽히면 '문제', 강제 종료만 있었으면 '확인', 윈도우 기록을 못 읽었으면 '확인'(정상으로 보지 않는다)."""
    bad = [n for n, ok in states if not ok]
    if bad:
        return '문제', f'기록 파일이 안 읽힘: {", ".join(bad)} — 사무실 프로그램이 다음 차례에 치우고 다시 시작한다(5분 뒤 다시 점검)'
    files = f' · 기록 파일 {len(states)}개 모두 읽힘' if states else ''
    if not got or got.get('err'):
        return '확인', '윈도우 기록을 못 읽음 — 측정 실패' + (f' ({got["err"][:60]})' if got and got.get('err') else '') + files
    ev = got.get('ev') or []
    ev = [ev] if isinstance(ev, dict) else ev
    if not ev:
        return '정상', '7일 안 없음' + files
    last = max(ev, key=lambda e: e['t'])
    how = '전원 단추를 길게 눌러 끔' if last.get('button') else '갑자기 꺼짐(정전 등)'
    return '확인', f'7일 안 {len(ev)}번 — 마지막 {datetime.datetime.fromisoformat(last["t"]):%m-%d %H:%M} 다시 켜짐({how})' + files


def shutdowns():
    d = Path(os.environ.get('LOCALAPPDATA', '')) / 'foodbell-sije'
    states = []
    for p in sorted(d.glob('state-sije-admin*.json')):   # PDF · 담당자 내역서 · 옵시디언 (사무실 PC 만 있음)
        try:
            json.loads(p.read_text(encoding='utf-8'))
            states.append((p.name, True))
        except (OSError, ValueError):
            states.append((p.name, False))
    got = ps_json(SHUT_PS % 7, timeout=90)
    row('PC', '강제 종료(7일)', *shutdown_row(got[0] if got else None, states))


# 휴대폰 원격(claude.exe remote-control)이 돌고 있는 실행 파일이 아직 있나 — 확장이 업데이트되며 옛 판 폴더를 지우면 원격은 살아 있는 듯
# 보여도 새 대화를 못 띄운다(11-16 집, 12-13 · 12-17 사무실, 기록장 #204). 고르는 무늬는 tools/remote-check.ps1 과 같다. 읽기만 한다.
REMOTE_PS = ("& { try { $p = @(Get-CimInstance Win32_Process -Filter \"Name='claude.exe'\" -ErrorAction Stop | "
             "Where-Object { $_.ExecutablePath -and $_.CommandLine -match 'claude(\\.exe)?\\x22?\\s+remote-control(\\s|$)' } | "
             "ForEach-Object { [pscustomobject]@{exe=$_.ExecutablePath; ok=[bool](Test-Path -LiteralPath $_.ExecutablePath); s=$_.CreationDate.ToString('o')} }); "
             "[pscustomobject]@{procs=$p} } catch { [pscustomobject]@{err=$_.Exception.Message} } }")


def remote_row(got):
    """(상태, 설명). got = REMOTE_PS 결과. 못 읽었으면 '확인'(정상으로 보지 않는다)."""
    if not got or got.get('err'):
        return '확인', '원격 프로그램을 못 읽음 — 측정 실패' + (f' ({got["err"][:60]})' if got and got.get('err') else '')
    procs = got.get('procs') or []
    procs = [procs] if isinstance(procs, dict) else procs
    if not procs:
        return '정상', '켜진 휴대폰 원격 없음 (이 PC 에서 원격을 안 쓰면 정상)'
    ver = lambda p: (m.group(1) if (m := re.search(r'claude-code-(\d+(?:\.\d+)+)', p.get('exe', ''))) else '?')
    stale = sorted((p for p in procs if not p.get('ok')), key=lambda p: p.get('s', ''))
    if stale:
        return '문제', (f'원격 {len(stale)}개가 지워진 판({ver(stale[0])})으로 돎 — {stale[0].get("s", "")[:10]} 에 켠 것. 휴대폰에서 새 대화가 안 열린다:'
                        ' 원격 창을 닫고 바탕화면 원격조종 아이콘으로 다시 켜기')
    return '정상', f'{len(procs)}개 · 판 {", ".join(sorted({ver(p) for p in procs}))} · 실행 파일 있음'


# 랜선 연결이 끊겼다 붙는 횟수(24시간) — 지금 붙어 있나만 보면 하루 수백 번 끊기는 것을 못 본다(사무실 12-09~14, 975번, 기록장 #205).
# 시스템 기록 27 번은 기록을 낸 프로그램마다 뜻이 다르다(Kernel-Boot 의 27 은 켜질 때 남는 것) — 이 PC 랜카드 드라이버가 낸 것만 센다.
# last = 시스템 기록의 가장 새 줄(기록이 멈춰 0 이 나온 것과 가르는 대조). 읽기만 한다.
LINK_PS = ("& { try { $since = (Get-Date).AddDays(-1); "
           "$nic = @(Get-CimInstance Win32_NetworkAdapter -Filter 'PhysicalAdapter=True' -ErrorAction Stop | ForEach-Object { [string]$_.ServiceName } | Where-Object { $_ }); "
           "$last = (Get-WinEvent -LogName System -MaxEvents 1 -ErrorAction Stop).TimeCreated.ToString('o'); "
           "$ev = @(Get-WinEvent -FilterHashtable @{LogName='System'; Id=27; StartTime=$since} -ErrorAction SilentlyContinue | Where-Object { $nic -contains $_.ProviderName }); "
           "$pr = @(Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-NetworkProfile/Operational'; Id=10001; StartTime=$since} -ErrorAction SilentlyContinue).Count; "
           "[pscustomobject]@{nic=$nic; drops=$ev.Count; by=@($ev | Group-Object ProviderName | ForEach-Object { $_.Name }); prof=$pr; last=$last} "
           "} catch { [pscustomobject]@{err=$_.Exception.Message} } }")
LINK_LIMIT = 5   # 하루 이보다 많이 끊기면 '문제'


def link_row(got, now):
    """(상태, 설명). got = LINK_PS 결과, now = 지금(시간대 있음)."""
    if not got or got.get('err') or not got.get('last'):
        return '확인', '기록을 못 읽음 — 측정 실패' + (f' ({got["err"][:60]})' if got and got.get('err') else '')
    if now - datetime.datetime.fromisoformat(got['last']) > datetime.timedelta(days=1):
        return '확인', f'시스템 기록의 마지막 줄이 {got["last"][:16]} — 기록이 멈춘 듯해 0 을 믿을 수 없음'
    nic = got.get('nic') or []
    nic = [nic] if isinstance(nic, str) else nic
    if not nic:
        return '확인', '랜카드를 못 찾음 — 측정 실패'
    drops, prof = int(got.get('drops') or 0), int(got.get('prof') or 0)
    by = got.get('by') or []
    by = ', '.join([by] if isinstance(by, str) else by)
    if drops > LINK_LIMIT:
        return '문제', f'24시간 {drops}번 끊김({by}) · 망 끊김 알림 {prof}번 — 랜선 · 공유기 구멍 · 랜카드 절전 설정 확인 (휴대폰 원격도 그때마다 끊긴다)'
    if drops:
        return '확인', f'24시간 {drops}번 끊김({by}) · 망 끊김 알림 {prof}번'
    if prof > LINK_LIMIT:
        return '확인', f'랜선 끊김 0 · 망 끊김 알림 {prof}번 (와이파이가 끊겼을 수 있음)'
    return '정상', f'24시간 끊김 0 · 망 끊김 알림 {prof}번 (랜카드 {", ".join(nic)})'


def remote_and_link():
    got = ps_json(REMOTE_PS, timeout=90)
    row('클로드', '휴대폰 원격 실행 파일', *remote_row(got[0] if got else None))
    got = ps_json(LINK_PS, timeout=120)
    row('PC', '랜선 끊김(24시간)', *link_row(got[0] if got else None, datetime.datetime.now(datetime.timezone.utc)))


def battery_row(entries, full):
    """(상태, 설명). entries = [(시각, 초, 전원 꽂힘, 줄어든 mWh)], full = 가득 찼을 때 mWh.
    꽂힌 채 30분 넘게 켜져 있었는데 10% 넘게 줄면 충전기가 약하거나 헐거운 것 — 윈도우의 '충전 중' 표시는 줄고 있을 때도 켜져 있었다(노트북 12-23 · 12-26)."""
    bad = [(t, s, d) for t, s, ac, d in entries if ac and s >= 1800 and d >= full * 0.1]
    if not bad:
        return '정상', '꽂힌 채로 줄어든 적 없음'
    t, s, d = bad[-1]
    return '확인', f'3일 안 {len(bad)}번 꽂힌 채로 줄어듦 — 마지막 {t[5:16].replace("T", " ")} 부터 {s / 60:.0f}분에 {d / full:.0%} — 충전기 · 꽂은 자리 확인'


def battery():
    f = Path(tempfile.gettempdir()) / f'pc-check-battery-{os.getpid()}.xml'
    run(['powercfg', '/batteryreport', '/xml', '/duration', '3', '/output', str(f)], timeout=60)
    if not f.exists():
        return   # 배터리 없는 PC
    try:
        root = ET.fromstring(f.read_bytes())
    finally:
        f.unlink()
    tag = lambda n: [e for e in root.iter() if e.tag.split('}')[-1] == n]
    full = sum(int(c.text) for b in tag('Battery') for c in b if c.tag.split('}')[-1] == 'FullChargeCapacity')   # 같은 이름이 지난 기록 칸에도 있어 배터리 칸 것만
    if not full:
        return
    use = [(e.get('LocalTimestamp'), int(e.get('Duration')) / 1e7, e.get('Ac') == '1', int(e.get('Discharge') or 0))
           for e in tag('UsageEntry') if e.get('EntryType') == 'Active']
    row('PC', '배터리(꽂힌 채 줄었나, 3일)', *battery_row(use, full))


def office():
    state = Path(os.environ.get('LOCALAPPDATA', '')) / 'foodbell-sije' / 'state-sije-admin.json'
    if not state.exists():
        row('사무실', 'PDF 프로그램', '정상', '이 PC 에서는 안 돎 (사무실 PC 만)')
        return
    mins = (time.time() - state.stat().st_mtime) / 60
    row('사무실', 'PDF 프로그램 살아 있나', '정상' if mins < 10 else '문제', f'마지막 차례 {mins:.0f}분 전 (5분마다)')
    procs = ps_json("Get-CimInstance Win32_Process -Filter \"Name='python.exe' OR Name='pythonw.exe'\" | Where-Object CommandLine -like '*office_agent*' | "
                    "ForEach-Object { [pscustomobject]@{p=$_.ProcessId; s=$_.CreationDate.ToString('o')} }")
    if procs:
        start = min(datetime.datetime.fromisoformat(p['s']).timestamp() for p in procs)
        src = (REPO / 'tools' / 'sije_web' / 'office_agent.py').read_text(encoding='utf-8')
        mods = {'office_agent'} | set(re.findall(r'from tools\.sije_web\.(\w+) import', src))
        for m in re.findall(r'from tools\.sije_web import ([\w, ]+)', src):
            mods |= {x.strip() for x in m.split(',')}
        newest = max((REPO / 'tools' / 'sije_web' / f'{m}.py').stat().st_mtime for m in mods if (REPO / 'tools' / 'sije_web' / f'{m}.py').exists())
        old = start < newest
        row('사무실', 'PDF 프로그램이 새 코드인가', '문제' if old else '정상',
            f'켜진 때 {datetime.datetime.fromtimestamp(start):%m-%d %H:%M} · 부르는 파일 {len(mods)}개 중 마지막 고침 {datetime.datetime.fromtimestamp(newest):%m-%d %H:%M}'
            + (' — 예약 작업 "푸드벨 시제 PDF" 를 껐다 켜야 함' if old else ''))
    else:
        row('사무실', 'PDF 프로그램이 새 코드인가', '문제', 'office_agent 가 돌고 있지 않음')
    log = state.parent / 'agent.log'
    lines = log.read_text(encoding='utf-8', errors='replace').splitlines() if log.exists() else []
    row('사무실', 'agent.log 오류(최근 24시간)', *agent_log_row(lines, datetime.datetime.now()))
    for t in ps_json("Get-ScheduledTask | Where-Object { $_.TaskName -like '*푸드벨*' } | ForEach-Object { $i = $_ | Get-ScheduledTaskInfo; "
                     "[pscustomobject]@{n=$_.TaskName; s=[string]$_.State} }"):
        row('사무실', f'예약 작업 {t["n"]}', '정상' if t['s'] == 'Running' else '확인', t['s'])
    n8n = http('http://127.0.0.1:5678/healthz')
    row('사무실', 'n8n', '정상' if n8n[0] == 200 else '확인', 'healthz 200' if n8n[0] == 200 else f'응답 없음 ({n8n[1]}) — 10분마다 스스로 켜짐')
    sys.path.insert(0, str(REPO))
    from tools.sije_web import fsdb, pdf_sync
    from tools.sije_web.office_agent import WORK_ROOT
    today = datetime.date.today()
    bk = [WORK_ROOT / '백업' / f'{d} 시제행사 백업.xlsx' for d in (today, today - datetime.timedelta(days=1))]
    row('사무실', '백업 엑셀', '정상' if any(p.exists() for p in bk) else '문제', next((p.name for p in bk if p.exists()), '오늘 · 어제 것이 없음'))
    db = fsdb.open_db(fsdb.KEY_PROD)
    events = [(d.id, d.to_dict()) for d in db.collection('events').stream()]
    tg = pdf_sync.targets(WORK_ROOT, events)   # 겹치는 이름을 가른 뒤의 자리(기록장 #95)
    want = set(tg.values())
    have = set((WORK_ROOT / f'{pdf_sync.SEASON}년 PDF (휴대폰용)').rglob('*.pdf'))
    now = datetime.datetime.now(datetime.timezone.utc)
    recent = {tg[id] for id, ev in events if id in tg and ev.get('updatedAt') and now - ev['updatedAt'] < PDF_RECENT}
    row('사무실', 'PDF = 날짜 있는 행사', *pdf_row(len(want), len(have), len(want - have), len((want - have) - recent), len(have - want)))


PDF_RECENT = datetime.timedelta(hours=3)   # 이보다 최근에 고친 행사의 PDF 는 그리는 중일 수 있다 — 인쇄 묶음 44개를 옮기면 한두 시간 걸린다
PDF_STUCK_LIMIT = 3                        # 오래된 행사의 없는 PDF 가 이보다 많으면 '문제'


def pdf_row(n_want, n_have, miss, stuck, extra):
    """(상태, 설명). stuck = 없는 PDF 가운데 PDF_RECENT 넘게 안 고친 행사 것 — 기다려도 생기지 않는다.
    12-02 사무실: 132 중 126 이 사흘째 없었는데 '확인 · 방금 고쳤으면 5분 뒤 다시' 로 떠서 기다릴 일로 읽혔다(기록장 #172)."""
    detail = f'행사 {n_want} · PDF {n_have}'
    if stuck > PDF_STUCK_LIMIT:
        return '문제', (detail + f' · 없는 PDF {miss}(그중 {PDF_RECENT.seconds // 3600}시간 넘게 안 고친 행사 {stuck}) · 남는 PDF {extra}'
                        ' — 기다릴 일 아님: PDF 프로그램이 새 코드면 다음 차례(한 시간 안)에 다시 그린다(많으면 몇 시간). 원드라이브 휴지통도 확인')
    if miss or extra:
        return '확인', detail + f' · 없는 PDF {miss} · 남는 PDF {extra} (방금 고쳤으면 5분 뒤 다시)'
    return '정상', detail


def rules_verdict(live, head, hist, outside='문제'):
    """(상태, 설명). live = 올라간 규칙, head = 저장본(HEAD), hist = [(짧은 번호, 날짜, 내용)] 최근 것부터.
    다르면 어느 쪽이 움직였는지 가른다 — 저장본이 앞선 것(올리기 기다림)과 바깥(콘솔)에서 고친 것은 반대 상황이다(기록장 #120)."""
    norm = lambda t: t.replace('\r\n', '\n').strip()
    if norm(live) == norm(head):
        return '정상', ''
    for h, day, text in hist:
        if norm(text) == norm(live):
            d = list(difflib.unified_diff(norm(text).splitlines(), norm(head).splitlines(), lineterm='', n=0))
            add = sum(l.startswith('+') and not l.startswith('+++') for l in d)
            rem = sum(l.startswith('-') and not l.startswith('---') for l in d)
            return '확인', f'실제 = 저장소 {h} 판({day}) · 저장본이 +{add}줄 -{rem}줄 앞섬 — 올리기 기다림'
    return outside, '저장소 어느 판과도 다름 — 콘솔에서 고쳤을 수 있음'


def rules_history(n=30):
    _, out, _ = git(REPO, 'log', '--format=%h %as', '-n', str(n), '--', 'firestore.rules')
    hist = []
    for line in out.splitlines():
        h, day = line.split(' ', 1)
        hist.append((h, day, git(REPO, 'show', f'{h}:firestore.rules')[1]))
    return hist


def rules():
    try:
        from tools.sije_web import fsdb  # noqa: F401 — 불러오면 윈도우 인증서를 합친다(백신이 보안 연결을 검사하는 노트북, 기록장 #81)
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2 import service_account
    except Exception as e:
        row('저장소 규칙', '실제 · 시험 = 저장소 파일', '확인', f'부품을 못 불러 건너뜀 ({type(e).__name__})')
        return
    repo = subprocess.run(['git', '-C', str(REPO), 'show', 'HEAD:firestore.rules'], capture_output=True).stdout.decode('utf-8')
    norm = lambda t: t.replace('\r\n', '\n').strip()
    for name, key in (('실제', KEYS / 'sije-admin.json'), ('시험', KEYS / 'sije-test-admin.json')):
        if not key.exists():
            row('저장소 규칙', name, '확인', f'열쇠 {key.name} 이 없어 건너뜀')
            continue
        project = json.loads(key.read_text(encoding='utf-8'))['project_id']
        s = AuthorizedSession(service_account.Credentials.from_service_account_file(str(key), scopes=['https://www.googleapis.com/auth/cloud-platform']))
        base = 'https://firebaserules.googleapis.com/v1/'
        rs = s.get(base + s.get(f'{base}projects/{project}/releases/cloud.firestore').json()['rulesetName']).json()
        live = rs['source']['files'][0]['content']
        state, why = rules_verdict(live, repo, rules_history() if norm(live) != norm(repo) else [], '확인' if name == '시험' else '문제')
        row('저장소 규칙', f'{name} 프로젝트 = 저장소 파일', state, f'올린 때 {rs.get("createTime", "")[:16]}' + (f' — {why}' if why else ''))


# ---------------------------------------------------------------- 7. 시험 (--tests)
def tests():
    js = sorted(glob.glob(str(REPO / 'tools' / 'sije_web' / 'js-tests' / '*.test.mjs')))
    _, out, err = run(['node', '--test', *js], timeout=300)   # 폴더를 주면 0개 돌고 '실패 1' — 파일을 하나하나 준다
    n = dict(re.findall(r'ℹ (tests|pass|fail) (\d+)', out + err))
    row('시험', 'JS', '정상' if n.get('fail') == '0' and n.get('tests', '0') != '0' else '문제', f'{n.get("pass")}/{n.get("tests")} 통과')
    print('   파이썬 시험 전체 — 15분쯤 걸린다 …', flush=True)
    _, out, _ = run([sys.executable, '-X', 'utf8', '-m', 'pytest', str(REPO / 'tools' / 'sije_web' / 'tests'), '-q', '-p', 'no:cacheprovider'], timeout=3600)
    tail = [l for l in out.splitlines() if re.search(r'passed|failed|^FAILED|^ERROR', l)]
    row('시험', '파이썬', '문제' if any('failed' in l or l.startswith(('FAILED', 'ERROR')) for l in tail) else '정상', ' / '.join(tail[-4:]))


def main():
    ap = argparse.ArgumentParser(description='이 PC 점검 — 읽기만 한다')
    ap.add_argument('--tests', action='store_true', help='시험 전체도 돌린다 (15분쯤)')
    a = ap.parse_args()
    t0 = time.time()
    steps = [pc_and_repos, claude_setup, claude_tools, memory_and_locale, python_and_keys, desktop, site, office, shutdowns, battery, remote_and_link, rules] + ([tests] if a.tests else [])
    for step in steps:
        try:
            step()
        except Exception as e:   # 한 항목이 멈춰도 나머지는 본다
            row('점검', step.__name__, '문제', f'점검 자체가 멈춤 — {type(e).__name__}: {e}')
    look = [r for r in rows if r[0] != '정상']
    print(f'\n=== 끝 ({time.time() - t0:.0f}초) — 정상 {len(rows) - len(look)} · 확인 {sum(r[0] == "확인" for r in look)} · 문제 {sum(r[0] == "문제" for r in look)}')
    for state, group, name, detail in look:
        print(f'{state}  [{group}] {name} — {detail}')
    sys.exit(1 if any(r[0] == '문제' for r in rows) else 0)


if __name__ == '__main__':
    main()
