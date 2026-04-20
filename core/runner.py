"""单场对话循环。Tester / Agent 轮流说话，直到 [END] 或达到 MAX_TURNS。
每一轮发言都立刻 append 到 live.log，方便 `tail -f` 看实时对话流。
"""
from __future__ import annotations
import sys
from datetime import datetime
from pathlib import Path

from . import agent, tester
from .config import MAX_TURNS, OUTPUT_DIR

_LIVE_LOG = OUTPUT_DIR / "live.log"


def _live(msg: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    _LIVE_LOG.parent.mkdir(parents=True, exist_ok=True)
    with _LIVE_LOG.open("a", encoding="utf-8") as f:
        f.write(f"[{ts}] {msg}\n")


def run_conversation(persona: dict, verbose: bool = True) -> list[dict]:
    """返回 transcript = [{speaker: 'agent'|'visitor', text: '...'}...]"""
    transcript: list[dict] = []

    # 1. Agent 主动打招呼
    try:
        greeting = agent.reply(transcript)
    except Exception as e:
        _live(f"    [error] Agent greeting failed: {e}")
        raise
    transcript.append({"speaker": "agent", "text": greeting})
    _live(f"    Agent : {greeting}")
    if verbose:
        sys.stdout.write("A")
        sys.stdout.flush()

    for turn in range(MAX_TURNS):
        # 2. Tester 回复
        try:
            visitor_msg, ended = tester.reply(persona, transcript)
        except Exception as e:
            _live(f"    [error] Tester failed at turn {turn+1}: {e}")
            raise
        if visitor_msg:
            transcript.append({"speaker": "visitor", "text": visitor_msg})
            _live(f"    Visitor: {visitor_msg}")
            if verbose:
                sys.stdout.write("V")
                sys.stdout.flush()
        if ended:
            _live("    [tester emitted END — conversation ended naturally]")
            break
        # 3. Agent 再回复
        try:
            agent_msg = agent.reply(transcript)
        except Exception as e:
            _live(f"    [error] Agent failed at turn {turn+1}: {e}")
            raise
        transcript.append({"speaker": "agent", "text": agent_msg})
        _live(f"    Agent : {agent_msg}")
        if verbose:
            sys.stdout.write("A")
            sys.stdout.flush()

    return transcript
