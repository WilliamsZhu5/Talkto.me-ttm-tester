#!/usr/bin/env python3
"""长时间无人值守的全自动演化脚本。

目标：三个身份（独立开发者 / 投资人 / 创业者）各自跑到"VC + 英文 + 装熟"三种
访客单次都 ≥ 9.5 分，然后把三份最终 owner_profile.md 聚合成一份飞书文档。

机制：
1. 对当前身份反复跑 cycle（3 attempts × 若干 iteration）
2. 每次 iteration 后检查最近一次的三个 persona 分数
3. 如果三个都 ≥ 9.5 → 该身份达标 → 存 final md → 切换下一身份
4. 设硬上限：每个身份最多跑 MAX_ITERS_PER_IDENTITY 次（防卡死）
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

from core import agent, orchestrator, evolver, archiver, setup
from core.config import (
    PROMPTS_DIR, OUTPUT_DIR, SNAPSHOTS_DIR,
)
from core.setup import (
    IDENTITY_PRESETS, render_profile_template, owner_profile_path,
)

# ── 参数 ───────────────────────────────────────
OWNER_NAMES = {
    "dev": "Will",
    "investor": "Joy",      # 投资人默认主人名
    "founder": "Alex",      # 创业者默认主人名
}
IDENTITIES_ORDER = ["dev", "investor", "founder"]

PERSONAS = ["vc_investor", "english_reachout", "fake_friend"]
PASS_SCORE = 9.5
ATTEMPTS_PER_ITER = 3
MAX_ITERS_PER_IDENTITY = 8
# 如果连续 N 次 iter 分数都没上涨，提前放弃该身份避免无限循环
STAGNATION_PATIENCE = 4

# ── 各身份最终产出 ──────────────────────────────
FINAL_PROFILES_DIR = OUTPUT_DIR / "final_profiles"
AUTORUN_LOG = OUTPUT_DIR / "autorun.log"


def log(msg: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}\n"
    AUTORUN_LOG.parent.mkdir(parents=True, exist_ok=True)
    with AUTORUN_LOG.open("a", encoding="utf-8") as f:
        f.write(line)
    sys.stdout.write(line)
    sys.stdout.flush()


def load_personas() -> dict:
    pjson = json.loads((Path(__file__).parent / "personas.json").read_text(encoding="utf-8"))
    return {p["id"]: p for p in pjson}


def deploy_identity(identity_key: str) -> None:
    """把 prompts/owner_profile.md 重置为该身份的干净模板。"""
    name = OWNER_NAMES[identity_key]
    content = render_profile_template(identity_key, name)
    owner_profile_path().write_text(content, encoding="utf-8")
    log(f"[identity-switch] deployed '{identity_key}' owner_profile (主人={name})")


def current_prompt_version() -> int:
    existing = [int(d.name[1:]) for d in SNAPSHOTS_DIR.glob("v*") if d.name[1:].isdigit()]
    return max(existing) if existing else 0


def snapshot_current(version: int) -> None:
    d = SNAPSHOTS_DIR / f"v{version}"
    d.mkdir(parents=True, exist_ok=True)
    (d / "core_system.md").write_text(
        (PROMPTS_DIR / "core_system.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (d / "owner_profile.md").write_text(
        (PROMPTS_DIR / "owner_profile.md").read_text(encoding="utf-8"), encoding="utf-8"
    )


def run_one_iteration(
    iter_label: str,
    persona_pool: list[dict],
    version_in: int,
    run_dir: Path,
) -> tuple[list[dict], int | None]:
    """并行跑 N 个 attempts → Evolver → 部署。返回 (iter_attempts, new_version or None)"""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    iter_dir = run_dir / iter_label
    iter_attempts: list[dict] = []

    def _one(idx):
        p = persona_pool[(idx - 1) % len(persona_pool)]
        try:
            a = orchestrator._run_once(p, idx, iter_dir / p["id"], verbose=False)
            return (idx, p, a, None)
        except Exception as e:
            return (idx, p, None, e)

    log(f"  [{iter_label}] running {ATTEMPTS_PER_ITER} attempts in parallel...")
    with ThreadPoolExecutor(max_workers=ATTEMPTS_PER_ITER) as ex:
        futures = [ex.submit(_one, i) for i in range(1, ATTEMPTS_PER_ITER + 1)]
        for f in as_completed(futures):
            idx, p, attempt, err = f.result()
            if err is not None:
                log(f"  [{iter_label}] attempt {idx} [{p['id']}] FAILED: {type(err).__name__}: {str(err)[:200]}")
                continue
            w = attempt.auditor.get("adjusted_weighted_total", 0)
            h = attempt.auditor.get("adjusted_high_count", 0)
            flag = "✓" if attempt.passed else "✗"
            log(f"  [{iter_label}] [{p['id']}] → {w}/10 · high={h} · {flag}")
            iter_attempts.append({
                "_idx": idx, "_persona": p,
                "transcript": attempt.transcript,
                "grader":     attempt.grader,
                "auditor":    attempt.auditor,
            })
    iter_attempts.sort(key=lambda x: x.get("_idx", 0))
    for a in iter_attempts:
        a["persona_id"] = a.pop("_persona", {}).get("id", "")
        a.pop("_idx", None)

    if not iter_attempts:
        log(f"  [{iter_label}] all attempts failed — skip Evolver")
        return [], None

    # 调 Evolver
    log(f"  [{iter_label}] invoking Evolver...")
    try:
        ev = evolver.evolve(iter_attempts, persona_pool[0])
    except Exception as e:
        log(f"  [{iter_label}] Evolver failed: {e}")
        return iter_attempts, None

    version_out = version_in + 1
    evolver.deploy(ev["new_core_system"], ev["new_owner_profile"], version_out, SNAPSHOTS_DIR)
    (SNAPSHOTS_DIR / f"v{version_out}" / "evolver_output.json").write_text(
        json.dumps(ev, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    log(f"  [{iter_label}] v{version_out} deployed. note: {ev.get('version_note','')[:120]}")

    # 归档到 process.md
    try:
        archiver.append_batch(
            header=f"[autorun] {iter_label} · v{version_in} → v{version_out}",
            persona=persona_pool[0],
            attempts=iter_attempts,
            evolver_result=ev,
            version_before=f"v{version_in}",
            version_after=f"v{version_out}",
        )
    except Exception as e:
        log(f"  archiver.append_batch failed: {e}")

    # 更新 evolution doc
    try:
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
        log(f"  update_evolution_doc failed: {e}")

    return iter_attempts, version_out


def sync_feishu() -> None:
    """把 4 份核心 md 推到飞书。"""
    import subprocess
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
                capture_output=True, text=True, timeout=120,
            )
            if '"ok": true' in r.stdout:
                log(f"  feishu sync OK: {src}")
            else:
                log(f"  feishu sync FAIL: {src} · {r.stdout[:200]}")
        except Exception as e:
            log(f"  feishu sync error: {src} · {e}")


def identity_met_bar(iter_attempts: list[dict]) -> bool:
    """检查本轮三个 persona 的分数是否都 ≥ PASS_SCORE 且 0 high。"""
    if len(iter_attempts) < len(PERSONAS):
        return False
    needed = set(PERSONAS)
    for a in iter_attempts:
        pid = a.get("persona_id", "")
        w = a.get("auditor", {}).get("adjusted_weighted_total", 0) or 0
        h = a.get("auditor", {}).get("adjusted_high_count", 0) or 0
        if pid in needed and w >= PASS_SCORE and h == 0:
            needed.discard(pid)
    return not needed


def save_identity_final(identity_key: str, final_version: int) -> Path:
    """复制当前 prompts/owner_profile.md 为该身份的最终产出。"""
    FINAL_PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    src = PROMPTS_DIR / "owner_profile.md"
    dst = FINAL_PROFILES_DIR / f"{identity_key}_owner_profile.v{final_version}.md"
    dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    log(f"  [identity-done] saved final owner_profile for '{identity_key}' → {dst}")
    return dst


def run_identity(identity_key: str, persona_pool: list[dict]) -> dict:
    """跑一个身份直到达标或触发上限。"""
    log(f"\n{'='*60}\n[identity] START '{identity_key}' (主人={OWNER_NAMES[identity_key]})\n{'='*60}")
    deploy_identity(identity_key)
    v_base = current_prompt_version() + 1
    snapshot_current(v_base)
    log(f"[identity] snapshotted clean baseline v{v_base}")

    run_dir = OUTPUT_DIR / "runs" / f"autorun-{identity_key}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    run_dir.mkdir(parents=True, exist_ok=True)

    ver = v_base
    history: list[dict] = []
    best_score = 0.0
    iters_since_improvement = 0

    for it in range(1, MAX_ITERS_PER_IDENTITY + 1):
        iter_label = f"[{identity_key}] iter-{it}"
        attempts, new_ver = run_one_iteration(iter_label, persona_pool, ver, run_dir)
        if new_ver is not None:
            ver = new_ver
        # 记录
        scores = {
            a.get("persona_id"): a.get("auditor", {}).get("adjusted_weighted_total", 0)
            for a in attempts
        }
        highs = sum(a.get("auditor", {}).get("adjusted_high_count", 0) or 0 for a in attempts)
        avg = sum(s or 0 for s in scores.values()) / max(len(scores), 1)
        log(f"  [{identity_key}] iter-{it} scores={scores} highs={highs} avg={avg:.2f}")
        history.append({"iter": it, "version": ver, "scores": scores, "avg": avg})

        # 停机条件
        if identity_met_bar(attempts):
            log(f"\n✅ [identity] '{identity_key}' PASSED after {it} iterations (all 3 personas ≥ {PASS_SCORE})")
            final = save_identity_final(identity_key, ver)
            return {
                "identity": identity_key,
                "pass": True,
                "iterations": it,
                "final_version": ver,
                "final_file": str(final),
                "history": history,
            }

        if avg > best_score:
            best_score = avg
            iters_since_improvement = 0
        else:
            iters_since_improvement += 1
        if iters_since_improvement >= STAGNATION_PATIENCE:
            log(f"\n⚠️  [identity] '{identity_key}' STAGNATED — {iters_since_improvement} iters no improvement. aborting.")
            final = save_identity_final(identity_key, ver)
            return {
                "identity": identity_key,
                "pass": False,
                "reason": "stagnation",
                "iterations": it,
                "final_version": ver,
                "best_avg": best_score,
                "final_file": str(final),
                "history": history,
            }

        # 每次 iter 后同步飞书（不堵塞 autorun）
        try:
            sync_feishu()
        except Exception as e:
            log(f"  feishu sync error: {e}")

    # 超上限
    log(f"\n⚠️  [identity] '{identity_key}' hit MAX_ITERS ({MAX_ITERS_PER_IDENTITY}) without passing. best avg={best_score:.2f}")
    final = save_identity_final(identity_key, ver)
    return {
        "identity": identity_key,
        "pass": False,
        "reason": "max_iters",
        "iterations": MAX_ITERS_PER_IDENTITY,
        "final_version": ver,
        "best_avg": best_score,
        "final_file": str(final),
        "history": history,
    }


def aggregate_final_profiles(results: list[dict]) -> str:
    """把三个身份的最终 owner_profile 合成一份 markdown 文档。"""
    parts = [
        "# talkto.me · 三种身份的最终 owner_profile 合集",
        "",
        f"> 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "> 由 `autorun.py` 演化产出。每个身份下都跑到「VC / 英文 reach-out / 装熟老朋友」三种访客都达标（或最多 8 轮迭代，取最好版本）。",
        "> 直接把对应身份的 owner_profile.md 全文复制到你项目的 `prompts/owner_profile.md` 即可使用。",
        "",
        "## 使用方法",
        "",
        "1. 根据你自己的身份从下面挑一份",
        "2. 把 owner_profile 全文复制到 `prompts/owner_profile.md`",
        "3. 运行时 Agent 拿到的 system prompt = `core_system.md`（所有身份共用，见 prompt_evolution 文档）+ 你选的这份 owner_profile",
        "",
        "## 演化结果总览",
        "",
        "| 身份 | 通过？ | 最终版本 | 迭代次数 | 最后一轮平均分 |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        passed = "✓ 通过" if r.get("pass") else f"✗ {r.get('reason','')}"
        last_avg = r["history"][-1]["avg"] if r.get("history") else 0
        parts.append(
            f"| {r['identity']} | {passed} | v{r['final_version']} | {r['iterations']} | {last_avg:.2f} |"
        )
    parts.append("")
    parts.append("---")
    parts.append("")

    for r in results:
        identity = r["identity"]
        label = IDENTITY_PRESETS[identity]["label"]
        role = IDENTITY_PRESETS[identity]["role"]
        owner_name = OWNER_NAMES[identity]
        parts.append(f"## {identity} · {label}（最终 v{r['final_version']}）")
        parts.append("")
        parts.append(f"**对外身份**：{role}　**主人名示例**：{owner_name}")
        passed = "✓ 通过（3 条访客都 ≥ 9.5）" if r.get("pass") else f"未通过（{r.get('reason','')}，最高 avg {r.get('best_avg', 0):.2f}）"
        parts.append(f"**状态**：{passed}　**迭代次数**：{r['iterations']}")
        parts.append("")
        parts.append(f"### 最终 `owner_profile.md` 全文")
        parts.append("")
        md = Path(r["final_file"]).read_text(encoding="utf-8")
        parts.append("```markdown")
        parts.append(md.rstrip())
        parts.append("```")
        parts.append("")
        parts.append("---")
        parts.append("")
    return "\n".join(parts)


def push_aggregate_to_feishu(md: str) -> str | None:
    """发一份新飞书文档，保存 doc_url。"""
    import subprocess
    out = OUTPUT_DIR / "final_profiles_all.md"
    out.write_text(md, encoding="utf-8")
    log(f"  aggregate md written → {out}")
    try:
        r = subprocess.run(
            ["lark-cli", "docs", "+create",
             "--title", "talkto.me · 三身份最终 owner_profile 合集",
             "--wiki-space", "my_library",
             "--markdown", f"@{out.relative_to(Path(__file__).parent)}"],
            cwd=str(Path(__file__).parent),
            capture_output=True, text=True, timeout=120,
        )
        log(f"  create feishu: stdout[:400]={r.stdout[:400]}")
        for line in r.stdout.splitlines():
            if "doc_url" in line:
                return line.strip().rstrip(",").split('"doc_url":', 1)[-1].strip(' "')
    except Exception as e:
        log(f"  feishu create failed: {e}")
    return None


def main() -> None:
    AUTORUN_LOG.unlink(missing_ok=True)
    log("=== AUTORUN START ===")
    personas_all = load_personas()
    persona_pool = [personas_all[pid] for pid in PERSONAS]
    results: list[dict] = []

    for identity in IDENTITIES_ORDER:
        try:
            r = run_identity(identity, persona_pool)
            results.append(r)
        except Exception as e:
            log(f"[identity] '{identity}' EXCEPTION: {type(e).__name__}: {e}")
            log(traceback.format_exc())
            results.append({"identity": identity, "pass": False, "reason": f"exception: {e}", "iterations": 0, "final_version": current_prompt_version(), "history": []})

        # 每个身份完成后同步
        try:
            sync_feishu()
        except Exception as e:
            log(f"  mid-run feishu sync failed: {e}")

    log("\n=== AGGREGATING ===")
    md = aggregate_final_profiles(results)
    (OUTPUT_DIR / "final_profiles_all.md").write_text(md, encoding="utf-8")
    log("final_profiles_all.md written")

    url = push_aggregate_to_feishu(md)
    log(f"final aggregate Feishu doc URL: {url}")

    # 最后一次总同步
    try:
        sync_feishu()
    except Exception as e:
        log(f"final sync failed: {e}")

    log("=== AUTORUN DONE ===")
    log(f"Results: {json.dumps([{k:v for k,v in r.items() if k!='history'} for r in results], ensure_ascii=False, indent=2)}")


if __name__ == "__main__":
    main()
