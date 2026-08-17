from __future__ import annotations

from pathlib import Path

from app.agents.nl2sql_agent import NL2SQLAgent
from app.api.schemas import ChatRequest
from app.eval.questions import EVAL_QUESTIONS


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    agent = NL2SQLAgent.from_paths(root / "semantic_layer" / "semantic.yml", root / "data" / "insightagent.duckdb")
    successes = 0
    blocked = 0
    for question in EVAL_QUESTIONS:
        response = agent.answer(ChatRequest(question=question))
        ok = bool(response.rows) or response.confidence <= 0.35
        successes += int(ok)
        blocked += int(response.confidence <= 0.35)
        status = "OK" if ok else "FAIL"
        print(f"[{status}] {question} -> rows={len(response.rows)} confidence={response.confidence:.2f}")
    executable = len(EVAL_QUESTIONS) - blocked
    print(
        {
            "questions": len(EVAL_QUESTIONS),
            "successes": successes,
            "clarification_or_blocked": blocked,
            "execution_success_rate": round((successes - blocked) / max(executable, 1), 3),
        }
    )


if __name__ == "__main__":
    main()
