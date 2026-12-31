#!/usr/bin/env python3
"""세션 사무실: 이 컴퓨터의 Claude Code 세션을 사무실처럼 보여 주는 로컬 화면.

실행:  python3 office.py            (끄기: Ctrl+C 또는 터미널 닫기)
옵션:  --port 4777  --hours 24  --no-open  --demo

- 세션 기록(~/.claude/projects)과 Git 상태를 읽기만 합니다. 설정도 고치지 않습니다.
- 유니티 차례표(unity-turn 플러그인)가 켜져 있으면 그 표(~/.session-office)를 읽어 그대로 보여 줍니다. 켜고 끄는 건 Claude Code에서 합니다.
- 보는 동안에는 AI를 부르지 않으므로 토큰이 들지 않습니다. 앱에서 지시를 보내면 그때부터는 평소처럼 듭니다.
- 유니티 차례는 세션끼리 주고받은 메시지('Editor 비었음' 등)와 unity 명령 기록, 켜져 있는 에디터 목록(ps)을 보고 압니다.
- 세션 제목과 번호는 데스크톱 앱이 적어 둔 파일(claude-code-sessions)에서도 읽습니다.
- 남은 사용량은 'claude -p "/usage"' 가 알려 주는 값을 5분마다 읽습니다. 값이 없으면 Claude Code가 ~/.claude.json 에
  저장해 둔 사용량 항목만 읽습니다. 로그인 정보는 읽지 않습니다.
- '앱에서 열기'를 누르면 'claude --desktop --resume' 으로 그 세션을 엽니다.
- 이 컴퓨터(127.0.0.1)에서만 열리고, 세션 내용을 밖으로 보내지 않습니다.
"""
import argparse, errno, json, mmap, os, re, secrets, select, shutil, subprocess, sys, threading, time, webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
TAIL = 512 * 1024
QUICK = {"Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Glob", "Grep", "LS", "TodoWrite"}
ASKS = {"AskUserQuestion", "ExitPlanMode"}
ENV = dict(os.environ, GIT_OPTIONAL_LOCKS="0", LC_ALL="C.UTF-8")


# ---------- 유니티 차례표 읽기 (unity-turn 플러그인이 적는 표. 여기서는 읽기만 한다) ----------
BOX = Path(os.environ.get("SESSION_OFFICE_HOME") or Path.home() / ".session-office")
WHY = {"user": "사용자가 멈춤", "rate_limit": "사용량 한도", "ended": "세션이 닫힘", "idle": "차례를 쥔 채 쉬는 중"}


def table_on():
    return (BOX / "on").exists()


def tables():
    """{본 폴더: 표}"""
    out = {}
    for p in (BOX / "tables").glob("*.json"):
        try:
            d = json.loads(p.read_text("utf-8"))
            out[d["main"]] = dict(dict(holder=None, queue=[], log=[], note=None, seen={}), **d)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return out


def awake(t, q, now):
    """차례가 왔다고 알릴 수 있는 세션인지."""
    if q["sid"] == "me":
        return True
    if not q.get("pid"):
        return now - t["seen"].get(q["sid"], 0) < 150
    try:
        os.kill(int(q["pid"]), 0)
    except PermissionError:
        pass
    except (OSError, ValueError):
        return False
    return True


def playing(main):
    """에디터가 플레이 중인지 묻는다. 상태만 읽는 명령이다."""
    path = str(Path.home() / ".unity/bin") + os.pathsep + os.environ.get("PATH", "")
    exe = shutil.which("unity", path=path)
    try:
        out = subprocess.run([exe, "command", "editor", "status", "--result-only", "--timeout", "4"], cwd=main, env=dict(os.environ, PATH=path), capture_output=True, timeout=6, stdin=subprocess.DEVNULL).stdout.decode("utf-8", "replace")
        d = json.loads(out[out.index("{"):out.rindex("}") + 1])
        return (d.get("result") or d).get("playMode") not in (None, "stopped")
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return False


# ---------- 세션 기록 읽기 ----------
def lines_of(path, size):
    """파일 끝부분만 읽어 JSON 줄을 돌려준다."""
    with open(path, "rb") as f:
        if size > TAIL:
            f.seek(size - TAIL)
            f.readline()
        for raw in f:
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if isinstance(d, dict):
                yield d


def last_label(path, kind, key):
    """긴 기록에서도 마지막 제목을 빨리 찾는다."""
    try:
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            for pat in (b'"type":"%s"' % kind, b'"type": "%s"' % kind):
                at = m.rfind(pat)
                while at >= 0:
                    a = m.rfind(b"\n", 0, at) + 1
                    b = m.find(b"\n", at)
                    try:
                        d = json.loads(m[a:b if b >= 0 else len(m)])
                        if d.get("type") == kind.decode() and d.get(key):
                            return str(d[key])
                    except ValueError:
                        pass
                    at = m.rfind(pat, 0, a)
    except (OSError, ValueError):
        pass
    return ""


def first_entries(path, n=40):
    out = []
    try:
        with open(path, "rb") as f:
            for _, raw in zip(range(n), f):
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    out.append(d)
    except OSError:
        pass
    return out


def stamp(s):
    if not s:
        return 0
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0


def short(s, n=90):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def blocks(d):
    c = (d.get("message") or {}).get("content") if isinstance(d.get("message"), dict) else None
    if isinstance(c, str):
        return [{"type": "text", "text": c}]
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


def prompt_text(d):
    if d.get("type") != "user" or d.get("isMeta") or d.get("isCompactSummary"):
        return ""
    t = " ".join(b.get("text", "") for b in blocks(d) if b.get("type") == "text").strip()
    return "" if t.startswith("<") or t.startswith("[Request interrupted") or "<cross-session-message" in t else t


def doing_text(name, i):
    i = i if isinstance(i, dict) else {}
    f = os.path.basename(str(i.get("file_path") or i.get("notebook_path") or i.get("path") or ""))
    if name in ("Edit", "MultiEdit", "NotebookEdit"):
        return f"{f} 고치는 중"
    if name == "Write":
        return f"{f} 쓰는 중"
    if name == "Read":
        return f"{f} 읽는 중"
    if name in ("Grep", "Glob", "LS"):
        return "코드에서 찾는 중"
    if name in ("Bash", "PowerShell"):
        return short(i.get("description") or "명령 실행 중", 60)
    if name in ("Agent", "Task"):
        return "직원에게 맡김: " + short(i.get("description") or "", 50)
    if name in ("WebSearch", "WebFetch"):
        return "웹에서 찾아보는 중"
    if name == "TodoWrite" or name.startswith("Task"):
        return "할 일 정리 중"
    if name == "AskUserQuestion":
        q = i.get("questions")
        q = q[0].get("question") if isinstance(q, list) and q and isinstance(q[0], dict) else i.get("question")
        return short(q or "질문이 있어요", 120)
    if name == "ExitPlanMode":
        return "계획을 확인해 주세요"
    if name.startswith("mcp__"):
        part = name.split("__")
        return f"{part[1] if len(part) > 1 else '연결 도구'} 쓰는 중"
    return short(name, 40) + " 쓰는 중"


# ---------- 유니티 ----------
UNITY_APP = re.compile(r"/Unity\.app/Contents/MacOS/Unity(?=\s|$)|/Editor/Unity(?=\s|$)")
UNITY_TOOL = re.compile(r"unity|coplay|ai-game-developer", re.I)
UNITY_CMD = re.compile(r"(?:^|[;&|(]\s*|\b(?:time|nice(?: -n ?\d+)?|timeout \S+)\s+)(?:\S*/)?unity(?:-cli)?\s+([^;&|<>\n]*)", re.I | re.M)
UNITY_LOOK = re.compile(r"\b(?:status|list|help|version|logs?)\b|^-", re.I)          # 상태만 보는 명령은 쓰는 것으로 치지 않는다


EDITOR = re.compile(r"editor|에디터|유니티|비었음", re.I)
FREE = re.compile(r"비었음|비었습니다|비었어요|비웠|비어 있습니다|비워 ?두었|비워 ?뒀")
NOT_FREE = re.compile(r"보내|알려|기다|받은|들은|들으|소식|비었음[」』\"'”]?(?:을|이라|만|은)|비우시면|비면")
OTHER = re.compile(r"세션(?:이|은|의) ")
START = re.compile(r"(?:지금|이제|부터).{0,40}?(?:editor|에디터|유니티).{0,20}?(?:씁니다|쓰겠|쓸게요|쓰고 있습니다|사용합니다|시작)", re.I)
NOT_START = re.compile(r"다음|뒤에|끝나|세션(?:이|은) |이미")
WAIT = re.compile(r"다음.{0,8}(?:제|저|내)(?:가|는|\s)|제 ?차례|(?:제가|저는|저도).{0,40}기다리고 있(?:습|어|고)|^\s*기다리고 있(?:습|어)|(?:비우시면|비면|끝나시면|끝나면|끝나서).{0,60}(?:보내|알려) ?주|뒤로 서겠|(?:받은|들은) 뒤에만")
QUIT = re.compile(r"(?:쓸|쓰실) 일이? ?(?:은 )?없|더 쓰지 않|더 안 씁|쓰지도? 않고 차례")


def body_of(text):
    """다른 세션이 보낸 말의 (보낸 세션, 이름, 내용). 아니면 None."""
    m = re.search(r'<cross-session-message([^>]*)>\s*(.*?)\s*(?:<artifact-content|</cross-session-message>)', text, re.S)
    if not m:
        return None
    a = dict(re.findall(r'([\w-]+)="([^"]*)"', m[1]))
    return a.get("from") or a.get("from-session") or "", a.get("from-name") or "", m[2]


def plan_of(text):
    """'외형 몇 분 → 무기 10분 → 한복 20분' 처럼 정해 둔 순서."""
    for s in re.split(r"(?<=[.!?。])\s+|\n+", text.split("<artifact-content")[0]):
        if s.count("→") and re.search(r"차례|순서|\d+ ?분", s) and not re.search(r"\dGB", s):
            return short(re.sub(r"^.*?(?:차례는|순서는)\s*(?:이렇습니다:?)?\s*", "", s).rstrip("."), 160)
    return ""


def eta_of(text):
    m = re.search(r"(\d+)\s*(분|시간)", text)
    return int(m[1]) * (60 if m[2] == "분" else 3600) if m else 0


def turn_of(text):
    """세션끼리 주고받은 말에서 유니티 차례를 읽는다: free(비움) start(시작) wait(기다림) quit(안 씀)"""
    text = text.split("<artifact-content")[0]
    if not EDITOR.search(text):
        return ""
    got = set()
    for s in re.split(r"(?<=[.!?。])\s+|\n+", text):
        m = FREE.search(s)
        if m and not NOT_FREE.search(s) and not OTHER.search(s[:m.start()]):
            got.add("free")
        if START.search(s) and not NOT_START.search(s):
            got.add("start")
        if WAIT.search(s):
            got.add("wait")
        if QUIT.search(s):
            got.add("quit")
    return next((k for k in ("free", "start", "wait", "quit") if k in got), "")


def turns(events, now):
    """(때, 누구, 무엇, 말) 목록에서 지금 쥔 세션, 기다리는 세션, 지난 차례를 정리한다."""
    cur, queue, log, seen = None, {}, [], {}

    def close(end, freed):
        cur["end"], cur["freed"] = end, freed
        log.append(cur)

    for t, who, kind, text in sorted(events, key=lambda e: e[0]):
        if kind != "use" and t - seen.get((who, kind), -1e9) < 180:       # 같은 말을 여러 세션에 보낸 것은 한 번으로 센다
            continue
        seen[(who, kind)] = t
        if kind in ("use", "start"):
            if not cur or cur["who"] != who:
                back = kind == "use" and log and log[-1]["who"] == who and log[-1]["freed"] and t - log[-1]["end"] < 60
                if back:                                                   # 비웠다고 말한 직후의 마무리 명령은 새 차례가 아니다
                    continue
                if cur:
                    close(cur["used"], False)
                cur = dict(who=who, start=t, used=t, eta=0)
            cur["used"] = t
            if kind == "start" and eta_of(text):
                cur["eta"] = t + eta_of(text)
            queue.pop(who, None)
        elif kind == "free":
            queue.pop(who, None)
            if cur and cur["who"] == who:
                close(t, True)
                cur = None
            else:
                last = next((x for x in reversed(log) if x["who"] == who), None)
                if last and not last["freed"]:
                    last["end"], last["freed"] = t, True
                elif not last:
                    log.append(dict(who=who, start=0, used=t, eta=0, end=t, freed=True))
        elif kind == "wait" and not (cur and cur["who"] == who):
            queue.setdefault(who, t)
        elif kind == "quit":
            queue.pop(who, None)
    return cur, [(w, t) for w, t in queue.items() if now - t < 3 * 3600], log


def uses_unity(name, i):
    part = name.split("__")
    if part[0] == "mcp" and len(part) > 1:
        return bool(UNITY_TOOL.search(part[1]))
    cmd = str(i.get("command") or "") if name == "Bash" and isinstance(i, dict) else ""
    return "/MacOS/Unity" in cmd or any(not UNITY_LOOK.search(x) for x in UNITY_CMD.findall(cmd))


def editors_in(text):
    """프로세스 목록에서 켜져 있는 유니티 에디터를 찾는다. [(pid, 프로젝트 폴더, 화면 없이 도는지)]"""
    out = []
    for line in text.splitlines():
        m = re.match(r"\s*(\d+)\s+(.*)", line)
        if not m or not UNITY_APP.search(m[2]) or "AssetImportWorker" in m[2]:
            continue
        args = m[2][UNITY_APP.search(m[2]).end():]
        f = re.search(r"\s-projectpath[\s=]+(\"[^\"]+\"|.+?)(?=\s+-[a-zA-Z]|\s*$)", args, re.I)
        out.append((m[1], f[1].strip('"').rstrip("/") if f else "", bool(re.search(r"\s-batchmode\b", args, re.I))))
    return out


def same(p):
    p = os.path.realpath(p)
    return p.lower() if sys.platform == "darwin" else p


def read_log(path, size, sub=False):
    """기록 하나를 상태로 바꾼다. 형식이 바뀌어도 멈추지 않게 없는 값은 건너뛴다."""
    pending, cwd, branch, prompt, last_kind, last_ts, stop, doing, said = {}, "", "", "", "", 0, "", "", ""
    unity = 0
    for d in lines_of(path, size):
        if d.get("type") not in ("user", "assistant") or (d.get("isSidechain") and not sub):
            continue
        cwd, branch = d.get("cwd") or cwd, d.get("gitBranch") or branch
        last_ts = stamp(d.get("timestamp")) or last_ts
        p = prompt_text(d)
        if p:
            prompt, pending = p, {}
        interrupted = False
        for b in blocks(d):
            if b.get("type") == "tool_use":
                name = str(b.get("name") or "")
                pending[b.get("id")] = name
                doing = doing_text(name, b.get("input"))
                if uses_unity(name, b.get("input")):
                    unity = last_ts
            elif b.get("type") == "tool_result":
                pending.pop(b.get("tool_use_id"), None)
            elif b.get("type") == "text":
                t = str(b.get("text") or "")
                interrupted |= t.startswith("[Request interrupted")
                if d["type"] == "assistant" and t.strip():
                    said = t
        last_kind = "stopped" if interrupted else d["type"]
        if interrupted:
            pending = {}
        stop = (d.get("message") or {}).get("stop_reason") or "" if d["type"] == "assistant" else ""
    return dict(pending=pending, cwd=cwd, branch=branch, prompt=prompt, kind=last_kind,
                ts=last_ts, stop=stop, doing=doing, said=said, unity=unity)


def state_of(r, mtime, cli=None, off_after=3 * 3600):
    """working / waiting / done / off, 그리고 추정인지."""
    age = time.time() - max(r["ts"], 0 if r["ts"] else mtime)
    names = set(r["pending"].values())
    if names & ASKS:
        return ("waiting", False) if age < 24 * 3600 else ("off", False)
    if cli == "waiting":
        return "waiting", False
    if cli == "busy":
        return "working", False
    if names:
        if names <= QUICK and 30 < age < 6 * 3600:
            return "waiting", True          # 금방 끝날 일이 멈춰 있으면 허락을 기다리는 것으로 본다
        return ("working", False) if age < 1800 else ("off", False)
    if r["kind"] == "user" and age < 600:
        return "working", False
    if r["kind"] == "assistant" and r["stop"] not in ("end_turn", "stop_sequence", "max_tokens", "refusal") and age < 120:
        return "working", False
    return ("done", False) if age < off_after else ("off", False)


# ---------- Git ----------
def git(root, *a, timeout=20):
    try:
        p = subprocess.run(["git", "-C", root, *a], capture_output=True, timeout=timeout, env=ENV, stdin=subprocess.DEVNULL)
        return p.stdout.decode("utf-8", "replace") if p.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def base_of(root):
    ref = git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").strip()
    for r in [ref, "origin/main", "origin/master", "main", "master"]:
        if r:
            b = git(root, "merge-base", "HEAD", r).strip()
            if b:
                return b
    return "HEAD"


def changed(root):
    """기본 브랜치에서 갈라진 뒤 바뀐 파일(커밋 안 한 것 포함)."""
    out = git(root, "diff", "--name-only", "-z", base_of(root)) + git(root, "ls-files", "-o", "--exclude-standard", "-z")
    fs = {f for f in out.split("\0") if f and not f.startswith(".claude/worktrees/")}
    fs = {f for f in fs if not (f.endswith(".meta") and f[:-5] in fs)}   # 유니티 .meta 는 본 파일로 합친다
    return sorted(fs)[:500]


def all_claude():
    """터미널용 claude, 없으면 데스크톱 앱 안에 들어 있는 것을 찾는다."""
    spots = [Path.home() / ".local/bin/claude", Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude")]
    app = Path.home() / "Library/Application Support/Claude/claude-code"
    if app.is_dir():
        spots += sorted([*app.glob("*/claude"), *app.glob("*/claude.app/Contents/MacOS/claude")], key=lambda p: p.stat().st_mtime, reverse=True)
    found = [shutil.which("claude")] + [str(p) for p in spots if p.is_file()]
    return list(dict.fromkeys(f for f in found if f))


def find_claude():
    return next(iter(all_claude()), None)


def in_terminal(cmd, wait):
    """터미널에서만 도는 명령을 가짜 터미널에 붙여 돌린다. (끝난 코드, 나온 글)"""
    import pty
    top, sub = pty.openpty()
    p = subprocess.Popen(cmd, stdin=sub, stdout=sub, stderr=sub, cwd=str(Path.home()), start_new_session=True)
    os.close(sub)
    out, end = b"", time.time() + wait
    while time.time() < end:
        if select.select([top], [], [], .3)[0]:
            try:
                got = os.read(top, 4096)
            except OSError:
                break
            if not got:
                break
            out += got
        elif p.poll() is not None:
            break
    try:
        p.wait(3)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
    os.close(top)
    return p.returncode, re.sub(r"\x1b\[[\d;?]*[a-zA-Z]", "", out.decode("utf-8", "replace")).strip()


def limit_name(kind, extra=""):
    if kind == "session":
        return "5시간 한도"
    return "이번 주 한도" if not extra or "all" in extra.lower() else f"이번 주 {extra.replace(' only', '')}"


def read_usage(text):
    """'Current session: 23% used · 1h of 5h · resets Dec 12, 3:30pm (Asia/Seoul)' 같은 글을 읽는다. 여러 줄로 나뉘어 있어도 된다."""
    rows = []
    for m in re.finditer(r"Current (session|week)[ \t]*(?:\(([^)\n]*)\))?((?:(?!Current (?:session|week)).){1,300})", text, re.S | re.I):
        used = re.search(r"([\d.]+)\s*%\s*(used|left|remaining)", m[3], re.I)
        if used:
            n = float(used[1])
            t = re.search(r"resets\s+(?:at\s+)?([^\n(]+)", m[3][used.end():], re.I)
            rows.append(dict(name=limit_name(m[1].lower(), m[2] or ""), left=max(0, round(100 - n if used[2].lower() == "used" else n)), reset=when(t[1].strip(" ·")) if t else ""))
    return rows


def saved_usage():
    """Claude Code가 마지막으로 받아 둔 사용량. ~/.claude.json 에서 이 항목만 꺼내 읽는다. (받은 시각, 줄들)"""
    for f in ([HOME / ".claude.json"] if os.environ.get("CLAUDE_CONFIG_DIR") else [Path.home() / ".claude.json", HOME / ".claude.json"]):
        try:
            d = json.loads(f.read_text("utf-8")).get("cachedUsageUtilization")
            use, at = d["utilization"], d["fetchedAtMs"] / 1000
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        rows = []
        for key, name in (("five_hour", limit_name("session")), ("seven_day", limit_name("week"))):
            w = use.get(key) if isinstance(use, dict) else None
            if not isinstance(w, dict) or not isinstance(w.get("utilization"), (int, float)):
                continue
            end = stamp(w.get("resets_at"))
            if end and end < time.time():            # 이미 다시 채워진 한도의 옛 값은 보여 주지 않는다
                continue
            rows.append(dict(name=name, left=max(0, round(100 - w["utilization"])), reset=clock(end) if end else ""))
        if rows:
            return at, rows
    return 0, []


def clock(t):
    d = datetime.fromtimestamp(t)
    return f"{d.month}월 {d.day}일 {'오전' if d.hour < 12 else '오후'} {d.hour % 12 or 12}" + (f":{d.minute:02}" if d.minute else "시")


def usage_now():
    """남은 사용량을 읽는다. (줄들, 받은 시각, 못 읽은 이유, 시도한 기록)"""
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}   # 있으면 구독 대신 API 키로 답한다
    log, said = [], ""
    for exe in all_claude():
        for extra in (["--safe-mode", "--no-session-persistence"], []):
            cmd = [exe, "-p", "/usage", *extra]
            try:
                p = subprocess.run(cmd, capture_output=True, timeout=60, stdin=subprocess.DEVNULL, cwd=str(Path.home()), env=env)
                out = (p.stdout + b"\n" + p.stderr).decode("utf-8", "replace").strip()
            except (OSError, subprocess.SubprocessError) as e:
                out = type(e).__name__
            log.append((" ".join(cmd), out))
            rows = read_usage(out)
            if rows:
                return rows, time.time(), "", log
            said = said or out
            if "unknown option" not in out.lower():
                break
    at, rows = saved_usage()
    log.append(("저장된 값", f"{len(rows)}줄" if rows else "없음"))
    if rows:
        return rows, at, "", log
    if not log[:-1]:
        why = "claude 명령을 찾지 못했어요"
    elif re.search(r"/login|not logged in|invalid api key|authenticat", said, re.I):
        why = "claude가 로그인이 필요하다고 답했어요: " + short(said, 80)
    else:
        why = "한도 수치를 받지 못했어요. 터미널에서 claude를 열어 /usage 를 한 번 실행하면 보일 수 있어요"
    return [], 0, why, log


def when(s):
    """'Dec 12, 3:30pm' 을 '12월 12일 오후 3:30' 으로 바꾼다. 모르는 모양이면 그대로 둔다."""
    m = re.match(r"(?:([A-Z][a-z]{2})[a-z]*\.? (\d{1,2})(?:,| at)? )?(\d{1,2})(?::(\d\d))?\s*([ap]m)$", s.strip(), re.I)
    if not m:
        return short(s, 30)
    mon = "jan feb mar apr may jun jul aug sep oct nov dec".split()
    day = f"{mon.index(m[1].lower()) + 1}월 {m[2]}일 " if m[1] and m[1].lower() in mon else ""
    return f"{day}{'오전' if m[5].lower() == 'am' else '오후'} {m[3]}" + (f":{m[4]}" if m[4] else "시")


class Office:
    def __init__(self, hours):
        self.hours, self.logs, self.roots, self.trees, self.files = hours, {}, {}, {}, {}
        self.cli, self.cli_at, self.cli_bad = {}, 0, 0
        self.paths, self.usage = {}, {"rows": [], "at": 0, "why": "읽는 중이에요"}
        self.eds, self.eds_at, self.eds_cwd = None, 0, {}
        self.odd = {}
        self.scans, self.desk, self.desk_at, self.desk_seen = {}, {}, 0, {}
        self.state = {"demo": False, "ready": False, "now": time.time(), "sessions": []}

    def log(self, path, sub=False):
        st = path.stat()
        key, sig = str(path), (st.st_mtime_ns, st.st_size)
        hit = self.logs.get(key)
        if not hit or hit[0] != sig:
            r = read_log(path, st.st_size, sub)
            head = hit[1] if hit else None
            if not sub:
                r["title"] = last_label(path, b"custom-title", "customTitle") or last_label(path, b"ai-title", "aiTitle")
            r["first"] = head["first"] if head and head["first"] else next((p for p in map(prompt_text, first_entries(path)) if p), "")
            hit = self.logs[key] = (sig, r)
        return hit[1], st.st_mtime

    def editors(self):
        """켜져 있는 유니티 에디터. 프로세스 목록을 못 보면 None."""
        if time.time() - self.eds_at > 5:
            self.eds_at = time.time()
            try:
                p = subprocess.run(["ps", "-axww", "-o", "pid=,command="], capture_output=True, timeout=8, stdin=subprocess.DEVNULL)
                found = editors_in(p.stdout.decode("utf-8", "replace"))
                self.eds = [(pid, f or self.cwd_of(pid), quiet) for pid, f, quiet in found] if p.returncode == 0 else None
            except (OSError, subprocess.SubprocessError):
                self.eds = None
        return self.eds

    def cwd_of(self, pid):
        """실행 옵션에 폴더가 없으면 에디터가 열어 둔 폴더를 물어본다."""
        if pid not in self.eds_cwd:
            try:
                p = subprocess.run(["lsof", "-a", "-p", pid, "-d", "cwd", "-Fn"], capture_output=True, timeout=8, stdin=subprocess.DEVNULL)
                f = next((x[1:] for x in p.stdout.decode("utf-8", "replace").splitlines() if x.startswith("n")), "")
            except (OSError, subprocess.SubprocessError):
                f = ""
            self.eds_cwd[pid] = f if os.path.isdir(os.path.join(f, "Assets")) else ""
        return self.eds_cwd[pid]

    def scan(self, path):
        """기록 전체에서 유니티 차례와 관련된 줄만 모은다. 다음부터는 늘어난 부분만 읽는다."""
        size = path.stat().st_size
        at = self.scans.get(str(path))
        if not at or at["pos"] > size:
            at = self.scans[str(path)] = dict(pos=max(0, size - 48 * 1024 * 1024), use=[], said=[], heard=[])
        if at["pos"] == size:
            return at
        with open(path, "rb") as f:
            f.seek(at["pos"])
            for raw in f:
                if not raw.endswith(b"\n"):
                    break
                at["pos"] += len(raw)
                if not (b"cross-session-message" in raw or b"essage" in raw and b"tool_use" in raw or b"unity" in raw.lower()):
                    continue
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                t = stamp(d.get("timestamp")) if isinstance(d, dict) else 0
                if not t or d.get("type") not in ("user", "assistant"):
                    continue
                for b in blocks(d):
                    if b.get("type") == "tool_use":
                        name, i = str(b.get("name") or ""), b.get("input") if isinstance(b.get("input"), dict) else {}
                        if uses_unity(name, i):
                            at["use"].append(t)
                        elif re.search(r"(?:^|__)send_?message$", name, re.I) and isinstance(i.get("message"), str):
                            at["said"].append((t, str(i.get("to") or i.get("session_id") or ""), i["message"]))
                    elif b.get("type") == "text" and d["type"] == "user":
                        m = body_of(str(b.get("text") or ""))
                        if m:
                            at["heard"].append((t, *m))
        return at

    def desktop(self):
        """데스크톱 앱이 세션마다 적어 둔 번호와 제목. {기록 번호: (앱 번호, 제목)}"""
        if time.time() - self.desk_at > 30:
            self.desk_at = time.time()
            for f in (Path.home() / "Library/Application Support/Claude/claude-code-sessions").glob("*/*/local_*.json"):
                try:
                    m = f.stat().st_mtime
                    if self.desk_seen.get(f.name) == m:
                        continue
                    self.desk_seen[f.name] = m
                    d = json.loads(f.read_text("utf-8"))
                    if d.get("cliSessionId"):
                        self.desk[str(d["cliSessionId"])] = (f.stem, str(d.get("title") or ""))
                except (OSError, ValueError, AttributeError):
                    pass
        return self.desk

    def ids(self, scans, rooms):
        """메시지에 적힌 세션 번호(local_…)가 어느 기록인지 맞춘다."""
        out = {sid: v[0] for sid, v in self.desktop().items()}
        cut = lambda x: re.sub(r"\s+", " ", x)[:200].strip()
        sent = {}
        for sid, c in scans.items():
            for t, to, x in c["said"]:
                sent[cut(x)] = (sid, to)
        for sid, c in scans.items():
            for t, who, name, x in c["heard"]:
                hit = sent.get(cut(x))
                if hit and hit[0] != sid:
                    if who:
                        out.setdefault(hit[0], who)
                    if hit[1].startswith("local_"):
                        out.setdefault(sid, hit[1])
        by = {}
        for x in rooms:                                   # 그래도 모르면 제목이 똑같고 하나뿐일 때만 같은 세션으로 본다
            by.setdefault(x["title"], []).append(x["id"])
        for c in scans.values():
            for t, who, name, x in c["heard"]:
                hit = by.get(short(name, 60), []) if name else []
                if who and len(hit) == 1 and who not in out.values():
                    out.setdefault(hit[0], who)
        return out

    def unity(self, rooms, now):
        """에디터마다 지금 쥔 부서, 기다리는 부서, 지난 차례. 차례를 나눈 흔적이 없으면 에디터가 연 폴더로 짐작한다."""
        eds = self.editors()
        if eds is None:
            return None
        real = [x for x in rooms if x["id"] in self.paths]
        scans = {}
        for x in real:
            try:
                scans[x["id"]] = self.scan(self.paths[x["id"]])
            except OSError:
                pass
        ids = self.ids(scans, real)
        rid = {v: k for k, v in ids.items() if k in scans}
        names = {v[0]: v[1] for v in self.desktop().values()}
        since, groups, plans = now - self.hours * 3600, {}, {}
        for x in real:
            c, me = scans.get(x["id"]), ids.get(x["id"], x["id"])
            if not c:
                continue
            ev = groups.setdefault(x["main"], [])
            ev += [(t, me, "use", "") for t in c["use"] + ([x["unityAt"]] if x["unityAt"] else [])]
            for t, who, name, text in [(t, me, "", x) for t, _, x in c["said"]] + c["heard"]:
                if t < since or not EDITOR.search(text):
                    continue
                if name:
                    names.setdefault(who, name)
                kind = turn_of(text)
                if kind:
                    ev.append((t, who, kind, text))
                if plan_of(text) and t > plans.get(x["main"], (0,))[0]:
                    plans[x["main"]] = (t, who, plan_of(text))
        title = {x["id"]: x["title"] for x in rooms}
        state = {x["id"]: x["state"] for x in rooms}
        card = lambda who: dict(id=rid.get(who, who if who in title else ""), name=title.get(rid.get(who, who)) or short(names.get(who), 60) or "다른 세션")
        out, done = [], set()
        shown = tables() if table_on() else None
        for pid, path, quiet in eds + [("", main, False) for main in [m for m, ev in groups.items() if ev] + list(shown or [])]:
            top, main = self.root(path) if path else ("", "")
            top, main = top or path, main or path
            if not pid and main in done:
                continue
            done.add(main)
            cur, queue, log = turns([e for e in groups.get(main, []) if e[0] >= since], now)
            e = dict(open=bool(pid), main=main, table=False, name=os.path.basename(main) or "이름을 모르는 프로젝트", quiet=quiet, room="", who="", since=0, used=0, eta=0, stale=False, guess=False,
                     tracked=bool(cur or queue or log), queue=[dict(card(w), at=t) for w, t in queue], plan=None,
                     log=[dict(card(x["who"]), start=x["start"], end=x["end"], freed=x["freed"]) for x in log[-12:]][::-1])
            if main in plans and now - plans[main][0] < 6 * 3600:
                e["plan"] = dict(card(plans[main][1]), at=plans[main][0], text=plans[main][2])
            if cur:
                c = card(cur["who"])
                e.update(room=c["id"], who=c["name"], since=cur["start"], used=cur["used"], eta=cur["eta"],
                         stale=now - max(cur["used"], cur["eta"]) > 1800 and state.get(c["id"]) != "working")
            elif not e["tracked"]:
                mine = sorted((x for x in rooms if top and x["folder"] and same(x["folder"]) == same(top)), key=lambda x: (x["state"] == "empty", -x["since"]))
                if mine:
                    e.update(room=mine[0]["id"], who=mine[0]["title"], guess=len(mine) > 1)
            if shown is not None and os.path.isfile(os.path.join(main, "ProjectSettings/ProjectVersion.txt")):
                self.by_table(e, next((t for m, t in shown.items() if same(m) == same(main)), dict(holder=None, queue=[], log=[], note=None, seen={})), card, now)
            out.append(e)
        return out

    def by_table(self, e, t, card, now):
        """차례표가 켜져 있으면 짐작 대신 표에 적힌 그대로 보여 준다."""
        c = lambda x: dict(id="", name="직접 쓰기") if x["sid"] == "me" else dict(card(x["sid"]), **({} if card(x["sid"])["id"] else {"name": x["name"]}))
        h, n = t["holder"], t["note"]
        e.update(table=True, tracked=True, room="", who="", since=0, used=0, eta=0, stale=False, guess=False, plan=None, job="", stop=None, me=False, odd=self.odd.get(e["main"], ""),
                 note=dict(name=n["name"], text=n["text"], at=n["at"]) if n and n["text"] else None,
                 queue=[dict(c(q), at=q["at"], job=q["job"], asleep=not awake(t, q, now)) for q in t["queue"]],
                 log=[dict(c(x), start=x["start"], end=x["end"], freed=x["how"] != "given", how=x["how"], job=x["job"]) for x in t["log"][-12:]][::-1])
        if h:
            who = c(h)
            e.update(room=who["id"], who=who["name"], since=h["since"], used=h["used"], eta=h["eta"], job=h["job"], me=h["sid"] == "me",
                     stop=dict(h["stop"], text=WHY.get(h["stop"]["why"], "오류로 멈춤")) if h["stop"] else None)

    def watch(self):
        """표에는 비어 있는데 에디터가 플레이 중이면 알려 준다. 상태만 묻는 명령이라 토큰은 들지 않는다."""
        seen = {}
        while True:
            time.sleep(20)
            try:
                shown = tables()
                for e in (self.state.get("unity") or []) if table_on() else []:
                    if not (e["open"] and e["table"]):
                        continue
                    seen[e["main"]] = seen.get(e["main"], 0) + 1 if not (shown.get(e["main"]) or {}).get("holder") and playing(e["main"]) else 0
                    self.odd[e["main"]] = "차례를 잡은 세션이 없는데 에디터가 플레이 중이에요. 직접 켜신 게 아니면 차례표를 거치지 않은 세션일 수 있어요." if seen[e["main"]] > 1 else ""
            except Exception as x:
                print("에디터 상태를 묻다가 문제가 있었어요:", repr(x), file=sys.stderr)

    def board_state(self):
        """차례표가 켜져 있는지. 켜고 끄는 일은 Claude Code에서 한다."""
        on = table_on()
        try:
            last = (BOX / "errors.log").read_text("utf-8").strip().splitlines()[-1] if on else ""
        except (OSError, IndexError):
            last = ""
        return dict(on=on, installed=(HOME / "skills/unity-turn/turn.py").is_file(), error=last)

    def root(self, cwd):
        if cwd not in self.roots:
            top = git(cwd, "rev-parse", "--show-toplevel").strip() if os.path.isdir(cwd) else ""
            common = git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir").strip() if top else ""
            main = os.path.dirname(common) if common.endswith(".git") else top
            self.roots[cwd] = (top, main)
        return self.roots[cwd]

    def changes(self, root, every):
        at, fs = self.files.get(root, (0, []))
        if time.time() - at > every:
            fs = changed(root)
            self.files[root] = (time.time(), fs)
        return fs

    def ask_cli(self):
        """설치돼 있으면 'claude agents --json' 으로 답 대기 여부를 더 정확히 안다. 토큰은 들지 않는다."""
        if self.cli_bad > 2 or time.time() - self.cli_at < 10:
            return
        self.cli_at = time.time()
        exe = find_claude()
        try:
            p = subprocess.run([exe, "agents", "--json"], capture_output=True, timeout=8, stdin=subprocess.DEVNULL, cwd=str(Path.home()))
            self.cli = {str(e.get("sessionId")): e for e in json.loads(p.stdout) if isinstance(e, dict)}
            self.cli_bad = 0
        except Exception:
            self.cli, self.cli_bad = {}, self.cli_bad + 1

    def ask_usage(self):
        """남은 사용량. 모델을 부르지 않는 명령이라 토큰이 들지 않는다."""
        while True:
            try:
                rows, at, why, _ = usage_now()
            except Exception as e:                   # 사용량을 못 읽어도 사무실은 계속 돈다
                rows, at, why = [], 0, "사용량을 읽다가 멈췄어요: " + type(e).__name__
            if rows or not self.usage["rows"] or time.time() - self.usage["at"] > 3600:
                self.usage = {"rows": rows, "at": at or time.time(), "why": why}
            time.sleep(300 if rows else 60)

    def talk(self, sid):
        """부서에 들어갔을 때 보여 줄 최근 대화."""
        path, out = self.paths.get(sid), []
        if not path:
            return out
        for d in lines_of(path, path.stat().st_size):
            if d.get("isSidechain"):
                continue
            me = prompt_text(d)
            peer = body_of(" ".join(b.get("text", "") for b in blocks(d) if b.get("type") == "text")) if d.get("type") == "user" and not me else None
            if peer:
                out.append(dict(me=False, who=peer[1] or "다른 세션", text=short(peer[2], 600), at=stamp(d.get("timestamp"))))
                continue
            t = me or (" ".join(b.get("text", "") for b in blocks(d) if b.get("type") == "text").strip() if d.get("type") == "assistant" else "")
            if t:
                out.append(dict(me=bool(me), text=t[:1500] + ("…" if len(t) > 1500 else ""), at=stamp(d.get("timestamp"))))
        return out[-12:]

    def open_app(self, sid):
        """Claude 데스크톱 앱에서 그 세션을 연다."""
        if sid not in self.paths:
            return {"ok": False, "note": "그 세션을 찾지 못했어요."}
        exe, why = find_claude(), ""
        if exe:
            try:
                code, said = in_terminal([exe, "--desktop", "--resume", sid], 25)
                if code == 0:
                    return {"ok": True, "note": ""}
                why = " 알려 온 이유: " + short(said, 160) if said else ""
            except (OSError, ImportError, subprocess.SubprocessError):
                pass
        if sys.platform == "darwin" and subprocess.run(["open", "-a", "Claude"], capture_output=True).returncode == 0:
            return {"ok": True, "note": "앱은 열었지만 세션까지는 못 찾아갔어요. 왼쪽 목록에서 골라 주세요." + why}
        return {"ok": False, "note": "앱을 열지 못했어요. 앱에서 이 세션을 직접 열어 주세요." + why}

    def staff(self, path):
        out, now, self.team_unity = [], time.time(), 0
        folder = path.with_suffix("") / "subagents"
        for p in folder.glob("agent-*.jsonl") if folder.is_dir() else []:
            try:
                if now - p.stat().st_mtime > 1800:
                    continue
                r, mt = self.log(p, True)
            except OSError:
                continue
            meta = {}
            try:
                meta = json.loads(p.with_suffix("").with_suffix(".meta.json").read_text("utf-8"))
            except (OSError, ValueError):
                pass
            st, _ = state_of(r, mt)
            if st == "waiting":
                st = "working"
            if st == "off" or (st == "done" and now - r["ts"] > 600):
                continue
            self.team_unity = max(self.team_unity, r["unity"])
            out.append(dict(id=p.stem, role=short(meta.get("agentType") or "직원", 30),
                            job=short(meta.get("description") or r["first"], 70), state=st,
                            doing=r["doing"] if st == "working" else "맡은 일을 끝냈어요", since=r["ts"] or mt))
        return sorted(out, key=lambda a: (a["state"] != "working", -a["since"]))[:12]

    def refresh(self):
        self.ask_cli()
        now, found = time.time(), []
        for p in (HOME / "projects").glob("*/*.jsonl"):
            try:
                if ".orphaned-" not in p.name and now - p.stat().st_mtime < self.hours * 3600:
                    found.append((p.stat().st_mtime, p))
            except OSError:
                pass
        rooms, used = [], set()
        for _, p in sorted(found, reverse=True)[:16]:
            try:
                r, mt = self.log(p)
            except OSError:
                continue
            if not (r["prompt"] or r["first"]):
                continue
            c = self.cli.get(p.stem) or {}
            st, guess = state_of(r, mt, c.get("status"))
            top, main = self.root(r["cwd"]) if r["cwd"] else ("", "")
            team = self.staff(p)
            if st == "done" and any(a["state"] == "working" for a in team):
                st, guess = "working", False
            used.add(top)
            self.paths[p.stem] = p
            say = {"waiting": r["doing"] if not guess else r["doing"] + " 멈췄어요. 허락을 기다리는 것 같아요.",
                   "working": r["doing"] or "생각하는 중", "done": "멈춰 둔 상태예요" if r["kind"] == "stopped" else short(r["said"], 120) or "끝냈어요", "off": "쉬는 중"}[st]
            if st == "waiting" and not guess and not set(r["pending"].values()) & ASKS:
                say = {"permission prompt": "허락이 필요해요: " + r["doing"]}.get(c.get("waitingFor"), "답을 기다리고 있어요")
            rooms.append(dict(id=p.stem, main=main or r["cwd"], title=short(self.desktop().get(p.stem, ("", ""))[1] or r.get("title") or r["first"], 60), project=os.path.basename(main or r["cwd"]) or "폴더 없음",
                              branch=git(top, "branch", "--show-current").strip() if top and st != "off" else r["branch"],
                              folder=top or r["cwd"], state=st, guess=guess, say=say, ask=short(r["prompt"] or r["first"], 200),
                              since=r["ts"] or mt, staff=team, unityAt=max(r["unity"], self.team_unity), files=self.changes(top, 300 if st == "off" else 15) if top else []))
        # 세션이 없는데 바뀐 파일이 있는 워크트리(다른 도구가 쓰는 폴더일 수 있다)
        for main in {self.root(c)[1] for c in list(self.roots)} - {""}:
            at, ts = self.trees.get(main, (0, []))
            if now - at > 30:
                ts = [b.split("\n") for b in git(main, "worktree", "list", "--porcelain").split("\n\n") if b.strip()]
                self.trees[main] = (now, ts)
            for t in ts:
                path = t[0][9:]
                if path in used or not os.path.isdir(path) or "bare" in t:
                    continue
                fs = self.changes(path, 60)
                if fs and len(rooms) < 20:
                    br = next((x[18:] for x in t if x.startswith("branch refs/heads/")), "")
                    rooms.append(dict(id="tree:" + path, main=main, title=br or os.path.basename(path), project=os.path.basename(main), branch=br, folder=path,
                                      state="empty", guess=False, say="Claude 세션이 없는 워크트리예요", ask="", since=0, staff=[], unityAt=0, files=fs))
        self.state = {"demo": False, "ready": True, "now": now, "usage": self.usage, "unity": self.unity(rooms, now), "turn": self.board_state(), "sessions": rooms}

    def run(self):
        while True:
            try:
                self.refresh()
            except Exception as e:                      # 한 번 실패해도 화면은 계속 돈다
                print("읽는 중 문제가 있었어요:", repr(e), file=sys.stderr)
            time.sleep(2.5)


def handler(office, port):
    ok = {f"127.0.0.1:{port}", f"localhost:{port}"}
    key = secrets.token_urlsafe(24)     # 이 화면에서 온 요청만 받으려고 켤 때마다 새로 만든다

    class H(BaseHTTPRequestHandler):
        def reply(self, body, kind="application/json"):
            body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def mine(self):
            host = self.headers.get("Host")
            return host in ok and self.headers.get("Origin", f"http://{host}") == f"http://{host}"

        def do_GET(self):
            path, _, q = self.path.partition("?")
            if not self.mine():                         # 다른 사이트가 몰래 읽지 못하게 막는다
                return self.send_error(403)
            if path == "/":
                return self.reply((HERE / "index.html").read_bytes().replace(b"__OFFICE_KEY__", key.encode()), "text/html")
            if path == "/api/state":
                return self.reply(office.state)
            if path == "/api/talk" and re.fullmatch(r"id=[\w-]+", q):
                return self.reply(office.talk(q[3:]))
            self.send_error(404)

        def do_POST(self):
            size = int(self.headers.get("Content-Length") or 0)
            if not self.mine() or not secrets.compare_digest(self.headers.get("X-Office-Key", "").encode(), key.encode()) or size > 1000:
                return self.send_error(403)
            try:
                d = json.loads(self.rfile.read(size))
                sid = str(d.get("id") or "")
            except (ValueError, AttributeError):
                return self.send_error(400)
            if self.path == "/api/open":
                return self.reply(office.open_app(sid))
            self.send_error(404)

        def log_message(self, *a):
            pass
    return H


def closed_check():
    """켠 곳이 닫혔는지 묻는 함수를 돌려준다. 터미널에서 켰으면 그 터미널을, 아니면 켜 준 프로그램을 본다.

    보통은 터미널을 닫을 때 운영체제가 함께 꺼 주지만, nohup 이나 &! 로 켜면 그 신호가 오지 않아 서버만 남는다."""
    parent = os.getppid()

    def lost_tty():
        try:
            os.close(os.open("/dev/tty", os.O_RDWR))
        except OSError as e:
            return e.errno
        return 0
    if lost_tty():
        return lambda: os.getppid() != parent
    return lambda: lost_tty() in (errno.ENXIO, errno.EIO)


def close_with(srv, closed):
    while not closed():
        time.sleep(1)
    srv.shutdown()


def main():
    closed = closed_check()
    a = argparse.ArgumentParser(description="Claude Code 세션을 사무실처럼 보여 줍니다. 보는 동안 토큰은 들지 않습니다.")
    a.add_argument("--port", type=int, default=4777)
    a.add_argument("--hours", type=float, default=24, help="최근 몇 시간 안의 세션을 볼지 (기본 24)")
    a.add_argument("--no-open", action="store_true", help="브라우저를 자동으로 열지 않기")
    a.add_argument("--demo", action="store_true", help="예시 데이터로 보기")
    a.add_argument("--print", action="store_true", help="읽은 내용을 한 번만 글로 보여 주고 끝내기")
    a.add_argument("--usage", action="store_true", help="남은 사용량만 읽어 보고, 안 되면 이유를 보여 주기")
    o = a.parse_args()
    if o.usage:
        rows, at, why, log = usage_now()
        for cmd, out in log:
            print(f"[{cmd}]\n{out[:1200]}\n")
        print("\n".join(f"{x['name']}: {x['left']}% 남음 {x['reset']}" for x in rows) or why)
        return
    office = Office(o.hours)
    if o.print:
        office.refresh()
        return print(json.dumps(office.state, ensure_ascii=False, indent=1))
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", o.port), handler(office, o.port))
    except OSError:
        sys.exit(f"{o.port}번 포트를 이미 쓰고 있어요. python3 office.py --port 4888 처럼 다른 번호로 켜 보세요.")
    threading.Thread(target=office.run, daemon=True).start()
    threading.Thread(target=office.ask_usage, daemon=True).start()
    threading.Thread(target=office.watch, daemon=True).start()
    threading.Thread(target=close_with, args=(srv, closed), daemon=True).start()
    url = f"http://127.0.0.1:{o.port}/" + ("?demo" if o.demo else "")
    print(f"세션 사무실이 열렸어요: {url}\n끄려면 Ctrl+C 를 누르거나 이 터미널을 닫으세요.")
    if not o.no_open:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n사무실을 닫았어요.")


if __name__ == "__main__":
    main()
