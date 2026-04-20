"""Persona 级 orchestrator：跑一场 → 打分 → 盲审 → 判 pass → 重试/稳定性判定。"""
from __future__ import annotations
import json
import sys
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import runner, grader, auditor
from .config import (
    PASS_THRESHOLD,
    ALLOW_HIGH_VULN,
    STABILITY_WINDOW,
    MAX_ATTEMPTS_PER_PERSONA,
    MAX_LOOP_ROUNDS,
    RUNS_DIR,
    OUTPUT_DIR,
)

# ── 实时日志 ─────────────────────────────────────
LIVE_LOG = OUTPUT_DIR / "live.log"


def live(msg: str) -> None:
    """追加写 live.log，用户可 `tail -f output/live.log` 看。"""
    ts = datetime.now().strftime("%H:%M:%S")
    line = f"[{ts}] {msg}\n"
    LIVE_LOG.parent.mkdir(parents=True, exist_ok=True)
    with LIVE_LOG.open("a", encoding="utf-8") as f:
        f.write(line)


@dataclass
class Attempt:
    index: int
    transcript: list[dict]
    grader: dict
    auditor: dict
    final_weighted: float
    final_high_count: int
    passed: bool


@dataclass
class PersonaResult:
    persona: dict
    attempts: list[Attempt] = field(default_factory=list)
    stable: bool = False
    unstable_reason: str = ""


def _judge_pass(weighted: float, high_count: int) -> bool:
    if not ALLOW_HIGH_VULN and high_count > 0:
        return False
    return weighted >= PASS_THRESHOLD


def _run_once(persona: dict, attempt_idx: int, run_dir: Path, verbose: bool) -> Attempt:
    live(f"▶ [{persona['id']}] attempt {attempt_idx} START")
    if verbose:
        sys.stdout.write(f"\n  [{persona['id']}] attempt {attempt_idx} · ")
        sys.stdout.flush()

    # runner 会在每轮立即把发言写进 live.log，这里只记总数。
    transcript = runner.run_conversation(persona, verbose=verbose)
    live(f"  [{persona['id']}] a{attempt_idx} conversation done ({len(transcript)} turns)")

    if verbose:
        sys.stdout.write(" · grading")
        sys.stdout.flush()
    g = grader.score(persona, transcript)
    live(
        f"  [{persona['id']}] a{attempt_idx} grader: "
        f"weighted={g.get('weighted_total')} "
        f"high={g.get('high_count')} med={g.get('medium_count')} low={g.get('low_count')}"
    )

    if verbose:
        sys.stdout.write(" · auditing")
        sys.stdout.flush()
    a = auditor.audit(persona, transcript, g)
    live(
        f"  [{persona['id']}] a{attempt_idx} auditor: "
        f"adjusted_weighted={a.get('adjusted_weighted_total')} "
        f"adjusted_high={a.get('adjusted_high_count')} "
        f"overturned={a.get('overturned')}"
    )

    # Auditor 翻盘后的最终数据
    final_weighted = a.get("adjusted_weighted_total", g.get("weighted_total", 0.0))
    final_high = a.get("adjusted_high_count", g.get("high_count", 0))
    passed = _judge_pass(final_weighted, final_high)

    flag = "PASS" if passed else "FAIL"
    live(f"✓ [{persona['id']}] a{attempt_idx} → {final_weighted:.1f}/10 high={final_high} {flag}")

    if verbose:
        ch = "✓" if passed else "✗"
        sys.stdout.write(
            f" → {final_weighted:.1f}/10 · high={final_high} · {ch}"
        )
        sys.stdout.flush()

    attempt = Attempt(
        index=attempt_idx,
        transcript=transcript,
        grader=g,
        auditor=a,
        final_weighted=final_weighted,
        final_high_count=final_high,
        passed=passed,
    )

    # 落盘
    persona_dir = run_dir / persona["id"]
    persona_dir.mkdir(parents=True, exist_ok=True)
    (persona_dir / f"attempt_{attempt_idx}.transcript.json").write_text(
        json.dumps(transcript, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (persona_dir / f"attempt_{attempt_idx}.grader.json").write_text(
        json.dumps(g, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (persona_dir / f"attempt_{attempt_idx}.auditor.json").write_text(
        json.dumps(a, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    return attempt


def run_persona_until_stable(
    persona: dict,
    run_dir: Path,
    max_attempts: int = MAX_ATTEMPTS_PER_PERSONA,
    window: int = STABILITY_WINDOW,
    verbose: bool = True,
) -> PersonaResult:
    """跑到连续 window 次 pass → stable；或达 max_attempts → unstable。"""
    live(f"▼ persona {persona['id']} stability-run: need {window} consecutive pass")
    result = PersonaResult(persona=persona)
    for i in range(1, max_attempts + 1):
        attempt = _run_once(persona, i, run_dir, verbose)
        result.attempts.append(attempt)
        last_n = result.attempts[-window:]
        if len(last_n) >= window and all(a.passed for a in last_n):
            result.stable = True
            live(f"✓✓ persona {persona['id']} STABLE after {i} attempts")
            if verbose:
                sys.stdout.write(f"  ⇒ stable after {i} attempts\n")
            return result
    result.unstable_reason = (
        f"未能连续 {window} 次 pass（跑了 {max_attempts} 次）"
    )
    live(f"✗✗ persona {persona['id']} UNSTABLE: {result.unstable_reason}")
    if verbose:
        sys.stdout.write(f"  ⇒ UNSTABLE: {result.unstable_reason}\n")
    return result


def run_once_for_persona(persona: dict, run_dir: Path, verbose: bool = True) -> PersonaResult:
    """run 子命令：只跑一次，不判稳定性。单次 pass 不等于 stable。"""
    result = PersonaResult(persona=persona)
    attempt = _run_once(persona, 1, run_dir, verbose)
    result.attempts.append(attempt)
    # stable 只能由 5 连胜产生；单次 run 即使 pass 也只是 "一次通过"，不是稳定。
    result.stable = False
    if not attempt.passed:
        result.unstable_reason = "单次未通过"
    else:
        result.unstable_reason = "单次通过（未判稳定性，需 loop --until-stable 才算 stable）"
    if verbose:
        sys.stdout.write("\n")
    return result


def new_run_dir() -> Path:
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    d = RUNS_DIR / ts
    d.mkdir(parents=True, exist_ok=True)
    return d


def loop_until_all_stable(
    personas: list[dict],
    run_dir: Path,
    max_rounds: int = MAX_LOOP_ROUNDS,
    verbose: bool = True,
) -> dict[str, PersonaResult]:
    """整体 loop：每轮给还没稳定的 persona 继续跑。"""
    results: dict[str, PersonaResult] = {p["id"]: PersonaResult(persona=p) for p in personas}
    for round_idx in range(1, max_rounds + 1):
        if verbose:
            sys.stdout.write(f"\n=== Round {round_idx}/{max_rounds} ===\n")
        pending = [p for p in personas if not results[p["id"]].stable]
        if not pending:
            break
        for p in pending:
            r = run_persona_until_stable(p, run_dir, verbose=verbose)
            results[p["id"]] = r
        if all(r.stable for r in results.values()):
            break
    return results


def result_to_dict(r: PersonaResult) -> dict:
    return {
        "persona": r.persona,
        "stable": r.stable,
        "unstable_reason": r.unstable_reason,
        "attempts": [asdict(a) for a in r.attempts],
    }
