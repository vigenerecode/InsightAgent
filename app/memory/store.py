from __future__ import annotations

import json
import re
from pathlib import Path

from app.memory.schemas import ConversationTopicSummary, DatasourceProfileCard


class JsonMemoryStore:
    """Small JSON-backed store for precise, replaceable agent memory records."""

    def __init__(self, root: str | Path = "data/memory") -> None:
        self.root = Path(root)
        self.profile_dir = self.root / "profile_cards"
        self.summary_dir = self.root / "topic_summaries"

    def load_profile_card(self, session_id: str, datasource_id: str) -> DatasourceProfileCard | None:
        path = self._profile_path(session_id, datasource_id)
        if not path.exists():
            return None
        return DatasourceProfileCard.model_validate_json(path.read_text(encoding="utf-8"))

    def save_profile_card(self, card: DatasourceProfileCard) -> None:
        path = self._profile_path(card.session_id, card.datasource_id)
        self._write_json(path, card.model_dump(mode="json"))

    def load_topic_summary(self, session_id: str) -> ConversationTopicSummary | None:
        path = self._summary_path(session_id)
        if not path.exists():
            return None
        return ConversationTopicSummary.model_validate_json(path.read_text(encoding="utf-8"))

    def save_topic_summary(self, summary: ConversationTopicSummary) -> None:
        path = self._summary_path(summary.session_id)
        self._write_json(path, summary.model_dump(mode="json"))

    def _profile_path(self, session_id: str, datasource_id: str) -> Path:
        return self.profile_dir / f"{self._safe_key(session_id)}__{self._safe_key(datasource_id)}.json"

    def _summary_path(self, session_id: str) -> Path:
        return self.summary_dir / f"{self._safe_key(session_id)}.json"

    @staticmethod
    def _safe_key(value: str) -> str:
        safe = re.sub(r"[^0-9A-Za-z_.-]+", "_", value.strip())
        return safe[:160] or "default"

    @staticmethod
    def _write_json(path: Path, payload: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
