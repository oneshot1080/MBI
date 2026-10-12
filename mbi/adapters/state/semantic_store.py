"""Semantic incident vector index adapter backed by SQLite."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from mbi.adapters.analysis.semantic_matcher import TFIDFVectorEncoder, cosine_similarity
from mbi.domain.vectors import SemanticMatch


class SemanticIncidentIndex:
    """Semantic vector storage and retrieval index backed by SQLite."""

    def __init__(self, db_path: Path, encoder: TFIDFVectorEncoder | None = None) -> None:
        self.db_path = db_path
        self.encoder = encoder or TFIDFVectorEncoder()

    def _ensure_table(self, connection: sqlite3.Connection) -> None:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS incident_semantic_vectors(
                incident_id TEXT PRIMARY KEY,
                text_content TEXT NOT NULL,
                vector_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(incident_id) REFERENCES incidents(incident_id) ON DELETE CASCADE
            )
            """
        )

    def index_incident(self, incident_id: str, text: str) -> None:
        """Encode and persist an incident's vector representation."""
        if not incident_id or not text.strip():
            return
        vector = self.encoder.encode(text)
        now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")

        with sqlite3.connect(self.db_path) as connection:
            self._ensure_table(connection)
            connection.execute(
                """
                INSERT INTO incident_semantic_vectors(incident_id, text_content, vector_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(incident_id) DO UPDATE SET
                  text_content = excluded.text_content,
                  vector_json = excluded.vector_json,
                  updated_at = excluded.updated_at
                """,
                (incident_id, text, json.dumps(vector), now_iso),
            )
            connection.commit()

    def delete_incident(self, incident_id: str) -> None:
        """Remove an incident from the vector index."""
        try:
            with sqlite3.connect(self.db_path) as connection:
                connection.execute(
                    "DELETE FROM incident_semantic_vectors WHERE incident_id = ?",
                    (incident_id,),
                )
                connection.commit()
        except sqlite3.OperationalError:
            pass

    def search(
        self,
        query_text: str,
        top_k: int = 5,
        min_score: float = 0.80,
    ) -> list[SemanticMatch]:
        """Search top-k incidents with cosine similarity >= min_score."""
        if not query_text.strip() or not self.db_path.is_file():
            return []

        query_vec = self.encoder.encode(query_text)
        matches: list[SemanticMatch] = []

        try:
            with sqlite3.connect(self.db_path) as connection:
                self._ensure_table(connection)
                rows = connection.execute(
                    "SELECT incident_id, text_content, vector_json FROM incident_semantic_vectors"
                ).fetchall()
        except sqlite3.OperationalError:
            return []

        for inc_id, text, vec_json in rows:
            try:
                vec = json.loads(vec_json)
                score = cosine_similarity(query_vec, vec)
                if score >= min_score:
                    matches.append(SemanticMatch(incident_id=inc_id, score=score, matched_text=text))
            except Exception:
                continue

        matches.sort(key=lambda item: item.score, reverse=True)
        return matches[:top_k]
