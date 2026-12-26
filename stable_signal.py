"""Clock-time RV observation lifecycle. Research only; no actual position assumed.
No synthetic buckets, no entry using a moving target, no direct reverse.
"""
from __future__ import annotations
from collections import deque
from datetime import datetime,timedelta,timezone
from statistics import median,fmean,stdev
import math

def book_quality(row, now, require=False):
    """Validate optional source times/status. Unmapped source remains visibly unverified."""
    verified=True
    for name in ("3y","10y"):
        firm=row.get(name+"_book_firm")
        stamp=row.get(name+"_book_time")
        if firm not in (None,""):
            if str(firm).lower() not in ("true","1","1.0"):return False,"비실행 호가"
        else:verified=False
        if stamp not in (None,""):
            try:
                t=datetime.fromisoformat(str(stamp))
                if t.tzinfo is None or not 0<=(now-t).total_seconds()<=5:return False,"원천 호가 지연/시각 이상"
            except (ValueError,TypeError):return False,"원천 호가 시각 오류"
        else:verified=False
    if require and not verified:return False,"원천 호가 검증 미연결"
    return True,"원천 확인" if verified else "수집시각 기준(원천 미확인)"

class StableRV:
    def __init__(self,settings,beta):
        self.settings=settings;self.cfg=settings.stability;self.beta=beta
        self.n_smooth=self.cfg.smooth_seconds//self.cfg.decision_seconds
        self.n_ref=self.cfg.fast_reference_seconds//self.cfg.decision_seconds
        self.reset()

    def reset(self):
        self.history=deque(maxlen=self.n_smooth+self.n_ref)
        self.pending=None;self.bucket=None;self.state=0;self.candidate=0;self.candidate_since=None
        self.candidate_target=None;self.exit_since=None;self.activated=None;self.target=None;self.stop=None;self.cooldown_until=None
        self.idea_id=None;self.fast_z=None;self.core_z=None;self.phase="warmup";self.text="고정 시간창 준비"
        self.ready=False;self.last_exit=None

    def level_cost(self,row):
        return (float(row["10y_mid"])-self.beta*float(row["3y_mid"]),
                float(row["10y_spread"])+self.beta*float(row["3y_spread"])+self.settings.execution.extra_roundtrip_cost_points)

    def finish(self,now,reason):
        self.state=0; self.candidate=0;self.candidate_since=None;self.candidate_target=None;self.exit_since=None
        self.cooldown_until=now+timedelta(seconds=self.cfg.cooldown_seconds)
        self.phase="cooldown";self.text="종료/재진입 대기: "+reason;self.last_exit=reason
        self.activated=None;self.target=None;self.stop=None;self.idea_id=None

    def result(self,now,level,cost,quality,transition=None):
        distance=self.state*(level-self.target) if self.state and self.target is not None else None
        eligible=bool(self.state and self.activated and (now-self.activated).total_seconds()<=self.cfg.entry_valid_seconds
                      and distance is not None and distance>=cost*self.settings.execution.min_edge_to_roundtrip_cost)
        return dict(state=self.state,text=self.text,ready=self.ready or bool(self.state),entry_allowed=eligible,
                    phase=self.phase,idea_id=self.idea_id,target=self.target,stop=self.stop,
                    exit_distance=distance,roundtrip_cost=cost,net_target_distance=None if distance is None else distance-cost,
                    source_quality=quality,fast_z=self.fast_z,core_z=self.core_z,transition=transition,
                    completed_buckets=len(self.history),required_buckets=self.history.maxlen,
                    activated_at=None if self.activated is None else self.activated.isoformat())

    def update(self,row,core,risk_allowed=True):
        now=datetime.fromisoformat(str(row["timestamp_utc"]))
        level,cost=self.level_cost(row)
        valid,quality=book_quality(row,now,self.cfg.require_verified_book)
        if not valid:
            was_active=bool(self.state);self.reset();self.phase="blocked";self.text=quality
            return self.result(now,level,cost,quality,"source_block" if was_active else None)
        idx=int(now.timestamp())//self.cfg.decision_seconds
        if self.bucket is not None and idx>self.bucket+1:
            self.reset();self.phase="blocked";self.text="결측 시간구간 — 재준비"
            self.bucket=idx;self.pending=(level,core,cost)
            return self.result(now,level,cost,quality,"bucket_gap")
        transition=None
        if self.candidate and (not risk_allowed or self.candidate*(level-self.candidate_target)<cost*self.settings.execution.min_edge_to_roundtrip_cost):
            self.candidate=0;self.candidate_since=None;self.candidate_target=None
            self.phase="watch";self.text="관찰 — 확인 중 비용여유 소멸"
        if self.state and self.exit_since and self.state*(level-self.target)>0:self.exit_since=None
        # Immediate risk/stop/timeout exception; ordinary exits use completed buckets.
        if self.state:
            held=(now-self.activated).total_seconds()
            if not risk_allowed or self.state*(level-self.stop)>=0 or held>=self.cfg.max_hold_seconds:
                reason="위험 한도" if not risk_allowed else "손절 기준" if self.state*(level-self.stop)>=0 else "최대 유지시간"
                self.finish(now,reason);transition="exit:"+reason
        if self.bucket is not None and idx!=self.bucket and self.pending is not None:
            last_level,last_core,last_cost=self.pending
            self.history.append(last_level)
            if len(self.history)==self.history.maxlen and last_core and last_core.get("ready") and last_core["level_stdev"]>1e-12:
                h=list(self.history);ref=h[:self.n_ref];current=median(h[self.n_ref:])
                sd=stdev(ref);mean=fmean(ref);sigma=float(last_core["level_stdev"]);center=float(last_core["level_mean"])
                self.ready=sd>1e-12
                self.fast_z=(current-mean)/sd if self.ready else None
                self.core_z=(current-center)/sigma if self.ready else None
                if self.state:
                    held=(now-self.activated).total_seconds()
                    # Both smoothed level and latest raw observation must be at frozen exit band.
                    inside=self.state*(current-self.target)<=0 and self.state*(level-self.target)<=0
                    self.exit_since=(self.exit_since or now) if inside and held>=self.cfg.min_hold_seconds else None
                    if self.exit_since and (now-self.exit_since).total_seconds()>=self.cfg.exit_confirm_seconds:
                        self.finish(now,"목표 밴드 회귀");transition="exit:target"
                elif self.cooldown_until and now<self.cooldown_until:
                    self.phase="cooldown"
                elif self.ready:
                    z=self.core_z
                    side=1 if z>=self.settings.rv.entry_z and self.fast_z>=self.cfg.fast_entry_z else -1 if z<=-self.settings.rv.entry_z and self.fast_z<=-self.cfg.fast_entry_z else 0
                    target=center+side*self.settings.rv.exit_z*sigma
                    distance=min(side*(current-target),side*(level-target))
                    required=max(cost,last_cost)*self.settings.execution.min_edge_to_roundtrip_cost
                    if not side or not risk_allowed or distance<required:
                        self.candidate=0;self.candidate_since=None;self.phase="watch"
                        self.text="관찰 — 이탈/목표까지 비용여유 미충족"
                    else:
                        if self.candidate!=side:self.candidate=side;self.candidate_since=now
                        self.candidate_target=target
                        elapsed=(now-self.candidate_since).total_seconds()
                        self.phase="confirm";self.text=f"{'10Y 상대강세' if side==1 else '10Y 상대약세'} 확인 {elapsed:.0f}/{self.cfg.entry_confirm_seconds}초"
                        if elapsed>=self.cfg.entry_confirm_seconds:
                            self.state=side;self.activated=now;self.idea_id=now.isoformat();self.target=target
                            self.stop=level+side*max(self.cfg.stop_sigma*sigma,cost)
                            self.phase="active";self.text="10Y 매도/3Y 매수 관찰" if side==1 else "10Y 매수/3Y 매도 관찰"
                            self.candidate=0;self.candidate_since=None;transition="entry"
                else:
                    self.candidate=0;self.candidate_since=None;self.phase="warmup";self.text="고정 시간창 분산 부족"
            elif not self.state and not (self.cooldown_until and now<self.cooldown_until):
                self.ready=False;self.candidate=0;self.candidate_since=None
                self.phase="warmup";self.text="시간창/완료 분봉 준비"
        self.bucket=idx;self.pending=(level,core,cost)
        # Invalidate a pending confirmation immediately on executable distance/risk loss.
        # Entry confirmation nevertheless progresses only on closed decision buckets.
        if self.state and self.phase=="active" and not self.ready:self.ready=True
        return self.result(now,level,cost,quality,transition)
