"""Shared research signal path for UI and replay; never places orders."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from analyze_snapshots import ConfirmedConsensus, MinuteRVAnalyzer, RollingRVAnalyzer, timestamp_kst
from app_settings import AppSettings, effective_beta
from decision_support import execution_gate, risk_metrics
from stable_signal import StableRV, book_quality

NUMERIC_KEYS = tuple(f"{name}_{key}" for name in ("3y", "10y")
                     for key in ("mid", "best_bid", "best_ask", "spread"))


def validated_row(raw: dict[str, object]) -> dict[str, object]:
    row = dict(raw)
    stamp = datetime.fromisoformat(str(row["timestamp_utc"]))
    if stamp.tzinfo is None:
        raise ValueError("Snapshot timestamp must include timezone")
    for key in NUMERIC_KEYS:
        if isinstance(row[key], bool):
            raise ValueError(f"Boolean quote: {key}")
        value = float(row[key])
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"Invalid quote: {key}")
        row[key] = value
    for name in ("3y", "10y"):
        bid, ask = row[f"{name}_best_bid"], row[f"{name}_best_ask"]
        if bid >= ask:
            raise ValueError(f"Locked/crossed book: {name}")
        if not math.isclose(row[f"{name}_mid"], (bid + ask) / 2, abs_tol=1e-8):
            raise ValueError(f"Inconsistent mid: {name}")
        if not math.isclose(row[f"{name}_spread"], ask - bid, abs_tol=1e-8):
            raise ValueError(f"Inconsistent spread: {name}")
    return row


@dataclass(frozen=True)
class SignalResult:
    fast: dict[str, object] | None
    core: dict[str, object] | None
    state: int
    text: str
    ready: bool
    entry_allowed: bool
    reset_reason: str | None
    stability: dict[str, object] | None = None


class SignalEngine:
    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        self.beta = effective_beta(settings)
        self.fast = RollingRVAnalyzer(settings.rv.fast_event_window, self.beta)
        self.core = MinuteRVAnalyzer(settings.rv.core_minutes, self.beta)
        self.consensus = ConfirmedConsensus(settings.rv.entry_z, settings.rv.exit_z,
                                            settings.rv.confirmation_seconds)
        self.previous: datetime | None = None
        self.previous_identity = None
        self.stable = StableRV(settings,self.beta) if settings.stability.enabled else None

    def reset(self) -> None:
        self.fast.reset()
        self.core.reset()
        self.consensus.reset()
        self.previous = None
        self.previous_identity = None
        if self.stable:self.stable.reset()

    def update(self, raw: dict[str, object]) -> SignalResult:
        try:
            row = validated_row(raw)
            stamp = timestamp_kst(row["timestamp_utc"])
            if self.previous is not None and stamp <= self.previous:
                raise ValueError("Duplicate or out-of-order snapshot timestamp")
        except (ValueError, TypeError, KeyError):
            self.reset()
            raise
        reason = None
        if self.previous is not None:
            if stamp.date() != self.previous.date():
                reason = "calendar_day_change"
            elif (stamp - self.previous).total_seconds() > self.settings.data.max_gap_seconds:
                reason = "data_gap"
        identity=tuple(str(row.get(k) or "").strip() for k in ("3y_contract","10y_contract","session_id"))
        if self.stable and self.previous_identity is not None and self.previous_identity!=identity:
            reason="contract_or_session_change"
        if self.stable:
            valid,quality=book_quality(row,stamp,self.settings.stability.require_verified_book)
            if not valid:
                self.reset()
                detail=self.stable.update(row,None,False)
                return SignalResult(None,None,0,quality,False,False,"source_quality",detail)
        if reason:self.reset()
        self.previous = stamp
        self.previous_identity=identity
        fast, core = self.fast.update(row), self.core.update(row)
        ready = bool(fast and core and fast["samples"] >= self.settings.rv.fast_event_window
                     and core["ready"] and fast["level_stdev"] > 1e-12 and core["level_stdev"] > 1e-12)
        if self.stable:
            risk=risk_metrics(self.settings.risk)
            detail=self.stable.update(row,core,not bool(risk and risk["violations"]))
            if detail["transition"]=="bucket_gap":
                self.fast.reset();self.core.reset()
                fast,core=self.fast.update(row),self.core.update(row)
                reason="decision_bucket_gap"
            return SignalResult(fast,core,detail["state"],detail["text"],detail["ready"],detail["entry_allowed"],reason,detail)
        state, text = 0, "연구 신호 준비 중 / 분산 부족"
        allowed = False
        if ready:
            state, text = self.consensus.update(row["timestamp_utc"], fast["zscore"], core["zscore"])
            risk = risk_metrics(self.settings.risk)
            allowed = bool(execution_gate(row, core, self.beta, self.settings.execution)["allowed"]
                           and (risk is None or not risk["violations"]))
            if state and not allowed:
                text += " | 비용/설정 위험한도 미충족"
        else:
            self.consensus.reset()
        return SignalResult(fast, core, state, text, ready, allowed, reason)

