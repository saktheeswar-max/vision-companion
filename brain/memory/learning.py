from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List, Optional

from brain.memory.store import MemoryStore

_DEFAULT_ARMS: Dict[str, List[str]] = {
    "tone": ["balanced_stark", "casual_slang", "formal_jarvis"],
    "length": ["concise", "ultra_brief", "detailed"],
    "proactiveness": ["direct", "suggest_next"],
}

_SLANG_TEACH_RE = re.compile(
    r"(?:when i say|if i say)\s+['\"]?([^'\",]+?)['\"]?\s+(?:i mean|it means|means)\s+['\"]?(.+?)['\"]?\.?$",
    re.IGNORECASE,
)
_SHORT_SLANG_RE = re.compile(
    r"^remember slang[:\s]+['\"]?([^'\"=]+?)['\"]?\s*(?:=|means)\s*['\"]?(.+?)['\"]?\.?$",
    re.IGNORECASE,
)
_POSITIVE_CUES = (
    "awesome", "perfect", "great job", "good job", "nice one", "semma", "super da",
    "mass", "brilliant", "spot on", "nailed it", "love it",
)


class LearningEngine:
    """Persistent slang lexicon, task macros, and contextual Q-value RL engine for VISION."""

    def __init__(self, memory: MemoryStore, learning_rate: float = 0.35) -> None:
        self.memory = memory
        self.lr = learning_rate
        self._init_schema()

    def _init_schema(self) -> None:
        with self.memory._lock:
            cur = self.memory._conn.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS slang_lexicon (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    phrase TEXT NOT NULL UNIQUE,
                    meaning TEXT NOT NULL,
                    context TEXT NOT NULL DEFAULT 'general',
                    uses INTEGER NOT NULL DEFAULT 1,
                    updated_at REAL NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS rl_policies (
                    dimension TEXT NOT NULL,
                    option TEXT NOT NULL,
                    q_value REAL NOT NULL DEFAULT 0.0,
                    visits INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY(dimension, option)
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS rl_feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_msg TEXT NOT NULL,
                    assistant_reply TEXT NOT NULL,
                    reward REAL NOT NULL,
                    correction TEXT NOT NULL DEFAULT '',
                    policy_json TEXT NOT NULL DEFAULT '{}',
                    timestamp REAL NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS task_macros (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trigger_phrase TEXT NOT NULL UNIQUE,
                    steps_json TEXT NOT NULL,
                    success_count INTEGER NOT NULL DEFAULT 0,
                    fail_count INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL
                )
                """
            )

            now = time.time()
            for dim, opts in _DEFAULT_ARMS.items():
                for idx, opt in enumerate(opts):
                    init_q = 0.1 if idx == 0 else 0.0
                    cur.execute(
                        """
                        INSERT OR IGNORE INTO rl_policies (dimension, option, q_value, visits, updated_at)
                        VALUES (?, ?, ?, 0, ?)
                        """,
                        (dim, opt, init_q, now),
                    )
            self.memory._conn.commit()

    # ---- Slang & Nicknames ----
    def learn_slang(self, phrase: str, meaning: str, context: str = "general") -> Dict[str, Any]:
        p = phrase.strip().lower()
        m = meaning.strip()
        if not p or not m:
            return {"ok": False, "message": "Phrase and meaning are required."}
        now = time.time()
        with self.memory._lock:
            self.memory._conn.execute(
                """
                INSERT INTO slang_lexicon (phrase, meaning, context, uses, updated_at)
                VALUES (?, ?, ?, 1, ?)
                ON CONFLICT(phrase) DO UPDATE SET
                    meaning = excluded.meaning,
                    context = excluded.context,
                    uses = slang_lexicon.uses + 1,
                    updated_at = excluded.updated_at
                """,
                (p, m, context.strip().lower() or "general", now),
            )
            self.memory._conn.commit()
        return {"ok": True, "phrase": p, "meaning": m, "context": context}

    def list_slang(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self.memory._lock:
            rows = self.memory._conn.execute(
                "SELECT phrase, meaning, context, uses, updated_at FROM slang_lexicon ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    # ---- Contextual Q-Value RL Policy ----
    def get_active_policy(self) -> Dict[str, str]:
        policy: Dict[str, str] = {}
        with self.memory._lock:
            for dim in _DEFAULT_ARMS:
                row = self.memory._conn.execute(
                    """
                    SELECT option FROM rl_policies
                    WHERE dimension = ?
                    ORDER BY q_value DESC, visits DESC
                    LIMIT 1
                    """,
                    (dim,),
                ).fetchone()
                policy[dim] = str(row["option"]) if row else _DEFAULT_ARMS[dim][0]
        return policy

    def _update_arm(self, dimension: str, option: str, reward: float) -> None:
        now = time.time()
        with self.memory._lock:
            row = self.memory._conn.execute(
                "SELECT q_value, visits FROM rl_policies WHERE dimension = ? AND option = ?",
                (dimension, option),
            ).fetchone()
            if not row:
                return
            old_q = float(row["q_value"])
            new_q = round(old_q + self.lr * (reward - old_q), 4)
            new_visits = int(row["visits"]) + 1
            self.memory._conn.execute(
                """
                UPDATE rl_policies
                SET q_value = ?, visits = ?, updated_at = ?
                WHERE dimension = ? AND option = ?
                """,
                (new_q, new_visits, now, dimension, option),
            )
            self.memory._conn.commit()

    def record_feedback(
        self,
        user_msg: str,
        assistant_reply: str,
        reward: float,
        correction: str = "",
        target_dimension: Optional[str] = None,
        preferred_option: Optional[str] = None,
    ) -> Dict[str, Any]:
        clamped = max(-1.0, min(1.0, float(reward)))
        active = self.get_active_policy()

        if target_dimension and preferred_option:
            cur_opt = active.get(target_dimension)
            if cur_opt and cur_opt != preferred_option:
                self._update_arm(target_dimension, cur_opt, -0.6)
            self._update_arm(target_dimension, preferred_option, 1.0)
        else:
            for dim, opt in active.items():
                self._update_arm(dim, opt, clamped)

        with self.memory._lock:
            self.memory._conn.execute(
                """
                INSERT INTO rl_feedback (user_msg, assistant_reply, reward, correction, policy_json, timestamp)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    user_msg[:400],
                    assistant_reply[:600],
                    clamped,
                    correction.strip()[:400],
                    json.dumps(active),
                    time.time(),
                ),
            )
            self.memory._conn.commit()

        return {
            "ok": True,
            "reward": clamped,
            "policy": self.get_active_policy(),
            "correction_saved": bool(correction.strip()),
        }

    def observe_user_message(self, user_msg: str, prev_reply: str = "") -> List[Dict[str, Any]]:
        """Extract implicit slang teaching, praise, and RL style signals from natural chat."""
        events: List[Dict[str, Any]] = []
        clean = user_msg.strip()
        lower = clean.lower()

        # 1. Explicit slang teaching
        for pat in (_SLANG_TEACH_RE, _SHORT_SLANG_RE):
            m = pat.match(clean)
            if m:
                res = self.learn_slang(m.group(1), m.group(2), context="user_taught")
                events.append({"event": "slang_learned", "detail": res})
                return events

        # 2. Style preference RL shifts
        if any(k in lower for k in ("too long", "be shorter", "keep it short", "briefly", "cut it short")):
            res = self.record_feedback(clean, prev_reply, -0.6, "User prefers shorter answers", "length", "ultra_brief")
            events.append({"event": "rl_style_update", "detail": res})
        elif any(k in lower for k in ("more detail", "explain fully", "deep dive", "in detail")):
            res = self.record_feedback(clean, prev_reply, 0.4, "User prefers detailed explanations", "length", "detailed")
            events.append({"event": "rl_style_update", "detail": res})

        if any(k in lower for k in ("use slang", "talk casual", "like a friend", "bro style", "tanglish")):
            res = self.record_feedback(clean, prev_reply, 0.8, "User prefers casual slang tone", "tone", "casual_slang")
            events.append({"event": "rl_style_update", "detail": res})
        elif any(k in lower for k in ("be formal", "professional tone", "jarvis tone")):
            res = self.record_feedback(clean, prev_reply, 0.8, "User prefers formal JARVIS tone", "tone", "formal_jarvis")
            events.append({"event": "rl_style_update", "detail": res})

        # 3. Implicit correction cue
        if lower.startswith(("no i meant", "not that,", "i meant ", "wrong, ")):
            res = self.record_feedback(clean, prev_reply, -0.6, correction=clean)
            events.append({"event": "rl_correction", "detail": res})
        # 4. Implicit praise cue
        elif any(k in lower for k in _POSITIVE_CUES) and len(lower.split()) <= 8:
            res = self.record_feedback(clean, prev_reply, 0.5)
            events.append({"event": "rl_positive", "detail": res})

        return events

    # ---- Learned Task Macros ----
    def save_macro(self, trigger_phrase: str, steps: List[str]) -> Dict[str, Any]:
        trig = trigger_phrase.strip().lower()
        clean_steps = [s.strip() for s in steps if s.strip()]
        if not trig or not clean_steps:
            return {"ok": False, "message": "Trigger phrase and at least one step required."}
        with self.memory._lock:
            self.memory._conn.execute(
                """
                INSERT INTO task_macros (trigger_phrase, steps_json, success_count, fail_count, updated_at)
                VALUES (?, ?, 1, 0, ?)
                ON CONFLICT(trigger_phrase) DO UPDATE SET
                    steps_json = excluded.steps_json,
                    updated_at = excluded.updated_at
                """,
                (trig, json.dumps(clean_steps), time.time()),
            )
            self.memory._conn.commit()
        return {"ok": True, "trigger_phrase": trig, "steps": clean_steps}

    def record_macro_outcome(self, trigger_phrase: str, success: bool) -> bool:
        col = "success_count" if success else "fail_count"
        with self.memory._lock:
            cur = self.memory._conn.execute(
                f"UPDATE task_macros SET {col} = {col} + 1, updated_at = ? WHERE trigger_phrase = ?",
                (time.time(), trigger_phrase.strip().lower()),
            )
            self.memory._conn.commit()
            return cur.rowcount > 0

    def list_macros(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self.memory._lock:
            rows = self.memory._conn.execute(
                "SELECT trigger_phrase, steps_json, success_count, fail_count FROM task_macros ORDER BY success_count DESC, updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            out.append({
                "trigger_phrase": r["trigger_phrase"],
                "steps": json.loads(r["steps_json"]),
                "success_count": int(r["success_count"]),
                "fail_count": int(r["fail_count"]),
            })
        return out

    # ---- Prompt Injection & UI Summary ----
    def build_prompt_context(self, user_msg: str) -> str:
        policy = self.get_active_policy()
        slang = self.list_slang(limit=25)
        macros = self.list_macros(limit=8)

        with self.memory._lock:
            corr_rows = self.memory._conn.execute(
                "SELECT correction FROM rl_feedback WHERE correction != '' ORDER BY id DESC LIMIT 5"
            ).fetchall()
        corrections = [str(r["correction"]) for r in corr_rows]

        tone_desc = {
            "balanced_stark": "calm, witty Tony Stark AI",
            "casual_slang": "relaxed, friendly, naturally mirroring the user's casual slang/Tanglish",
            "formal_jarvis": "polished, formal British butler JARVIS",
        }.get(policy["tone"], policy["tone"])

        length_desc = {
            "ultra_brief": "1 crisp sentence max unless asked for more",
            "concise": "1 to 3 concise sentences",
            "detailed": "thorough, well-structured explanation",
        }.get(policy["length"], policy["length"])

        lines = [
            "\n[Active RL Style Policy]",
            f"- Tone: {policy['tone']} ({tone_desc})",
            f"- Response length: {policy['length']} ({length_desc})",
            f"- Proactiveness: {policy['proactiveness']}",
        ]
        if slang:
            lines.append("\n[Learned Slang, Abbreviations & Nicknames]")
            for s in slang:
                lines.append(f"- '{s['phrase']}' => {s['meaning']} ({s['context']})")
        if corrections:
            lines.append("\n[Recent User Feedback / Corrections (RLHF)]")
            for c in corrections:
                lines.append(f"- {c}")
        if macros:
            lines.append("\n[Learned Task Macros]")
            for m in macros:
                lines.append(f"- '{m['trigger_phrase']}' (ok:{m['success_count']}): {' -> '.join(m['steps'])}")

        return "\n".join(lines)

    def get_summary(self) -> Dict[str, Any]:
        with self.memory._lock:
            arms = self.memory._conn.execute(
                "SELECT dimension, option, q_value, visits FROM rl_policies ORDER BY dimension, q_value DESC"
            ).fetchall()
            fb_count = self.memory._conn.execute("SELECT COUNT(*) FROM rl_feedback").fetchone()[0]
            avg_reward = self.memory._conn.execute("SELECT AVG(reward) FROM rl_feedback").fetchone()[0]
        return {
            "active_policy": self.get_active_policy(),
            "arms": [dict(a) for a in arms],
            "feedback_count": int(fb_count),
            "avg_reward": round(float(avg_reward), 3) if avg_reward is not None else 0.0,
            "slang": self.list_slang(limit=30),
            "macros": self.list_macros(limit=15),
        }
