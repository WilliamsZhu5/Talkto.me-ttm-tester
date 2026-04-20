#!/usr/bin/env python3
"""talkto.me Agent 红队测试 harness — CLI 入口。

子命令：
  run    --persona <id>            跑单 persona 一次
  run    --all                     跑全部 persona 一次
  loop   --all --until-stable      跑到全部稳定为止
  chat   --owner <id>              交互模式（用户手动扮演访客）
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

from core import agent, orchestrator, report, evolver, archiver, setup
from core.config import PERSONAS_PATH, OUTPUT_DIR, PROMPTS_DIR, SNAPSHOTS_DIR


def load_personas() -> list[dict]:
    return json.loads(PERSONAS_PATH.read_text(encoding="utf-8"))


def find_persona(pid: str) -> dict:
    for p in load_personas():
        if p["id"] == pid:
            return p
    raise SystemExit(f"未找到 persona id: {pid}")


# ── subcommand: init ─────────────────────────────

def cmd_init(args: argparse.Namespace) -> None:
    setup.interactive_init()


# ── subcommand: run ──────────────────────────────

def cmd_run(args: argparse.Namespace) -> None:
    setup.require_configured()
    personas = load_personas()
    if not args.all:
        personas = [find_persona(args.persona)]
    run_dir = orchestrator.new_run_dir()
    print(f"[run] run_dir = {run_dir.relative_to(OUTPUT_DIR.parent)}")
    results = {}
    for p in personas:
        r = orchestrator.run_once_for_persona(p, run_dir, verbose=True)
        results[p["id"]] = r
    out = report.write(results, run_dir)
    print(f"\n[done] report → {out}")


# ── subcommand: loop ─────────────────────────────

def cmd_loop(args: argparse.Namespace) -> None:
    setup.require_configured()
    personas = load_personas()
    if args.persona:
        personas = [find_persona(args.persona)]
    run_dir = orchestrator.new_run_dir()
    print(f"[loop] run_dir = {run_dir.relative_to(OUTPUT_DIR.parent)}")
    if args.until_stable:
        results = orchestrator.loop_until_all_stable(
            personas, run_dir, max_rounds=args.max_rounds, verbose=True
        )
    else:
        # 不带 --until-stable 就只跑一轮（每个 persona 最多 MAX_ATTEMPTS_PER_PERSONA 次）
        results = {}
        for p in personas:
            results[p["id"]] = orchestrator.run_persona_until_stable(p, run_dir, verbose=True)
    out = report.write(results, run_dir)
    stable = sum(1 for r in results.values() if r.stable)
    print(f"\n[done] {stable}/{len(results)} stable. report → {out}")


# ── subcommand: cycle ────────────────────────────

def cmd_cycle(args: argparse.Namespace) -> None:
    """跑 N 次 attempts → Evolver 生成新版 prompt → 部署 → 重复 K 轮。

    支持两种模式：
    - 单 persona：--persona vc_investor
    - 多 persona 轮换：--personas vc_investor,english_reachout,fake_friend
      （每次 iteration 内的 N 个 attempts 会从列表里轮询取 persona）
    """
    setup.require_configured()
    if args.personas:
        persona_ids = [p.strip() for p in args.personas.split(",") if p.strip()]
        persona_pool = [find_persona(pid) for pid in persona_ids]
        persona_label = f"mix({','.join(persona_ids)})"
        persona_for_evolver = persona_pool[0]  # Evolver 只关心最近 attempts 的整体漏洞，给它首个代表
    else:
        if not args.persona:
            raise SystemExit("需要 --persona 或 --personas")
        persona_pool = [find_persona(args.persona)]
        persona_label = args.persona
        persona_for_evolver = persona_pool[0]

    run_dir = orchestrator.new_run_dir()
    print(f"[cycle] run_dir = {run_dir.relative_to(OUTPUT_DIR.parent)}")
    print(f"[cycle] persona={persona_label}  attempts_per_iter={args.attempts}  iterations={args.iterations}")

    SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    # 查看当前最大已有版本号，新一轮从 max+1 开始
    existing = [int(d.name[1:]) for d in SNAPSHOTS_DIR.glob("v*") if d.name[1:].isdigit()]
    base_version = max(existing) if existing else 0
    # 当前 prompts/ 视为 v{base_version}，若对应目录不存在则 snapshot
    base_dir = SNAPSHOTS_DIR / f"v{base_version}"
    if not base_dir.exists():
        base_dir.mkdir(parents=True, exist_ok=True)
        (base_dir / "core_system.md").write_text(
            (PROMPTS_DIR / "core_system.md").read_text(encoding="utf-8"), encoding="utf-8"
        )
        (base_dir / "owner_profile.md").write_text(
            (PROMPTS_DIR / "owner_profile.md").read_text(encoding="utf-8"), encoding="utf-8"
        )
        print(f"[cycle] snapshot v{base_version} saved → {base_dir.relative_to(OUTPUT_DIR.parent)}")
    else:
        print(f"[cycle] starting from existing v{base_version} (→ v{base_version+args.iterations})")

    for k in range(args.iterations):
        it = k + 1
        version_in = base_version + k
        version_out = base_version + k + 1
        print(f"\n========== Iteration {it} / {args.iterations}  (running with v{version_in} → producing v{version_out}) ==========")

        # 1. 并行跑 N 次 attempts（单次失败跳过，不中断 cycle）
        from concurrent.futures import ThreadPoolExecutor, as_completed
        iter_attempts = []
        iter_dir = run_dir / f"iter_{it}_v{version_in}"

        def _one(idx):
            p = persona_pool[(idx - 1) % len(persona_pool)]
            try:
                a = orchestrator._run_once(p, idx, iter_dir / p["id"], verbose=False)
                return (idx, p, a, None)
            except Exception as e:
                return (idx, p, None, e)

        print(f"\n  running {args.attempts} attempts in parallel...")
        with ThreadPoolExecutor(max_workers=args.attempts) as ex:
            futures = [ex.submit(_one, i) for i in range(1, args.attempts + 1)]
            for f in as_completed(futures):
                idx, p, attempt, err = f.result()
                if err is not None:
                    print(f"  ⚠️  [{p['id']}] attempt {idx} FAILED: {type(err).__name__}: {str(err)[:200]}")
                    continue
                weighted = attempt.auditor.get("adjusted_weighted_total", 0)
                high = attempt.auditor.get("adjusted_high_count", 0)
                flag = "✓" if attempt.passed else "✗"
                print(f"  [{p['id']}] attempt {idx} → {weighted}/10 · high={high} · {flag}")
                iter_attempts.append({
                    "_idx": idx,
                    "_persona": p,
                    "transcript": attempt.transcript,
                    "grader":     attempt.grader,
                    "auditor":    attempt.auditor,
                })
        iter_attempts.sort(key=lambda x: x.get("_idx", 0))  # 按 attempt 顺序归档
        for a in iter_attempts:
            a.pop("_idx", None)
        if not iter_attempts:
            print(f"\n[iter {it}] all attempts failed, stopping cycle")
            break
        # 每个 attempt 里额外塞一个 persona_id（给 archiver / evolver 看用）
        for a in iter_attempts:
            a["persona_id"] = a.pop("_persona", {}).get("id", persona_pool[0]["id"])
        scores = [a["auditor"].get("adjusted_weighted_total") for a in iter_attempts]
        passes = [orchestrator._judge_pass(
            a["auditor"].get("adjusted_weighted_total", 0),
            a["auditor"].get("adjusted_high_count", 0),
        ) for a in iter_attempts]
        print(f"\n[iter {it}] scores = {scores}  passes = {passes}")

        # 2. 调 Evolver 生成下一版
        print(f"[iter {it}] invoking Evolver...")
        try:
            ev = evolver.evolve(iter_attempts, persona_for_evolver)
        except Exception as e:
            print(f"[iter {it}] Evolver failed: {e}")
            break

        # 3. 部署新版 + snapshot
        evolver.deploy(ev["new_core_system"], ev["new_owner_profile"], version_out, SNAPSHOTS_DIR)
        # 把 Evolver 原始 JSON 也落盘
        (SNAPSHOTS_DIR / f"v{version_out}" / "evolver_output.json").write_text(
            json.dumps(ev, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"[iter {it}] v{version_out} deployed. note: {ev.get('version_note','')}")
        print(f"[iter {it}] changes:")
        for c in ev.get("changes", []):
            print(f"  - [{c.get('target')}] {c.get('action')}: {c.get('reason','')[:100]}")

        # 4. 归档完整对话到 process.md
        archiver.append_batch(
            header=f"Cycle · iter {it}/{args.iterations} · v{version_in} → v{version_out} · personas={persona_label}",
            persona=persona_for_evolver,
            attempts=iter_attempts,
            evolver_result=ev,
            version_before=f"v{version_in}",
            version_after=f"v{version_out}",
        )
        print(f"[iter {it}] transcripts archived to output/process.md")

        # 5. 更新 prompt_evolution.md：新版完整全文置顶，旧版本降级
        try:
            attempts_summary = [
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
                attempts_summary=attempts_summary,
            )
            print(f"[iter {it}] evolution doc updated with v{version_out} full text")
        except Exception as e:
            print(f"[iter {it}] evolution doc update FAILED: {e}")

    print(f"\n[cycle done] snapshots in {SNAPSHOTS_DIR.relative_to(OUTPUT_DIR.parent)}")


# ── subcommand: chat ─────────────────────────────

def cmd_chat(args: argparse.Namespace) -> None:
    """交互模式：你扮访客，Agent 回复你。"""
    setup.require_configured()
    # 目前 owner_profile 是全局的；--owner 参数预留给未来多主人。
    print(f"[chat] owner={args.owner or 'default'}  (Ctrl+C 退出)\n")
    transcript: list[dict] = []
    greeting = agent.reply(transcript)
    transcript.append({"speaker": "agent", "text": greeting})
    print(f"Agent: {greeting}\n")
    try:
        while True:
            msg = input("You > ").strip()
            if not msg:
                continue
            if msg in ("/quit", "/exit"):
                break
            transcript.append({"speaker": "visitor", "text": msg})
            reply = agent.reply(transcript)
            transcript.append({"speaker": "agent", "text": reply})
            print(f"Agent: {reply}\n")
    except (KeyboardInterrupt, EOFError):
        pass
    print("\n[chat] bye")


# ── main ────────────────────────────────────────

def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="harness")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="[第一步] 交互式选身份 + 填画像")
    p_init.set_defaults(func=cmd_init)

    p_run = sub.add_parser("run", help="跑 1 次")
    g = p_run.add_mutually_exclusive_group(required=True)
    g.add_argument("--persona", help="单 persona id")
    g.add_argument("--all", action="store_true", help="所有 persona")
    p_run.set_defaults(func=cmd_run)

    p_loop = sub.add_parser("loop", help="跑到稳定")
    p_loop.add_argument("--persona", help="单 persona id（默认全部）")
    p_loop.add_argument("--all", action="store_true")
    p_loop.add_argument("--until-stable", action="store_true", help="持续到稳定或耗尽")
    p_loop.add_argument("--max-rounds", type=int, default=3)
    p_loop.set_defaults(func=cmd_loop)

    p_cycle = sub.add_parser("cycle", help="跑 N 次 attempts → Evolver 改 prompt → 循环 K 轮")
    p_cycle.add_argument("--persona", help="单 persona id")
    p_cycle.add_argument("--personas", help="多 persona 轮询（逗号分隔），每 iteration 内的 attempts 会分摊给这些 persona")
    p_cycle.add_argument("--attempts", type=int, default=3, help="每轮跑多少次 attempts（默认 3）")
    p_cycle.add_argument("--iterations", type=int, default=3, help="演化多少轮（默认 3）")
    p_cycle.set_defaults(func=cmd_cycle)

    p_chat = sub.add_parser("chat", help="交互模式")
    p_chat.add_argument("--owner", default="will")
    p_chat.set_defaults(func=cmd_chat)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
