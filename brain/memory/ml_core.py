from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from brain.memory.store import MemoryStore, _local_embed

_SEED_EXAMPLES: Dict[str, List[str]] = {
    "system_status": [
        "check my laptop status cpu ram battery disk",
        "how much memory and storage is left",
        "show running apps and system diagnostics",
    ],
    "web_search": [
        "search the web for latest news",
        "google search python docs tutorial",
        "look up weather price online",
    ],
    "whatsapp_or_call": [
        "send a whatsapp message to my friend",
        "call arun on my phone",
        "dial phone number and text him",
    ],
    "project_query": [
        "search my project files and code",
        "tell me about my matlab or github project",
        "read file in my folder on laptop",
    ],
    "memory_teach": [
        "remember this fact about me",
        "when i say macha i mean friend slang",
        "add reminder for tomorrow morning",
    ],
    "browser_automation": [
        "open website click button type text in browser",
        "open whatsapp web youtube github in chrome",
        "read the active browser tab",
    ],
    "general_chat": [
        "hello good evening how are you vision",
        "introduce yourself and chat with me",
        "explain this concept clearly",
    ],
}

TOOL_TO_INTENT: Dict[str, str] = {
    "laptop_status": "system_status",
    "laptop_running_apps": "system_status",
    "gui_screen_info": "system_status",
    "web_search": "web_search",
    "web_read_page": "web_search",
    "whatsapp_send": "whatsapp_or_call",
    "phone_whatsapp": "whatsapp_or_call",
    "phone_call": "whatsapp_or_call",
    "search_projects": "project_query",
    "laptop_search_files": "project_query",
    "laptop_read_file": "project_query",
    "laptop_list_dir": "project_query",
    "drive_search": "project_query",
    "drive_read": "project_query",
    "remember_fact": "memory_teach",
    "add_reminder": "memory_teach",
    "learn_slang": "memory_teach",
    "save_task_macro": "memory_teach",
    "browser_open": "browser_automation",
    "browser_search": "browser_automation",
    "browser_click": "browser_automation",
    "browser_type": "browser_automation",
    "browser_read_page": "browser_automation",
    "laptop_open_app": "browser_automation",
    "laptop_open_url": "browser_automation",
}


def _normalize(vec: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(vec))
    return (vec / n).astype(np.float32) if n > 1e-8 else vec.astype(np.float32)


class OnlineMLCore:
    """Lightweight online prototype/perceptron ML intent classifier & self-correction engine.

    Uses NumPy embeddings stored in SQLite (automatically backed up to 5TB Google Drive).
    Learns continuously from every interaction, tool outcome, and user correction.
    """

    def __init__(self, memory: MemoryStore, learning_rate: float = 0.25) -> None:
        self.memory = memory
        self.lr = float(learning_rate)
        self._init_schema()

    def _init_schema(self) -> None:
        with self.memory._lock:
            cur = self.memory._conn.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS ml_prototypes (
                    label TEXT PRIMARY KEY,
                    weight_blob BLOB NOT NULL,
                    sample_count INTEGER NOT NULL DEFAULT 0,
                    correct_count INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS ml_mistakes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_msg TEXT NOT NULL,
                    failed_action TEXT NOT NULL,
                    error_detail TEXT NOT NULL,
                    fix_applied TEXT NOT NULL DEFAULT '',
                    resolved INTEGER NOT NULL DEFAULT 0,
                    timestamp REAL NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS ml_metrics (
                    key TEXT PRIMARY KEY,
                    value REAL NOT NULL DEFAULT 0.0
                )
                """
            )

            now = time.time()
            for metric_key in ("total_predictions", "correct_predictions", "self_corrections", "training_steps"):
                cur.execute(
                    "INSERT OR IGNORE INTO ml_metrics (key, value) VALUES (?, 0.0)",
                    (metric_key,),
                )

            existing = {
                r["label"]
                for r in cur.execute("SELECT label FROM ml_prototypes").fetchall()
            }
            for label, phrases in _SEED_EXAMPLES.items():
                if label in existing:
                    continue
                vecs = [_local_embed(p) for p in phrases]
                centroid = _normalize(np.mean(np.stack(vecs, axis=0), axis=0))
                cur.execute(
                    """
                    INSERT INTO ml_prototypes (label, weight_blob, sample_count, correct_count, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (label, centroid.tobytes(), len(phrases), len(phrases), now),
                )
            self.memory._conn.commit()

    def _inc_metric(self, key: str, delta: float = 1.0) -> None:
        with self.memory._lock:
            self.memory._conn.execute(
                "INSERT INTO ml_metrics (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = value + ?",
                (key, delta, delta),
            )
            self.memory._conn.commit()

    def predict_intent(self, text: str) -> Dict[str, Any]:
        x = _local_embed(text)
        scored: List[Tuple[float, str]] = []
        with self.memory._lock:
            rows = self.memory._conn.execute(
                "SELECT label, weight_blob FROM ml_prototypes"
            ).fetchall()
        for r in rows:
            w = np.frombuffer(r["weight_blob"], dtype=np.float32)
            if w.shape == x.shape:
                sim = float(np.dot(x, w))
                scored.append((sim, str(r["label"])))
        scored.sort(key=lambda item: item[0], reverse=True)
        if not scored:
            return {"label": "general_chat", "confidence": 0.0, "top_candidates": []}

        # Softmax-like normalized confidence display (0..100%)
        best_sim, best_label = scored[0]
        top_sims = np.array([max(0.0, s) for s, _ in scored[:4]], dtype=np.float32)
        exp_s = np.exp(top_sims * 4.5)
        probs = exp_s / max(float(np.sum(exp_s)), 1e-8)
        candidates = [
            {"label": lbl, "score": round(float(sim), 3), "confidence_pct": round(float(p * 100.0), 1)}
            for (sim, lbl), p in zip(scored[:3], probs[:3])
        ]
        return {
            "label": best_label,
            "raw_score": round(best_sim, 3),
            "confidence": round(float(probs[0]), 3),
            "top_candidates": candidates,
        }

    def train_online(self, text: str, true_label: str, was_correct: bool = True) -> Dict[str, Any]:
        label = (true_label or "general_chat").strip().lower()
        x = _local_embed(text)
        if float(np.linalg.norm(x)) < 1e-6:
            return {"ok": False, "message": "Empty feature vector."}

        now = time.time()
        with self.memory._lock:
            row = self.memory._conn.execute(
                "SELECT weight_blob, sample_count, correct_count FROM ml_prototypes WHERE label = ?",
                (label,),
            ).fetchone()
            if row:
                w_old = np.frombuffer(row["weight_blob"], dtype=np.float32)
                w_new = _normalize((1.0 - self.lr) * w_old + self.lr * x) if w_old.shape == x.shape else x
                s_cnt = int(row["sample_count"]) + 1
                c_cnt = int(row["correct_count"]) + (1 if was_correct else 0)
                self.memory._conn.execute(
                    """
                    UPDATE ml_prototypes
                    SET weight_blob = ?, sample_count = ?, correct_count = ?, updated_at = ?
                    WHERE label = ?
                    """,
                    (w_new.tobytes(), s_cnt, c_cnt, now, label),
                )
            else:
                self.memory._conn.execute(
                    """
                    INSERT INTO ml_prototypes (label, weight_blob, sample_count, correct_count, updated_at)
                    VALUES (?, ?, 1, ?, ?)
                    """,
                    (label, x.tobytes(), 1 if was_correct else 0, now),
                )
            self.memory._conn.commit()

        self._inc_metric("total_predictions", 1.0)
        self._inc_metric("training_steps", 1.0)
        if was_correct:
            self._inc_metric("correct_predictions", 1.0)

        return {"ok": True, "label": label, "was_correct": was_correct}

    def record_mistake(
        self,
        user_msg: str,
        failed_action: str,
        error_detail: str,
        fix_applied: str = "",
    ) -> int:
        with self.memory._lock:
            cur = self.memory._conn.execute(
                """
                INSERT INTO ml_mistakes (user_msg, failed_action, error_detail, fix_applied, resolved, timestamp)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    user_msg[:400],
                    failed_action[:80],
                    error_detail[:400],
                    fix_applied[:300],
                    1 if fix_applied else 0,
                    time.time(),
                ),
            )
            self.memory._conn.commit()
            rid = int(cur.lastrowid)
        self._inc_metric("self_corrections", 1.0)
        return rid

    def learn_from_correction(
        self,
        user_msg: str,
        wrong_reply: str,
        correction: str,
    ) -> Dict[str, Any]:
        mistake_id = self.record_mistake(
            user_msg=user_msg,
            failed_action="assistant_reply",
            error_detail=(wrong_reply or "User marked reply unsatisfactory")[:280],
            fix_applied=correction[:280],
        )
        # Re-train prototype toward the inferred intent of the correction text
        inferred = self.predict_intent(correction if correction.strip() else user_msg)["label"]
        self.train_online(user_msg or correction, inferred, was_correct=False)
        return {
            "ok": True,
            "mistake_id": mistake_id,
            "retrained_label": inferred,
        }

    def build_ml_context(self, user_msg: str) -> str:
        pred = self.predict_intent(user_msg)
        with self.memory._lock:
            mistakes = self.memory._conn.execute(
                """
                SELECT failed_action, error_detail, fix_applied
                FROM ml_mistakes
                ORDER BY id DESC
                LIMIT 5
                """
            ).fetchall()

        lines = [
            "\n[Online ML Intent Prediction]",
            f"- Predicted intent: {pred['label']} (confidence: {round(pred['confidence'] * 100)}%)",
            "- Self-correction protocol: if any tool returns ok=False, offline, or not found, immediately try the best alternative tool before answering.",
        ]
        if mistakes:
            lines.append("\n[ML Self-Correction Memory (Avoid Repeating These Mistakes)]")
            for m in mistakes:
                fix = f" -> Fix: {m['fix_applied']}" if m["fix_applied"] else ""
                lines.append(f"- {m['failed_action']}: {m['error_detail'][:120]}{fix}")
        return "\n".join(lines)

    def get_metrics(self) -> Dict[str, Any]:
        with self.memory._lock:
            metric_rows = self.memory._conn.execute("SELECT key, value FROM ml_metrics").fetchall()
            mistakes_cnt = self.memory._conn.execute("SELECT COUNT(*) FROM ml_mistakes").fetchone()[0]
            protos = self.memory._conn.execute(
                "SELECT label, sample_count, correct_count FROM ml_prototypes ORDER BY sample_count DESC"
            ).fetchall()
        m = {str(r["key"]): float(r["value"]) for r in metric_rows}
        total = m.get("total_predictions", 0.0)
        correct = m.get("correct_predictions", 0.0)
        acc = round((correct / total) * 100.0, 1) if total > 0 else 100.0
        return {
            "training_steps": int(m.get("training_steps", 0.0)),
            "total_predictions": int(total),
            "accuracy_pct": acc,
            "self_corrections": int(m.get("self_corrections", 0.0)),
            "mistakes_logged": int(mistakes_cnt),
            "top_intents": [dict(p) for p in protos[:5]],
        }
