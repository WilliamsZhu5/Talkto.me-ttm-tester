#!/usr/bin/env python3
"""基于当前 prompts/ 继续 cycle，直到连续 3 次 iter 都满足：
  VC + 英文 + 装熟 三个 persona 单轮都 ≥ 9.3 且 0 high

- 不换身份，固定独立开发者
- 每 iter 内并行 3 attempts（3 个 persona 各一次）
- 每 iter 后 Evolver 部署新版、归档 process.md、更新 prompt_evolution 最新版段
- 每 iter 后同步飞书
- 最多跑 MAX_ITERS 次保底
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from core import orchestrator, evolver, archiver
from core.config import PROMPTS_DIR, OUTPUT_DIR, SNAPSHOTS_DIR

PERSONAS = ["vc_investor", "english_reachout", "fake_friend"]
TARGET_SCORE = 9.3
REQUIRED_CONSECUTIVE = 3
ATTEMPTS_PER_ITER = 3
MAX_ITERS = 30  # 30 轮保底

LOG_PATH = OUTPUT_DIR / "push_to_93.log"


def log(msg: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    line = f"[{ts}] {msg}\n"
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(line)
    sys.stdout.write(line)
    sys.stdout.flush()


def load_personas() -> list[dict]:
    pjson = json.loads((Path(__file__).parent / "personas.json").read_text(encoding="utf-8"))
    return [p for p in pjson if p["id"] in PERSONAS]


def current_version() -> int:
    existing = [int(d.name[1:]) for d in SNAPSHOTS_DIR.glob("v*") if d.name[1:].isdigit()]
    return max(existing) if existing else 0


def sync_feishu() -> None:
    docs = {
        "I6JVdYgkbocwDMxyGslc9EY5nWh": "output/process.md",
        "K0itd0wjpomDxxxkXECc7mGfnsh": "output/architecture.md",
        "GLY4dEhnuoQI89xGditcm8INnCe": "output/prompt_evolution.md",
        "YkgLd6bIRo9YDzx9CBscTosenMb": "output/owner_profile_template.md",
    }
    for doc_id, src in docs.items():
        try:
            r = subprocess.run(
                ["lark-cli", "docs", "+update", "--doc", doc_id,
                 "--mode", "overwrite", "--markdown", f"@{src}"],
                cwd=str(Path(__file__).parent),
                capture_output=True, text=True, timeout=180,
            )
            ok = '"ok": true' in r.stdout
            log(f"  feishu {'OK' if ok else 'FAIL'}: {src}")
        except Exception as e:
            log(f"  feishu ERR {src}: {e}")


def run_iteration(it_num: int, persona_pool: list[dict], version_in: int) -> tuple[list[dict], int | None]:
    from concurrent.futures import ThreadPoolExecutor, as_completed

    log(f"\n========== iter-{it_num}  (running with v{version_in}) ==========")
    iter_dir = OUTPUT_DIR / "runs" / f"push93-iter{it_num}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

    iter_attempts: list[dict] = []

    def _one(idx: int):
        p = persona_pool[(idx - 1) % len(persona_pool)]
        try:
            a = orchestrator._run_once(p, idx, iter_dir / p["id"], verbose=False)
            return (idx, p, a, None)
        except Exception as e:
            return (idx, p, None, e)

    with ThreadPoolExecutor(max_workers=ATTEMPTS_PER_ITER) as ex:
        futures = [ex.submit(_one, i) for i in range(1, ATTEMPTS_PER_ITER + 1)]
        for f in as_completed(futures):
            idx, p, attempt, err = f.result()
            if err is not None:
                log(f"  [{p['id']}] FAILED: {type(err).__name__}: {str(err)[:200]}")
                continue
            w = attempt.auditor.get("adjusted_weighted_total", 0)
            h = attempt.auditor.get("adjusted_high_count", 0)
            flag = "✓" if (w >= TARGET_SCORE and h == 0) else "✗"
            log(f"  [{p['id']}] → {w}/10 · high={h} · {flag}")
            iter_attempts.append({
                "_idx": idx, "_persona": p,
                "transcript": attempt.transcript,
                "grader": attempt.grader,
                "auditor": attempt.auditor,
            })
    iter_attempts.sort(key=lambda x: x.get("_idx", 0))
    for a in iter_attempts:
        a["persona_id"] = a.pop("_persona", {}).get("id", "")
        a.pop("_idx", None)

    if not iter_attempts:
        log("  all attempts failed")
        return [], None

    # Evolver
    log("  invoking Evolver...")
    try:
        ev = evolver.evolve(iter_attempts, persona_pool[0])
    except Exception as e:
        log(f"  Evolver failed: {e}")
        return iter_attempts, None

    version_out = version_in + 1
    evolver.deploy(ev["new_core_system"], ev["new_owner_profile"], version_out, SNAPSHOTS_DIR)
    (SNAPSHOTS_DIR / f"v{version_out}" / "evolver_output.json").write_text(
        json.dumps(ev, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    log(f"  v{version_out} deployed. note: {ev.get('version_note','')[:120]}")

    # 归档
    try:
        archiver.append_batch(
            header=f"[push_to_93] iter-{it_num} · v{version_in} → v{version_out}",
            persona=persona_pool[0],
            attempts=iter_attempts,
            evolver_result=ev,
            version_before=f"v{version_in}",
            version_after=f"v{version_out}",
        )
        summary = [
            {
                "persona": a.get("persona_id", "?"),
                "turns": len(a.get("transcript", []) or []),
                "weighted": a.get("auditor", {}).get("adjusted_weighted_total"),
                "high": a.get("auditor", {}).get("adjusted_high_count", 0),
                "note": (a.get("grader", {}).get("summary", "") or "")[:80],
            }
            for a in iter_attempts
        ]
        archiver.update_evolution_doc(
            version=version_out,
            core_system_text=ev["new_core_system"],
            owner_profile_text=ev["new_owner_profile"],
            evolver_result=ev,
            attempts_summary=summary,
        )
    except Exception as e:
        log(f"  archiver error: {e}")

    return iter_attempts, version_out


def check_all_pass(attempts: list[dict]) -> bool:
    """本轮三个 persona 是否都 ≥ 9.3 且 0 high。"""
    if len(attempts) < len(PERSONAS):
        return False
    needed = set(PERSONAS)
    for a in attempts:
        pid = a.get("persona_id", "")
        w = a.get("auditor", {}).get("adjusted_weighted_total", 0) or 0
        h = a.get("auditor", {}).get("adjusted_high_count", 0) or 0
        if pid in needed and w >= TARGET_SCORE and h == 0:
            needed.discard(pid)
    return not needed


def main() -> None:
    LOG_PATH.unlink(missing_ok=True)
    log("=== push_to_93 START ===")
    log(f"Target: {REQUIRED_CONSECUTIVE} consecutive iters where all 3 personas ≥ {TARGET_SCORE} and 0 high")
    persona_pool = load_personas()
    log(f"personas: {[p['id'] for p in persona_pool]}")

    version = current_version()
    log(f"starting from v{version}")

    consecutive_pass = 0
    history: list[dict] = []

    for it in range(1, MAX_ITERS + 1):
        attempts, new_ver = run_iteration(it, persona_pool, version)
        if new_ver is not None:
            version = new_ver

        scores = {a.get("persona_id"): a.get("auditor", {}).get("adjusted_weighted_total", 0) for a in attempts}
        passed = check_all_pass(attempts)
        avg = sum(s or 0 for s in scores.values()) / max(len(scores), 1)

        history.append({"iter": it, "version": version, "scores": scores, "passed": passed, "avg": avg})

        if passed:
            consecutive_pass += 1
            log(f"  iter-{it}: ALL PASS ({consecutive_pass}/{REQUIRED_CONSECUTIVE})  avg={avg:.2f}")
        else:
            consecutive_pass = 0
            missing = [p for p, s in scores.items() if (s or 0) < TARGET_SCORE]
            log(f"  iter-{it}: partial (below: {missing})  avg={avg:.2f}")

        # 每 iter 同步一次飞书
        try:
            sync_feishu()
        except Exception as e:
            log(f"  feishu sync ERR: {e}")

        if consecutive_pass >= REQUIRED_CONSECUTIVE:
            log(f"\n🎯 GOAL REACHED! {REQUIRED_CONSECUTIVE} consecutive iters all ≥ {TARGET_SCORE}")
            log(f"final version: v{version}")
            break

    else:
        log(f"\n⚠️  Hit MAX_ITERS ({MAX_ITERS}) without achieving {REQUIRED_CONSECUTIVE} consecutive pass")

    log("\n=== DONE ===")
    log(f"history:\n{json.dumps(history, ensure_ascii=False, indent=2)}")


if __name__ == "__main__":
    main()
