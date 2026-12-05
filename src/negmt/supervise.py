"""Keeps an experiment going until every run is logged, through crashes, outages and restarts. Built for the main
grid, which runs for about a day on the laptop.

    python -m negmt.supervise configs/experiments/main.yaml            # run it here, in the foreground
    python -m negmt.supervise configs/experiments/main.yaml --status   # where it stands
    python -m negmt.supervise configs/experiments/main.yaml --stop     # stop it; finished runs stay logged

infra/local/start_run.ps1 starts it in the background, apart from any terminal or app window (and, if asked, again at
every logon, so a reboot only pauses it). Starting it twice is harmless: the second one sees the first and exits.

It runs `python -m negmt.runner <experiment>` in passes until every planned run has a complete log. A run that crashes
leaves no log and is redone in the next pass; the replies it already got come from the response cache, so redoing it
costs no model calls up to where it stopped. Around the runner it:

- checks the services before each pass (one tiny request to each model and translation model, the NLLB service's
  health) and, while one is down, waits and checks again, with pauses growing from 1 to 15 minutes;
- keeps the laptop's NLLB service up: starts it when nothing answers on its port, restarts it when it stops answering;
- has the runner stop a pass when many runs crash in a row (an outage), instead of letting every remaining run fail;
- restarts the runner when it exits early, or when it logs no run for --stall-minutes;
- keeps Windows from going to sleep while it runs (closing the lid can still send the laptop to sleep);
- gives up only when the services stay down for about --give-up-hours of checks (counted in checks, so a laptop that
  slept for a weekend tries again when it wakes), or after --max-idle-passes passes in a row that log nothing although
  the services answer (runs that fail every time), and then says which runs are missing and why.

Its notes go to logs/<name>-supervisor.log, the runner's output to logs/<name>-console.log (with the same "=== " lines
as infra/local/run_experiments.sh) and its state to logs/<name>-status.json, where <name> is the config file's name.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import shlex
import subprocess
import sys
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Optional
from urllib.parse import urlparse

import httpx
import yaml

from negmt.cells import load_cells
from negmt.logio import is_complete, log_path
from negmt.runner import ROOT, Experiment, _setting, load_env_file, openai_client, plan_runs

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # children of a windowless supervisor open no console window
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
WAITS = (60.0, 120.0, 300.0, 600.0, 900.0)  # seconds between attempts while nothing moves; the last one repeats
NLLB_ARGS = ["infra/mt_service.py", "--model", "models/nllb-200-distilled-600M",
             "--ct2", "models/nllb-200-distilled-600M-ct2-int8"]  # the int8 600M the pilot used (infra/local/README.md)


def stamp(t: Optional[float] = None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


@dataclass
class Files:
    console: Path
    log: Path
    status: Path
    stop: Path
    lock: Path

    @classmethod
    def for_config(cls, config: Path, logs: Path) -> "Files":
        name = config.stem
        return cls(logs / f"{name}-console.log", logs / f"{name}-supervisor.log", logs / f"{name}-status.json",
                   logs / f"{name}.stop", logs / f"{name}.lock")


class SingleInstance:
    """An exclusive lock on logs/<name>.lock while the supervisor lives. The operating system drops it when the
    process ends, however it ends, so a supervisor that died never blocks the next one."""

    def __init__(self, path: Path):
        self.path = path
        self._fh = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        self._fh = fh
        return True

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        self._fh.close()
        self._fh = None

    def held_elsewhere(self) -> bool:
        if self.acquire():
            self.release()
            return False
        return True


class _BasicLimits(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", ctypes.c_uint32), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", ctypes.c_uint32),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_uint32), ("SchedulingClass", ctypes.c_uint32)]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [("basic", _BasicLimits), ("io", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


class ChildJob:
    """Windows: a job object that ends the supervisor's children (runner, NLLB service) when the supervisor ends,
    however it ends, so a restarted supervisor never finds an orphaned runner still working on the same runs."""

    def __init__(self) -> None:
        self.handle = None
        if os.name != "nt":
            return
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.restype = ctypes.c_void_p
            k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
            k32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
            k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            job = k32.CreateJobObjectW(None, None)
            info = _ExtendedLimits()
            info.basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if job and k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):  # 9: extended
                self.handle, self._k32 = job, k32
        except Exception:
            self.handle = None

    def add(self, proc: subprocess.Popen) -> bool:
        if self.handle is None:
            return False
        return bool(self._k32.AssignProcessToJobObject(self.handle, int(proc._handle)))


def keep_awake(on: bool = True) -> None:
    """Windows: no sleep while the calling thread lives, or until called with on=False. A closed lid still counts."""
    if os.name == "nt":
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))


def console_python() -> str:
    """The interpreter for children: python.exe even when the supervisor itself runs windowless under pythonw.exe."""
    exe = Path(sys.executable)
    return str(exe.with_name("python.exe")) if exe.name.lower() == "pythonw.exe" else str(exe)


def port_holders(port: int) -> list[tuple[int, str]]:
    """Windows: (pid, command line) of each process listening on the port."""
    if os.name != "nt":
        return []
    script = ("Get-NetTCPConnection -LocalPort PORT -State Listen -ErrorAction SilentlyContinue | ForEach-Object { "
              "$p = Get-CimInstance Win32_Process -Filter \"ProcessId=$($_.OwningProcess)\"; "
              "\"$($_.OwningProcess)`t$($p.CommandLine)\" }").replace("PORT", str(int(port)))
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                         text=True, timeout=120, creationflags=NO_WINDOW).stdout
    holders = []
    for line in out.splitlines():
        pid, _, command = line.partition("\t")
        if pid.strip().isdigit():
            holders.append((int(pid), command.strip()))
    return holders


def free_port(port: int, note: Callable[[str], None]) -> None:
    """Windows: stops a copy of infra/mt_service.py that still holds the port (hung, or started by hand). Never
    touches any other program; a port held by something else is only reported."""
    try:
        holders = port_holders(port)
    except Exception as err:
        note(f"could not see what holds port {port}: {type(err).__name__}: {err}")
        return
    for pid, command in holders:
        if "mt_service.py" in command:
            note(f"stopping the NLLB service that holds port {port} (pid {pid})")
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
            time.sleep(2)
        else:
            note(f"port {port} is held by another program (pid {pid}); left alone")


class NLLBKeeper:
    """Keeps the laptop's NLLB service (infra/mt_service.py) answering on its port, starting or restarting it."""

    def __init__(self, url: str, command: list[str], log: Path, note: Callable[[str], None],
                 job: Optional[ChildJob] = None, start_timeout: float = 300.0, cwd: Path = ROOT):
        self.url = url.rstrip("/")
        self.port = urlparse(self.url).port or 80
        self.command = command
        self.log = log
        self.note = note
        self.job = job
        self.start_timeout = start_timeout
        self.cwd = cwd
        self.proc: Optional[subprocess.Popen] = None
        self.misses = 0
        self.starts = 0

    def probe(self) -> str:
        """ok; down (nothing listens); bad (no answer in time, an error, or a service without input cleaning)."""
        try:
            r = httpx.get(f"{self.url}/health", timeout=20)
            return "ok" if r.status_code == 200 and "preprocess" in r.json() else "bad"
        except httpx.ConnectError:
            return "down"
        except Exception:
            return "bad"

    def ensure(self) -> bool:
        """True if the service answers, after starting or restarting it if needed. A service that is there but slow
        gets a second chance (the next check, a minute later) before it is restarted."""
        state = self.probe()
        if state == "ok":
            self.misses = 0
            return True
        self.misses += 1
        if state == "bad" and self.misses < 2:
            self.note(f"the NLLB service did not answer properly ({state}); checking again before restarting it")
            return False
        return self.restart()

    def restart(self) -> bool:
        self.stop()
        free_port(self.port, self.note)
        self.starts += 1
        self.note(f"starting the NLLB service: {' '.join(self.command)}")
        self.log.parent.mkdir(parents=True, exist_ok=True)
        with open(self.log, "ab") as out:  # appended to, so each start is marked
            out.write(f"=== {stamp()} started by negmt.supervise: {' '.join(self.command)}\n".encode("utf-8"))
            out.flush()
            self.proc = subprocess.Popen(self.command, cwd=self.cwd, stdout=out, stderr=subprocess.STDOUT,
                                         creationflags=NO_WINDOW)
        if self.job is not None:
            self.job.add(self.proc)
        deadline = time.time() + self.start_timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                self.note(f"the NLLB service exited with code {self.proc.returncode} (see {self.log})")
                self.proc = None
                return False
            if self.probe() == "ok":
                self.misses = 0
                self.note(f"the NLLB service answers (pid {self.proc.pid})")
                return True
            time.sleep(2)
        self.note(f"the NLLB service did not answer within {self.start_timeout:.0f} s")
        return False

    def stop(self) -> None:
        """Stops the service if this keeper started it; one that was already running is left alone."""
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
            try:
                self.proc.wait(30)
            except subprocess.TimeoutExpired:
                pass
        self.proc = None

    def describe(self) -> str:
        who = f"started by the supervisor, pid {self.proc.pid}" if self.proc is not None and self.proc.poll() is None \
            else "not started by the supervisor"
        return f"{self.url} ({who}; started {self.starts} time(s))"


def nllb_url(exp: Experiment, models_cfg: Mapping[str, Any]) -> Optional[str]:
    """The URL of the NLLB service the experiment uses, if any."""
    for system in exp.mt_systems.values():
        cfg = models_cfg["translators"][system]
        if cfg["kind"] == "nllb_service":
            return _setting(cfg, "base_url")
    return None


def check_services(exp: Experiment, models_cfg: Mapping[str, Any]) -> list[str]:
    """One tiny request to every model and translation model the experiment uses, with one retry and a one-minute
    timeout. Returns what failed (empty if everything answered). The NLLB service is checked by NLLBKeeper."""
    problems: list[str] = []

    def ping(label: str, name: str, cfg: Mapping[str, Any]) -> None:
        client = None
        try:
            client = openai_client(name, {**cfg, "timeout": 60.0})
            client.max_retries, client.rate_limit_waits = 1, 4
            client.chat([{"role": "user", "content": "Reply with the single word OK."}], max_tokens=8)
        except Exception as err:
            problems.append(f"{label}: {type(err).__name__}: {str(err)[:300]}")
        finally:
            if client is not None:
                client.close()

    for model in exp.models:
        ping(f"model {model}", model, models_cfg["models"][model])
    for system in sorted(set(exp.mt_systems.values())):
        cfg = models_cfg["translators"][system]
        if cfg["kind"] in ("openai_mt", "translategemma"):
            ping(f"translator {system}", system, cfg)
    return problems


@dataclass
class Settings:
    check_every: float = 60.0  # seconds between checks while a pass runs
    stall_minutes: float = 60.0  # no new log for this long while a pass runs: restart the runner
    give_up_hours: float = 24.0  # services down for this long, counted in checks at the longest wait: stop and report
    max_idle_passes: int = 6  # passes in a row that log nothing although the services answer: stop and report
    pause: float = 10.0  # seconds between a pass that logged runs and the next one
    waits: tuple[float, ...] = WAITS
    tick: float = 2.0  # how often a pause looks for a stop request


class Supervisor:
    def __init__(self, config: Path, config_root: Path, *, logs: Path = ROOT / "logs", settings: Settings = Settings(),
                 runner_cmd: Optional[list[str]] = None, services: Optional[Callable[[], list[str]]] = None,
                 nllb: Optional[NLLBKeeper] = None, job: Optional[ChildJob] = None, cwd: Path = ROOT,
                 echo: bool = True):
        self.config = Path(config)
        self.name = self.config.stem
        self.s = settings
        self.files = Files.for_config(self.config, Path(logs))
        self.lock = SingleInstance(self.files.lock)
        self.exp = Experiment.from_yaml(self.config)
        variants, pairings = load_cells(Path(config_root) / "cells.yaml")
        log_dir = Path(self.exp.log_dir) if Path(self.exp.log_dir).is_absolute() else cwd / self.exp.log_dir
        self.log_dir = log_dir
        self.paths = {log_path(log_dir, s.run_id): s.run_id for s in plan_runs(self.exp, variants, pairings)}
        self.planned = len(self.paths)
        breaker = max(8, 2 * self.exp.concurrency)  # more crashes in a row than runs in flight: not bad luck
        self.runner_cmd = runner_cmd or [console_python(), "-u", "-m", "negmt.runner", str(self.config),
                                          "--config-root", str(config_root), "--max-consecutive-crashes", str(breaker)]
        self.services = services or (lambda: [])
        self.nllb = nllb
        self.job = job if job is not None else ChildJob()
        self.cwd = cwd
        self.echo = echo
        self.env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
        self.proc: Optional[subprocess.Popen] = None
        self.passes = 0
        self.started = stamp()
        self.last_progress = time.time()

    # ---------------- bookkeeping ----------------

    def note(self, text: str) -> None:
        line = f"{stamp()} {text}"
        self.files.log.parent.mkdir(parents=True, exist_ok=True)
        with open(self.files.log, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        if self.echo and sys.stdout is not None:  # pythonw has no stdout
            print(line, flush=True)

    def console(self, text: str) -> None:
        with open(self.files.console, "a", encoding="utf-8") as f:
            f.write(text + "\n")

    def count(self) -> int:
        return sum(1 for p in self.paths if p.exists())

    def missing(self) -> list[Path]:
        return [p for p in self.paths if not is_complete(p)]

    def status(self, state: str, message: str = "") -> None:
        data = {"experiment": self.name, "config": str(self.config), "state": state, "message": message,
                "pid": os.getpid(), "pass": self.passes, "planned": self.planned, "logged": self.count(),
                "started": self.started, "last_new_log": stamp(self.last_progress),
                "runner_pid": self.proc.pid if self.proc is not None else None,
                "nllb": self.nllb.describe() if self.nllb is not None else None, "updated": stamp()}
        tmp = self.files.status.with_name(self.files.status.name + ".tmp")
        try:
            tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.files.status)
        except OSError:  # read by --status at this very moment: the next update gets through
            pass

    def stop_requested(self) -> bool:
        return self.files.stop.exists()

    def sleep(self, seconds: float, until: Optional[Callable[[], bool]] = None) -> bool:
        """Waits, or less if until() turns true; True if a stop was requested meanwhile."""
        end = time.time() + seconds
        while not self.stop_requested():
            left = end - time.time()
            if left <= 0 or (until is not None and until()):
                return False
            time.sleep(min(self.s.tick, left))
        return True

    def progress(self, logged: int, best: int) -> int:
        if logged > best:
            self.last_progress = time.time()
            return logged
        return best

    # ---------------- the loop ----------------

    def run(self) -> int:
        if not self.lock.acquire():
            msg = f"a supervisor for {self.name} is already running (see {self.files.status})"
            if sys.stdout is not None:
                print(msg)
            return 3
        try:
            self.files.stop.unlink(missing_ok=True)
            keep_awake(True)
            self.note(f"supervisor started (pid {os.getpid()}) for {self.config}: {self.count()}/{self.planned} logged")
            self.status("starting", "checking the services")  # not the last state of a supervisor that was killed
            return self._loop()
        except KeyboardInterrupt:  # Ctrl+C in a supervisor started by hand: a stop like --stop
            self.note("stopped with Ctrl+C")
            self.status("stopped", "stopped with Ctrl+C")
            return 0
        except BaseException as err:  # noted, and the children are stopped below
            self.note("supervisor stopped by an error:\n" + traceback.format_exc())
            self.status("crashed", f"{type(err).__name__}: {err}")
            return 5
        finally:
            self._end_runner()
            if self.nllb is not None:
                self.nllb.stop()
            keep_awake(False)
            self.lock.release()

    def _loop(self) -> int:
        best = self.count()
        idle = 0  # passes in a row that logged nothing although the services answered
        waited = 0  # pauses in a row (for the growing wait)
        down = 0  # service checks in a row that failed
        max_down = len(self.s.waits) + int(self.s.give_up_hours * 3600 / self.s.waits[-1])
        while True:
            if self.stop_requested():
                return self._stopped()
            best = self.progress(self.count(), best)
            if best >= self.planned:
                missing = self.missing()
                if not missing:
                    self.console(f"=== {self.name}: all {self.planned} runs logged {stamp()}")
                    self.status("done", f"all {self.planned} runs logged")
                    self.note(f"done: all {self.planned} runs logged")
                    return 0
                self.note(f"{len(missing)} log(s) cut short: one more pass redoes them")

            problems = self.services()
            if self.nllb is not None and not self.nllb.ensure():
                problems.append(f"NLLB service at {self.nllb.url} not answering")
            if problems:
                down += 1
                if down > max_down:
                    return self._give_up(f"the services did not answer in {down - 1} checks in a row "
                                         f"(about {self.s.give_up_hours:g} hours)")
                wait = self.s.waits[min(waited, len(self.s.waits) - 1)]
                waited += 1
                self.note("services not ready: " + "; ".join(problems) + f". Next check in {wait / 60:.0f} min")
                self.status("waiting", "services not ready: " + "; ".join(problems))
                if self.sleep(wait):
                    return self._stopped()
                continue
            down = 0

            before = self.count()
            self._pass()
            if self.stop_requested():
                return self._stopped()
            after = self.count()
            best = self.progress(after, best)
            if after > before or after >= self.planned:
                idle = waited = 0
                if self.sleep(self.s.pause):
                    return self._stopped()
                continue
            idle += 1
            if idle >= self.s.max_idle_passes:
                return self._give_up(f"{idle} passes in a row logged no run although the services answered")
            wait = self.s.waits[min(waited, len(self.s.waits) - 1)]
            waited += 1
            self.note(f"pass {self.passes} logged no run; next pass in {wait / 60:.0f} min")
            self.status("waiting", f"pass {self.passes} logged no run; trying again")
            if self.sleep(wait):
                return self._stopped()

    def _pass(self) -> None:
        self.passes += 1
        logged = self.count()
        self.console(f"=== {self.name} pass {self.passes}: {logged}/{self.planned} logged, starting {stamp()}")
        self.note(f"pass {self.passes} starts: {logged}/{self.planned} logged")
        with open(self.files.console, "ab") as out:
            self.proc = subprocess.Popen(self.runner_cmd, cwd=self.cwd, stdout=out, stderr=subprocess.STDOUT,
                                         env=self.env, creationflags=NO_WINDOW)
        self.job.add(self.proc)
        self.status("running", f"pass {self.passes}")
        seen, changed = logged, time.time()
        while self.proc.poll() is None:
            if self.sleep(self.s.check_every, until=lambda: self.proc.poll() is not None):
                break
            if self.nllb is not None:
                self.nllb.ensure()
            now = self.count()
            if now > seen:
                seen, changed = now, time.time()
                self.last_progress = changed
            elif time.time() - changed > self.s.stall_minutes * 60:
                self.note(f"no run logged for {self.s.stall_minutes:g} min: restarting the runner")
                break
            self.status("running", f"pass {self.passes}")
        code = self._end_runner()
        self.console(f"=== {self.name} pass {self.passes} ended {stamp()}")
        self.note(f"pass {self.passes} ended (runner exit code {code}): {self.count()}/{self.planned} logged")

    def _end_runner(self) -> Optional[int]:
        proc, self.proc = self.proc, None
        if proc is None:
            return None
        if proc.poll() is None:
            proc.kill()  # runs in progress lose only what is not cached yet
            try:
                proc.wait(60)
            except subprocess.TimeoutExpired:
                pass
        return proc.returncode

    def _stopped(self) -> int:
        self._end_runner()
        self.files.stop.unlink(missing_ok=True)
        self.console(f"=== {self.name}: stopped on request {stamp()} ({self.count()}/{self.planned} logged)")
        self.status("stopped", "stopped on request")
        self.note("stopped on request")
        return 0

    def last_errors(self) -> dict[str, str]:
        errors: dict[str, str] = {}
        path = self.log_dir / "_crashes.log"
        if path.exists():
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    rec = json.loads(line)
                    errors[rec["run_id"]] = f"{rec['time']} {rec['error']}"
                except (ValueError, KeyError, TypeError):
                    continue
        return errors

    def _give_up(self, why: str) -> int:
        missing = self.missing()
        errors = self.last_errors()
        lines = [f"gave up: {why}. {len(missing)} of {self.planned} runs have no complete log."]
        for p in missing[:25]:
            run_id = self.paths[p]
            lines.append(f"  {run_id}: {errors.get(run_id, 'no crash noted')}")
        if len(missing) > 25:
            lines.append(f"  ... and {len(missing) - 25} more")
        if self.files.console.exists():
            tail = self.files.console.read_text(encoding="utf-8", errors="replace").splitlines()[-15:]
            lines += ["last lines of the runner's output:"] + [f"  | {t}" for t in tail]
        self.note("\n".join(lines))
        self.console(f"=== {self.name}: gave up {stamp()} ({why}); see {self.files.log}")
        self.status("gave_up", lines[0])
        return 4


# ---------------- command line ----------------


def show_status(sup: Supervisor) -> int:
    running = sup.lock.held_elsewhere()
    data = json.loads(sup.files.status.read_text(encoding="utf-8")) if sup.files.status.exists() else {}
    print(f"{sup.name}: {sup.count()}/{sup.planned} runs logged; supervisor {'RUNNING' if running else 'not running'}")
    if data:
        print(f"  last state: {data.get('state')} - {data.get('message')} (pass {data.get('pass')}, "
              f"updated {data.get('updated')}, last new log {data.get('last_new_log')})")
        if data.get("nllb"):
            print(f"  NLLB: {data['nllb']}")
    if not running and data.get("state") in ("running", "waiting", "crashed"):
        print("  It ended without finishing (a reboot, or its window was closed): start it again with "
              f"infra/local/start_run.ps1 {sup.name}; it continues where it stopped.")
    if sup.files.log.exists():
        print("  recent notes:")
        for line in sup.files.log.read_text(encoding="utf-8", errors="replace").splitlines()[-6:]:
            print("   ", line)
    return 0


def request_stop(sup: Supervisor, wait: float = 120.0) -> int:
    if not sup.lock.held_elsewhere():
        print(f"no supervisor for {sup.name} is running")
        return 0
    sup.files.stop.touch()
    end = time.time() + wait
    while time.time() < end:
        if not sup.lock.held_elsewhere():
            print(f"stopped; {sup.count()}/{sup.planned} runs logged")
            return 0
        time.sleep(2)
    print(f"asked it to stop; it has not yet (see {sup.files.log})")
    return 1


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("experiment")
    ap.add_argument("--config-root", default=os.environ.get("NEGMT_CONFIG_ROOT") or str(ROOT / "configs"))
    ap.add_argument("--status", action="store_true", help="say where it stands and exit")
    ap.add_argument("--stop", action="store_true", help="ask a running supervisor to stop, and wait for it")
    ap.add_argument("--stall-minutes", type=float, default=Settings.stall_minutes)
    ap.add_argument("--give-up-hours", type=float, default=Settings.give_up_hours)
    ap.add_argument("--max-idle-passes", type=int, default=Settings.max_idle_passes)
    ap.add_argument("--check-every", type=float, default=Settings.check_every, metavar="SECONDS")
    ap.add_argument("--no-nllb", action="store_true", help="never start or restart the NLLB service")
    ap.add_argument("--nllb-command", help="command that starts the NLLB service (default: the int8 600M model, "
                                           "on the port of the configured URL)")
    args = ap.parse_args(argv)

    config, root = Path(args.experiment), Path(args.config_root)
    if not config.exists() and not config.is_absolute() and (ROOT / config).exists():
        config = ROOT / config  # started from another folder (a logon task, a shortcut)
    settings = Settings(check_every=args.check_every, stall_minutes=args.stall_minutes,
                        give_up_hours=args.give_up_hours, max_idle_passes=args.max_idle_passes)
    sup = Supervisor(config, root, settings=settings, echo=not (args.status or args.stop))
    if args.status:
        return show_status(sup)
    if args.stop:
        return request_stop(sup)

    load_env_file(ROOT / ".env")  # service URLs and the API key, as the runner reads them; never printed
    models_cfg = yaml.safe_load((root / "models.yaml").read_text(encoding="utf-8"))
    sup.services = lambda: check_services(sup.exp, models_cfg)
    url = nllb_url(sup.exp, models_cfg)
    if url and not args.no_nllb and urlparse(url).hostname in LOCAL_HOSTS:
        port = urlparse(url).port or 80
        command = shlex.split(args.nllb_command, posix=False) if args.nllb_command \
            else [console_python(), "-u", *NLLB_ARGS, "--port", str(port)]
        sup.nllb = NLLBKeeper(url, command, sup.files.log.parent / "nllb-service.log", sup.note, sup.job)
    return sup.run()


if __name__ == "__main__":
    raise SystemExit(main())
