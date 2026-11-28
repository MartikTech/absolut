import json
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS methods(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    summary TEXT NOT NULL,
    actions TEXT NOT NULL,
    successes INTEGER DEFAULT 0,
    failures INTEGER DEFAULT 0,
    updated REAL,
    UNIQUE(category, summary)
);
CREATE TABLE IF NOT EXISTS episodes(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    objective TEXT,
    outcome TEXT,
    created REAL
);
CREATE TABLE IF NOT EXISTS failures(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT,
    category TEXT,
    step TEXT,
    detail TEXT,
    created REAL
);
"""


def signature(action):
    """A short, comparable name for an action, used as the method summary."""
    kind = action.get("type", "?")
    if kind == "run_command":
        words = str(action.get("command", "")).strip().split() or ["?"]
        return f"run_command({words[0]})"
    if kind == "hotkey":
        return "hotkey(" + "+".join(str(k) for k in action.get("keys", [])) + ")"
    if kind == "press_key":
        return f"press({action.get('key')})"
    return kind


def compact(action):
    """Strip typed text so passwords and private content never reach the database."""
    copy = dict(action)
    if copy.get("type") == "type":
        copy["text"] = f"<{len(str(copy.get('text', '')))} chars>"
    return copy


class Memory:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.executescript(SCHEMA)
        self.db.commit()

    def record_method(self, category, actions, ok):
        summary = " > ".join(signature(a) for a in actions)
        if not summary:
            return
        row = self.db.execute(
            "SELECT id FROM methods WHERE category=? AND summary=?", (category, summary)
        ).fetchone()
        if row:
            column = "successes" if ok else "failures"
            self.db.execute(
                f"UPDATE methods SET {column}={column}+1, updated=? WHERE id=?",
                (time.time(), row[0]),
            )
        elif ok:
            self.db.execute(
                "INSERT INTO methods(category, summary, actions, successes, failures, updated) "
                "VALUES(?,?,?,1,0,?)",
                (category, summary, json.dumps([compact(a) for a in actions]), time.time()),
            )
        self.db.commit()

    def best_methods(self, category, limit=4):
        rows = self.db.execute(
            "SELECT summary, actions, successes, failures FROM methods WHERE category=? "
            "ORDER BY (successes+1.0)/(successes+failures+2.0) DESC, successes DESC LIMIT ?",
            (category, limit),
        ).fetchall()
        return [{"summary": r[0], "actions": json.loads(r[1]),
                 "successes": r[2], "failures": r[3]} for r in rows]

    def top_methods(self, limit=15):
        return self.db.execute(
            "SELECT category, summary, successes, failures FROM methods "
            "ORDER BY successes DESC, failures ASC LIMIT ?", (limit,)
        ).fetchall()

    def log_failure(self, code, category, step, detail):
        self.db.execute(
            "INSERT INTO failures(code, category, step, detail, created) VALUES(?,?,?,?,?)",
            (code, category, step, str(detail)[:500], time.time()),
        )
        self.db.commit()

    def log_episode(self, objective, outcome):
        self.db.execute(
            "INSERT INTO episodes(objective, outcome, created) VALUES(?,?,?)",
            (objective[:500], outcome[:300], time.time()),
        )
        self.db.commit()

    def context_for(self, objective):
        rows = self.db.execute(
            "SELECT objective, outcome FROM episodes ORDER BY id DESC LIMIT 3"
        ).fetchall()
        return "\n".join(f"- {obj[:100]} -> {res}" for obj, res in rows)

    def stats(self):
        def count(table):
            return self.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        return {"methods": count("methods"), "episodes": count("episodes"),
                "failures": count("failures")}

    def forget(self):
        for table in ("methods", "episodes", "failures"):
            self.db.execute(f"DELETE FROM {table}")
        self.db.commit()