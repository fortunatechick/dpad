"""Timer, stopwatch and Pomodoro. State lives here, so a pad reload loses nothing."""
from __future__ import annotations

import time
from typing import Callable

from dpad.contract import PomodoroSettings

from .base import BaseProvider


class Timers(BaseProvider):
    def __init__(self, clock: Callable[[], float] = time.time):
        self.clock = clock
        self.cfg = PomodoroSettings()
        self._handle = None
        self.t_status, self.t_duration, self.t_left, self.t_end = "idle", 300.0, 300.0, 0.0
        self.s_status, self.s_elapsed, self.s_start = "idle", 0.0, 0.0
        self._pomo_reset()

    # ---- state
    def timer(self) -> dict:
        run = self.t_status == "running"
        left = max(0.0, self.t_end - self.clock()) if run else self.t_left
        return dict(status=self.t_status, duration=self.t_duration, remaining=round(left, 3),
                    endsAt=round(self.t_end * 1000) if run else None)

    def stopwatch(self) -> dict:
        run = self.s_status == "running"
        return dict(status=self.s_status, elapsed=round(self.clock() - self.s_start if run else self.s_elapsed, 3),
                    startedAt=round(self.s_start * 1000) if run else None)

    def pomodoro(self) -> dict:
        run = self.p_status == "running"
        left = max(0.0, self.p_end - self.clock()) if run else self.p_left
        return dict(phase=self.p_phase, status=self.p_status, remaining=round(left, 3),
                    endsAt=round(self.p_end * 1000) if run else None, round=self.p_round, rounds=self.cfg.rounds)

    # ---- provider
    async def start(self, publish) -> None:
        self._begin(publish)
        self._emit({"timer.state": self.timer(), "stopwatch.state": self.stopwatch(),
                    "pomodoro.state": self.pomodoro()})
        self._arm()

    async def stop(self) -> None:
        if self._handle:
            self._handle.cancel()
        await super().stop()

    async def set_active(self, active: bool) -> None:
        await super().set_active(active)
        self.tick()

    def configure(self, cfg: PomodoroSettings) -> None:
        if cfg == self.cfg:
            return
        self.cfg = cfg
        if self.p_status == "idle":
            self._pomo_reset()
        self.p_round = min(self.p_round, cfg.rounds)
        self._emit({"pomodoro.state": self.pomodoro()})

    def _arm(self) -> None:
        if self._handle:
            self._handle.cancel()
            self._handle = None
        ends = [e for e, s in ((self.t_end, self.t_status), (self.p_end, self.p_status)) if s == "running"]
        if ends and self._loop and self._publish:
            # Capped, so a wake from sleep or a clock change is noticed soon.
            self._handle = self._loop.call_later(min(max(min(ends) - self.clock(), 0.0) + 0.01, 30), self.tick)

    def tick(self) -> None:
        """Finish whatever has run out."""
        now = self.clock()
        if self.t_status == "running" and self.t_end <= now:
            self.t_status, self.t_left = "done", 0.0
            self._emit({"timer.state": self.timer()})
        if self.p_status == "running" and self.p_end <= now:
            self._pomo_next()
            self._emit({"pomodoro.state": self.pomodoro()})
        self._arm()

    # ---- timer
    def _run_timer(self, seconds: float) -> None:
        self.t_status, self.t_left, self.t_end = "running", seconds, self.clock() + seconds

    async def timer_op(self, op: str, args: dict) -> None:
        self.tick()
        s = args.get("seconds", 0)
        if op == "start":
            self.t_duration = float(s)
            self._run_timer(s)
        elif op == "pause" and self.t_status == "running":
            self.t_left, self.t_status = max(0.0, self.t_end - self.clock()), "paused"
        elif op == "resume" and self.t_status in ("paused", "idle") and self.t_left > 0:
            self._run_timer(self.t_left)
        elif op == "reset":
            self.t_status, self.t_left = "idle", self.t_duration
        elif op == "add":
            if self.t_status == "done":
                self.t_duration = float(s)
                self._run_timer(s)
            else:
                self.t_duration += s
                self.t_left += s
                self.t_end += s
        self._emit({"timer.state": self.timer()})
        self._arm()

    # ---- stopwatch
    async def stopwatch_op(self, op: str, args: dict) -> None:
        now = self.clock()
        if op == "start" and self.s_status != "running":
            self.s_status, self.s_start = "running", now - self.s_elapsed
        elif op == "pause" and self.s_status == "running":
            self.s_status, self.s_elapsed = "paused", now - self.s_start
        elif op == "reset":
            self.s_status, self.s_elapsed = "idle", 0.0
        self._emit({"stopwatch.state": self.stopwatch()})

    # ---- pomodoro
    def _length(self, phase: str) -> float:
        return 60.0 * {"work": self.cfg.work, "break": self.cfg.rest, "longBreak": self.cfg.longRest}[phase]

    def _pomo_reset(self) -> None:
        self.p_phase, self.p_status, self.p_round, self.p_end = "work", "idle", 1, 0.0
        self.p_left = self._length("work")

    def _pomo_next(self) -> None:
        """Move on, still running if it was. A finished set stops, so it never cycles unattended."""
        if self.p_phase == "longBreak":
            return self._pomo_reset()
        if self.p_phase == "work":
            self.p_phase = "longBreak" if self.p_round >= self.cfg.rounds else "break"
        else:
            self.p_phase, self.p_round = "work", self.p_round + 1
        self.p_left = self._length(self.p_phase)
        self.p_end = self.clock() + self.p_left

    async def pomodoro_op(self, op: str, args: dict) -> None:
        self.tick()
        if op == "start" and self.p_status != "running":
            self.p_status, self.p_end = "running", self.clock() + self.p_left
        elif op == "pause" and self.p_status == "running":
            self.p_left, self.p_status = max(0.0, self.p_end - self.clock()), "paused"
        elif op == "skip":
            self._pomo_next()
        elif op == "reset":
            self._pomo_reset()
        self._emit({"pomodoro.state": self.pomodoro()})
        self._arm()


provider = Timers()


def _op(kind: str, op: str):
    async def run(args: dict) -> None:
        await getattr(provider, kind + "_op")(op, args)
    return run


OPS = {f"{kind}.{op}": _op(kind, op) for kind, ops in {
    "timer": ("start", "pause", "resume", "reset", "add"),
    "stopwatch": ("start", "pause", "reset"),
    "pomodoro": ("start", "pause", "skip", "reset")}.items() for op in ops}
