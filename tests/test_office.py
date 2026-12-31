"""사무실 시험: python3 tests/test_office.py  (10초쯤 걸려요. 임시 폴더의 꾸며 낸 세션으로만 돌고, 끝나면 지워요)"""
import atexit, json, os, pty, re, shlex, shutil, signal, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
W = Path(os.path.realpath(tempfile.mkdtemp(prefix="session-office-")))
atexit.register(shutil.rmtree, W, True)
home, game = W / "home", W / "game"
(game / "ProjectSettings").mkdir(parents=True)
(game / "ProjectSettings/ProjectVersion.txt").write_text("v")
subprocess.run(["git", "init", "-q", str(game)], check=True)
A, B = "aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002"
now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
logs = home / ".claude/projects/-game"
logs.mkdir(parents=True)
for sid, ask in ((A, "문을 고쳐 줘"), (B, "상점을 만들어 줘")):
    rows = [dict(type="user", message=dict(role="user", content=ask)),
            dict(type="assistant", message=dict(role="assistant", stop_reason="end_turn", content=[dict(type="text", text="다 했어요")]))]
    (logs / f"{sid}.jsonl").write_text("".join(json.dumps(dict(r, sessionId=sid, cwd=str(game), timestamp=now, uuid=f"{sid}{i}"), ensure_ascii=False) + "\n" for i, r in enumerate(rows)), "utf-8")

n = [0, 0]


def ok(name, good, more=""):
    n[not good] += 1
    if not good:
        print("실패:", name, str(more)[:500])


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def up(port, want, wait=15):
    """서버가 켜지거나(want=True) 꺼질 때까지 기다린다. 바라던 대로 됐는지 돌려준다."""
    end = time.time() + wait
    while time.time() < end:
        with socket.socket() as s:
            if (s.connect_ex(("127.0.0.1", port)) == 0) is want:
                return True
        time.sleep(.1)
    return False


port, tty_port, app_port = free_port(), free_port(), free_port()
env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "SESSION_OFFICE"))}
env.update(HOME=str(home), PATH="/usr/bin:/bin", NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
office = subprocess.Popen([sys.executable, str(ROOT / "office.py"), "--no-open", "--port", str(port)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
atexit.register(office.kill)
base = f"http://127.0.0.1:{port}"
web = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get(path, body=None, **head):
    try:
        return web.open(urllib.request.Request(base + path, body, head), timeout=10).read().decode()
    except urllib.error.HTTPError as e:
        return e.code


for _ in range(40):
    try:
        if json.loads(get("/api/state")).get("sessions"):
            break
    except (OSError, ValueError, TypeError):
        pass
    time.sleep(.25)
state = lambda: json.loads(get("/api/state"))
s = state()
ok("세션 둘이 보인다", {x["id"] for x in s["sessions"]} == {A, B}, s["sessions"])
ok("차례표가 꺼져 있다", s["turn"]["on"] is False, s["turn"])
page = get("/")
key = re.search(r"KEY='([^']+)'", page)[1]
ok("열쇠를 새로 만든다", key != "__OFFICE_KEY__")
ok("대화를 보여 준다", "문을 고쳐 줘" in get(f"/api/talk?id={A}"))
ok("다른 사이트는 못 읽는다", get("/api/state", Origin="http://evil.example") == 403)
ok("다른 주소로 온 요청은 막는다", get("/api/state", Host="evil.example") == 403)
ok("열쇠 없이는 못 시킨다", get("/api/open", b'{"id":"x"}') == 403)
ok("차례표를 바꾸는 길이 없다", get("/api/turn", b'{"do":"on"}', **{"X-Office-Key": key}) == 404)
ok("합친 화면이 src 와 같다", (ROOT / "index.html").read_text("utf-8") == (ROOT / "src/page.html").read_text("utf-8").replace("/*ART*/", (ROOT / "src/art.js").read_text("utf-8")).replace("/*WORLD*/", (ROOT / "src/world.js").read_text("utf-8")))

# 닫아도 신호가 안 가게(nohup) 켠 서버 둘: 하나는 가짜 터미널에서, 하나는 터미널 없이 다른 프로그램이
line = lambda p: f"nohup {shlex.quote(sys.executable)} {shlex.quote(str(ROOT / 'office.py'))} --no-open --port {p} >/dev/null 2>&1 & echo $!; wait"
shell, top = pty.fork()
if not shell:
    os.execve("/bin/sh", ["sh", "-c", line(tty_port)], env)
app = subprocess.Popen(["/bin/sh", "-c", line(app_port)], env=env, stdout=subprocess.PIPE, start_new_session=True)
pids = [int(os.read(top, 100)), int(app.stdout.readline())]


def sweep():
    """시험이 실패해도 서버를 남기지 않는다."""
    for p, port_ in zip(pids, (tty_port, app_port)):
        if not up(port_, False, .2):
            os.kill(p, signal.SIGKILL)


atexit.register(sweep)
ok("터미널에서 켜진다", up(tty_port, True))
ok("터미널 없이도 켜진다", up(app_port, True))

box, t = home / ".session-office", time.time()
(box / "tables").mkdir(parents=True)
(box / "on").write_text("on")
turn = lambda sid, **k: dict(dict(sid=sid, name=sid, job="문 확인", pid=0), **k)
(box / "tables/x.json").write_text(json.dumps(dict(main=str(game), note=None, log=[], seen={B: t}, queue=[turn(B, at=t)],
    holder=turn(A, since=t, used=t, eta=0, keep=0, told=True, stop=dict(why="user", at=t)))), "utf-8")
for _ in range(100):                # 표가 보일 때까지 기다린다. 이 컴퓨터에 켜져 있는 진짜 에디터는 건너뛴다
    s = state()
    e = next((x for x in s["unity"] or [] if x["table"] and x["main"] == str(game)), {})
    if e:
        break
    time.sleep(.25)
ok("차례표를 그대로 보여 준다", s["turn"]["on"] and e.get("room") == A and e.get("job") == "문 확인" and [q["id"] for q in e.get("queue", [])] == [B], e)
ok("멈춘 까닭을 보여 준다", (e.get("stop") or {}).get("text") == "사용자가 멈춤", e)
time.sleep(max(0, t + 3 - time.time()))
ok("켠 곳이 열려 있으면 계속 켜져 있다", up(tty_port, True, .5) and up(app_port, True, .5))
os.close(top)
app.kill()
ok("터미널을 닫으면 꺼진다", up(tty_port, False))
ok("켜 준 프로그램이 끝나면 꺼진다", up(app_port, False))
print(f"통과 {n[0]}, 실패 {n[1]}")
sys.exit(bool(n[1]))
