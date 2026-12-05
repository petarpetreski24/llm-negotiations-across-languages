"""The supervisor that keeps the main grid going (negmt.supervise), with a stand-in runner and NLLB service."""

import json
import os
import socket
import subprocess
import sys
import threading
import time

import pytest
import yaml

from negmt.supervise import ChildJob, NLLBKeeper, Settings, Supervisor, free_port, port_holders
from tests.conftest import ROOT

# Stand-in for `python -m negmt.runner`: each call logs up to `per_pass` missing runs (a run counts as logged when its
# file ends with an outcome line), or notes a crash for every missing run, or hangs (on every call, or the first).
FAKE_RUNNER = r'''
import json, sys, time
from pathlib import Path
plan = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
mode, per_pass = sys.argv[2], int(sys.argv[3])
calls = Path(sys.argv[1]).with_suffix(".calls")
n = int(calls.read_text()) + 1 if calls.exists() else 1
calls.write_text(str(n))
if mode == "hang" or (mode == "hang-first" and n == 1):
    time.sleep(600)
missing = [Path(p) for p in plan if not (Path(p).exists() and '"outcome"' in Path(p).read_text(encoding="utf-8"))]
if mode == "crash":
    Path(next(iter(plan))).parent.mkdir(parents=True, exist_ok=True)
    with open(Path(next(iter(plan))).parent / "_crashes.log", "a", encoding="utf-8") as f:
        for p in missing:
            f.write(json.dumps({"time": "t", "run_id": plan[str(p)], "error": "EmptyTranslation: always"}) + "\n")
    sys.exit(1)
for p in missing[:per_pass]:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('{"type": "spec"}\n{"type": "outcome"}\n', encoding="utf-8")
print("fake runner call", n, flush=True)
sys.exit(0 if len(missing) <= per_pass else 1)
'''

# Stand-in for infra/mt_service.py: answers /health on the given port ("old": without the input cleaning).
FAKE_SERVICE = r'''
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
OLD = len(sys.argv) > 2 and sys.argv[2] == "old"
class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        info = {"ok": True, "model": "fake"} if OLD else {"ok": True, "model": "fake", "preprocess": "v1"}
        body = json.dumps(info).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass
HTTPServer(("127.0.0.1", int(sys.argv[1])), Health).serve_forever()
'''


def make(tmp_path, mode="log", per_pass=3, services=None, **settings):
    cfg = tmp_path / "exp.yaml"
    cfg.write_text(yaml.safe_dump(dict(id="exp", model="fake", reps=3, cells=["A1"], persona_pairings=["P1"],
                                       log_dir=str(tmp_path / "logs" / "exp"), cache_dir=None)), encoding="utf-8")
    fast = dict(check_every=0.05, stall_minutes=10, give_up_hours=1, max_idle_passes=3, pause=0.0, waits=(0.05,),
                tick=0.01)
    fast.update(settings)
    sup = Supervisor(cfg, ROOT / "configs", logs=tmp_path / "logs", settings=Settings(**fast), services=services,
                     job=ChildJob(), cwd=tmp_path, echo=False)
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({str(p): run_id for p, run_id in sup.paths.items()}), encoding="utf-8")
    runner = tmp_path / "fake_runner.py"
    runner.write_text(FAKE_RUNNER, encoding="utf-8")
    sup.runner_cmd = [sys.executable, str(runner), str(plan), mode, str(per_pass)]
    return sup


def state(sup):
    return json.loads(sup.files.status.read_text(encoding="utf-8"))["state"]


def test_reruns_the_runner_until_every_run_is_logged(tmp_path):
    sup = make(tmp_path, per_pass=1)  # three runs, one per pass
    assert sup.planned == 3 and sup.run() == 0
    assert sup.count() == 3 and sup.passes == 3 and state(sup) == "done"
    console = sup.files.console.read_text(encoding="utf-8")
    assert "=== exp pass 3: 2/3 logged, starting" in console and "=== exp: all 3 runs logged" in console
    assert "fake runner call 3" in console  # the runner's own output goes to the same file


def test_a_restart_does_not_show_the_last_state_of_a_killed_supervisor(tmp_path):
    """Found in the rehearsal: --status read the dead supervisor's "running" until the new one started a pass."""
    seen = []
    sup = make(tmp_path, services=lambda: seen.append(state(sup)) or [])
    sup.files.status.parent.mkdir(parents=True, exist_ok=True)
    sup.files.status.write_text(json.dumps({"state": "running", "pid": 1}), encoding="utf-8")  # left by a killed one
    assert sup.run() == 0 and seen[0] == "starting" and state(sup) == "done"


def test_waits_while_a_service_is_down(tmp_path):
    answers = [["model fake: ConnectError: refused"], ["model fake: ConnectError: refused"]]
    sup = make(tmp_path, services=lambda: answers.pop(0) if answers else [])
    assert sup.run() == 0 and sup.passes == 1
    assert sup.files.log.read_text(encoding="utf-8").count("services not ready: model fake: ConnectError") == 2


def test_gives_up_on_runs_that_crash_every_time_and_says_why(tmp_path):
    sup = make(tmp_path, mode="crash")
    assert sup.run() == 4 and sup.passes == 3 and state(sup) == "gave_up"
    log = sup.files.log.read_text(encoding="utf-8")
    assert "3 passes in a row logged no run" in log and "3 of 3 runs have no complete log" in log
    assert "exp/fake/A1/P1/000: t EmptyTranslation: always" in log


def test_gives_up_when_the_services_stay_down(tmp_path):
    sup = make(tmp_path, services=lambda: ["model fake: down"], give_up_hours=0.5 / 3600)  # 10 checks at 0.05 s
    assert sup.run() == 4 and sup.passes == 0 and state(sup) == "gave_up"
    log = sup.files.log.read_text(encoding="utf-8")
    assert "the services did not answer in 11 checks in a row" in log and log.count("services not ready") == 11


def test_restarts_a_runner_that_stops_logging(tmp_path):
    sup = make(tmp_path, mode="hang-first", stall_minutes=1 / 60)  # one second
    t0 = time.time()
    assert sup.run() == 0 and sup.passes == 2 and time.time() - t0 < 120
    assert "no run logged for" in sup.files.log.read_text(encoding="utf-8")


def test_a_log_cut_short_is_redone_before_the_grid_counts_as_done(tmp_path):
    sup = make(tmp_path)
    for p in sup.paths:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('{"type": "spec"}\n{"type": "outcome"}\n', encoding="utf-8")
    cut = next(iter(sup.paths))
    cut.write_text('{"type": "spec"}\n', encoding="utf-8")
    assert sup.run() == 0 and sup.passes == 1
    assert "cut short" in sup.files.log.read_text(encoding="utf-8") and '"outcome"' in cut.read_text(encoding="utf-8")


def test_a_stop_request_ends_the_runner_and_the_supervisor(tmp_path):
    sup = make(tmp_path, mode="hang")
    result = {}
    thread = threading.Thread(target=lambda: result.setdefault("code", sup.run()))
    thread.start()
    for _ in range(500):
        if sup.proc is not None:
            break
        time.sleep(0.02)
    runner = sup.proc
    assert runner is not None and runner.poll() is None
    sup.files.stop.touch()
    thread.join(60)
    assert not thread.is_alive() and result["code"] == 0 and state(sup) == "stopped"
    assert runner.poll() is not None and not sup.files.stop.exists()


def test_only_one_supervisor_per_experiment(tmp_path):
    first, second = make(tmp_path), make(tmp_path)
    assert first.lock.acquire()
    try:
        assert second.run() == 3 and second.lock.held_elsewhere()
    finally:
        first.lock.release()
    assert not second.lock.held_elsewhere()


@pytest.mark.skipif(os.name != "nt", reason="job objects are Windows-only")
def test_children_end_with_the_supervisor(tmp_path):
    """Killing the supervisor outright (as a reboot or a closed window would) also ends its runner, so a supervisor
    started again never finds an orphaned runner still working on the same runs."""
    script = tmp_path / "parent.py"
    script.write_text(
        "import subprocess, sys, time\n"
        "from negmt.supervise import ChildJob\n"
        "job = ChildJob()\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])\n"
        "print(job.add(child), child.pid, flush=True)\n"
        "time.sleep(600)\n", encoding="utf-8")
    parent = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, text=True)
    added, pid = parent.stdout.readline().split()
    assert added == "True"
    parent.kill()
    parent.wait(30)
    for _ in range(100):
        alive = str(pid) in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True,
                                           text=True).stdout
        if not alive:
            break
        time.sleep(0.1)
    assert not alive


def free_tcp_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(fn, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.1)
    return False


def test_nllb_keeper_starts_the_service_and_restarts_it_when_it_dies(tmp_path):
    port = free_tcp_port()
    service = tmp_path / "fake_service.py"
    service.write_text(FAKE_SERVICE, encoding="utf-8")
    notes = []
    keeper = NLLBKeeper(f"http://127.0.0.1:{port}", [sys.executable, str(service), str(port)], tmp_path / "svc.log",
                        notes.append, ChildJob(), start_timeout=60, cwd=tmp_path)
    try:
        assert keeper.probe() == "down"
        assert keeper.ensure() and keeper.starts == 1
        assert keeper.ensure() and keeper.starts == 1  # answering: left alone
        keeper.proc.kill()
        keeper.proc.wait(30)
        assert wait_for(lambda: keeper.probe() == "down")
        assert keeper.ensure() and keeper.starts == 2  # nothing listens any more: restarted at once
    finally:
        keeper.stop()
    assert wait_for(lambda: keeper.probe() == "down")


@pytest.mark.skipif(os.name != "nt", reason="finding a port's process uses Windows tools")
def test_nllb_keeper_replaces_a_service_without_input_cleaning_but_touches_nothing_else(tmp_path):
    port = free_tcp_port()
    folder = tmp_path / "infra"
    folder.mkdir()
    service = folder / "mt_service.py"  # the name the keeper looks for before stopping a process
    service.write_text(FAKE_SERVICE, encoding="utf-8")
    old = subprocess.Popen([sys.executable, str(service), str(port), "old"])
    notes = []
    keeper = NLLBKeeper(f"http://127.0.0.1:{port}", [sys.executable, str(service), str(port)], tmp_path / "svc.log",
                        notes.append, ChildJob(), start_timeout=60, cwd=tmp_path)
    try:
        assert wait_for(lambda: keeper.probe() == "bad")
        assert any(cmd and "mt_service.py" in cmd for _, cmd in port_holders(port))
        assert not keeper.ensure() and keeper.starts == 0  # one more chance first
        assert keeper.ensure() and keeper.starts == 1  # then the old copy is stopped and a new one started
        assert old.wait(30) is not None and any("stopping the NLLB service" in n for n in notes)
    finally:
        keeper.stop()
        if old.poll() is None:
            old.kill()

    other = tmp_path / "other.py"  # a different program on the port is reported, never stopped
    other.write_text(FAKE_SERVICE, encoding="utf-8")
    port = free_tcp_port()
    stranger = subprocess.Popen([sys.executable, str(other), str(port), "old"])
    try:
        assert wait_for(lambda: bool(port_holders(port)))
        free_port(port, notes.append)
        assert stranger.poll() is None and any("held by another program" in n for n in notes)
    finally:
        stranger.kill()
