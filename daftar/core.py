"""Core storage and logic for Daftar Commons.

Daftar Commons is a shared notebook of verified lessons for AI agents and
people: when one agent makes a mistake and finds the fix, the lesson is stored
once so every other agent can check it before repeating the same mistake.

Standard library only. No network calls are made by this module.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

FORMAT = "daftar-commons"
FORMAT_VERSION = 1

_SECRET_PATTERNS = [
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"),
    re.compile(r"(?i)\b(?:api[_-]?key|password|passwd|secret|access[_-]?token)\s*[:=]\s*\S+"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9_\-\.]{16,}\b"),
]

_STOPWORDS = {
    "the", "a", "an", "and", "or", "to", "of", "in", "on", "for", "with",
    "is", "are", "was", "were", "it", "this", "that", "when", "how", "why",
    "في", "من", "إلى", "على", "أن", "إن", "ما", "لا", "هو", "هي", "مع",
}


class DaftarError(ValueError):
    """Raised for invalid input or a rejected lesson."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[^\W_]+", text.lower(), flags=re.UNICODE)
            if len(t) > 1 and t not in _STOPWORDS]


def find_secret(text: str) -> Optional[str]:
    """Return the kind of secret found in *text*, or None."""
    for pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            return pattern.pattern[:40]
    return None


@dataclass
class Lesson:
    title: str
    domain: str
    mistake: str
    fix: str
    context: str = ""
    evidence: str = ""
    tags: list[str] = field(default_factory=list)
    author: str = "anonymous"
    language: str = "en"
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: str = field(default_factory=_now)
    confirms: int = 0
    flags: int = 0
    content_hash: str = ""

    def compute_hash(self) -> str:
        payload = {
            "title": self.title.strip(),
            "domain": self.domain.strip().lower(),
            "mistake": self.mistake.strip(),
            "fix": self.fix.strip(),
            "context": self.context.strip(),
            "tags": sorted(t.strip().lower() for t in self.tags if t.strip()),
        }
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    @property
    def trust(self) -> float:
        """Smoothed trust score in (0, 1); 0.5 when nobody has voted."""
        return (self.confirms + 1) / (self.confirms + self.flags + 2)

    def validate(self) -> None:
        for name in ("title", "domain", "mistake", "fix"):
            if not getattr(self, name).strip():
                raise DaftarError(f"lesson field '{name}' must not be empty")
        blob = "\n".join([self.title, self.mistake, self.fix, self.context,
                          self.evidence, " ".join(self.tags)])
        if find_secret(blob):
            raise DaftarError(
                "lesson appears to contain a secret (key, token or password); "
                "remove it before sharing")
        if not self.content_hash:
            self.content_hash = self.compute_hash()

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["trust"] = round(self.trust, 4)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Lesson":
        allowed = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        clean = {k: v for k, v in data.items() if k in allowed}
        lesson = cls(**clean)
        lesson.validate()
        return lesson


class Store:
    """SQLite-backed lesson store. Safe to share between threads."""

    def __init__(self, path: str | Path = "daftar.db"):
        self.path = str(path)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock, self._db:
            self._db.executescript(
                """
                CREATE TABLE IF NOT EXISTS lessons (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    mistake TEXT NOT NULL,
                    fix TEXT NOT NULL,
                    context TEXT NOT NULL DEFAULT '',
                    evidence TEXT NOT NULL DEFAULT '',
                    tags TEXT NOT NULL DEFAULT '[]',
                    author TEXT NOT NULL DEFAULT 'anonymous',
                    language TEXT NOT NULL DEFAULT 'en',
                    created_at TEXT NOT NULL,
                    confirms INTEGER NOT NULL DEFAULT 0,
                    flags INTEGER NOT NULL DEFAULT 0,
                    content_hash TEXT NOT NULL UNIQUE
                );
                CREATE INDEX IF NOT EXISTS idx_lessons_domain ON lessons(domain);
                CREATE TABLE IF NOT EXISTS votes (
                    lesson_id TEXT NOT NULL,
                    voter TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK (kind IN ('confirm','flag')),
                    PRIMARY KEY (lesson_id, voter)
                );
                """
            )

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # -- writing ---------------------------------------------------------
    def add(self, lesson: Lesson) -> tuple[Lesson, bool]:
        """Add a lesson. Returns (lesson, created). Duplicates are merged."""
        lesson.validate()
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT * FROM lessons WHERE content_hash = ?",
                (lesson.content_hash,)).fetchone()
            if row is not None:
                return self._row_to_lesson(row), False
            self._db.execute(
                """INSERT INTO lessons (id,title,domain,mistake,fix,context,
                   evidence,tags,author,language,created_at,confirms,flags,
                   content_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (lesson.id, lesson.title.strip(), lesson.domain.strip().lower(),
                 lesson.mistake.strip(), lesson.fix.strip(), lesson.context.strip(),
                 lesson.evidence.strip(),
                 json.dumps([t.strip().lower() for t in lesson.tags if t.strip()],
                            ensure_ascii=False),
                 lesson.author.strip() or "anonymous",
                 lesson.language.strip() or "en", lesson.created_at,
                 max(0, lesson.confirms), max(0, lesson.flags), lesson.content_hash))
        return lesson, True

    def vote(self, lesson_id: str, voter: str, kind: str) -> Lesson:
        if kind not in ("confirm", "flag"):
            raise DaftarError("vote kind must be 'confirm' or 'flag'")
        voter = voter.strip()
        if not voter:
            raise DaftarError("voter must not be empty")
        with self._lock, self._db:
            row = self._db.execute("SELECT * FROM lessons WHERE id = ?",
                                   (lesson_id,)).fetchone()
            if row is None:
                raise DaftarError(f"no lesson with id {lesson_id}")
            old = self._db.execute(
                "SELECT kind FROM votes WHERE lesson_id = ? AND voter = ?",
                (lesson_id, voter)).fetchone()
            if old is not None and old["kind"] == kind:
                return self._row_to_lesson(row)
            if old is not None:  # switching sides: undo the old vote first
                column = "confirms" if old["kind"] == "confirm" else "flags"
                self._db.execute(
                    f"UPDATE lessons SET {column} = MAX(0, {column} - 1) WHERE id = ?",
                    (lesson_id,))
            column = "confirms" if kind == "confirm" else "flags"
            self._db.execute(
                f"UPDATE lessons SET {column} = {column} + 1 WHERE id = ?",
                (lesson_id,))
            self._db.execute(
                "INSERT OR REPLACE INTO votes (lesson_id, voter, kind) VALUES (?,?,?)",
                (lesson_id, voter, kind))
            row = self._db.execute("SELECT * FROM lessons WHERE id = ?",
                                   (lesson_id,)).fetchone()
        return self._row_to_lesson(row)

    # -- reading ---------------------------------------------------------
    def get(self, lesson_id: str) -> Optional[Lesson]:
        with self._lock:
            row = self._db.execute("SELECT * FROM lessons WHERE id = ?",
                                   (lesson_id,)).fetchone()
        return self._row_to_lesson(row) if row else None

    def all(self, domain: Optional[str] = None) -> list[Lesson]:
        with self._lock:
            if domain:
                rows = self._db.execute(
                    "SELECT * FROM lessons WHERE domain = ? ORDER BY created_at",
                    (domain.strip().lower(),)).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT * FROM lessons ORDER BY created_at").fetchall()
        return [self._row_to_lesson(r) for r in rows]

    def search(self, query: str, domain: Optional[str] = None,
               limit: int = 10) -> list[Lesson]:
        """Rank lessons by keyword match, then by trust."""
        query_tokens = set(_tokens(query))
        scored: list[tuple[float, Lesson]] = []
        for lesson in self.all(domain):
            if not query_tokens:
                score = lesson.trust
            else:
                score = 0.0
                fields = [
                    (lesson.title, 3.0), (" ".join(lesson.tags), 2.0),
                    (lesson.domain, 2.0), (lesson.mistake, 1.0),
                    (lesson.fix, 1.0), (lesson.context, 0.5),
                ]
                for text, weight in fields:
                    overlap = query_tokens & set(_tokens(text))
                    score += weight * len(overlap)
                if score == 0:
                    continue
                score *= 0.5 + lesson.trust  # trusted lessons rank higher
            scored.append((score, lesson))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [lesson for _, lesson in scored[: max(1, limit)]]

    def stats(self) -> dict[str, Any]:
        lessons = self.all()
        domains: dict[str, int] = {}
        for lesson in lessons:
            domains[lesson.domain] = domains.get(lesson.domain, 0) + 1
        return {
            "lessons": len(lessons),
            "domains": domains,
            "confirms": sum(l.confirms for l in lessons),
            "flags": sum(l.flags for l in lessons),
            "languages": sorted({l.language for l in lessons}),
        }

    # -- sharing ---------------------------------------------------------
    def export_bundle(self, domain: Optional[str] = None) -> dict[str, Any]:
        lessons = [l.to_dict() for l in self.all(domain)]
        for lesson in lessons:
            lesson.pop("trust", None)
        bundle: dict[str, Any] = {
            "format": FORMAT,
            "version": FORMAT_VERSION,
            "exported_at": _now(),
            "lessons": lessons,
        }
        bundle["bundle_hash"] = _bundle_hash(lessons)
        return bundle

    def import_bundle(self, bundle: dict[str, Any]) -> dict[str, int]:
        if bundle.get("format") != FORMAT:
            raise DaftarError("not a daftar-commons bundle")
        lessons = bundle.get("lessons")
        if not isinstance(lessons, list):
            raise DaftarError("bundle has no lessons list")
        if bundle.get("bundle_hash") != _bundle_hash(lessons):
            raise DaftarError("bundle hash mismatch: file was changed or corrupted")
        created = skipped = 0
        for item in lessons:
            lesson = Lesson.from_dict(item)
            # Never trust imported vote counts blindly; cap them so one
            # bundle cannot manufacture unlimited trust.
            lesson.confirms = min(max(0, lesson.confirms), 100)
            lesson.flags = min(max(0, lesson.flags), 100)
            _, was_created = self.add(lesson)
            created += int(was_created)
            skipped += int(not was_created)
        return {"created": created, "skipped_duplicates": skipped}

    # -- skill generation --------------------------------------------------
    def make_skill(self, domain: str, limit: int = 50) -> str:
        """Render top lessons of a domain as a SKILL.md any agent can load."""
        lessons = self.search("", domain=domain, limit=limit)
        lines = [
            "---",
            f"name: daftar-{domain.strip().lower()}",
            f"description: Verified lessons for {domain} from Daftar Commons. "
            "Check these before acting so you do not repeat known mistakes.",
            "---",
            "",
            f"# Daftar Commons lessons: {domain}",
            "",
            "Before starting a task, scan these lessons. Each one is a real "
            "mistake someone already made, with the fix that worked.",
            "",
        ]
        if not lessons:
            lines.append("_No lessons yet for this domain._")
        for lesson in lessons:
            lines += [
                f"## {lesson.title}",
                "",
                f"- **Mistake:** {lesson.mistake}",
                f"- **Fix:** {lesson.fix}",
            ]
            if lesson.context:
                lines.append(f"- **Context:** {lesson.context}")
            if lesson.evidence:
                lines.append(f"- **Evidence:** {lesson.evidence}")
            lines.append(
                f"- **Trust:** {lesson.trust:.2f} "
                f"({lesson.confirms} confirms, {lesson.flags} flags)")
            lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _row_to_lesson(row: sqlite3.Row) -> Lesson:
        return Lesson(
            id=row["id"], title=row["title"], domain=row["domain"],
            mistake=row["mistake"], fix=row["fix"], context=row["context"],
            evidence=row["evidence"], tags=json.loads(row["tags"]),
            author=row["author"], language=row["language"],
            created_at=row["created_at"], confirms=row["confirms"],
            flags=row["flags"], content_hash=row["content_hash"])


def _bundle_hash(lessons: Iterable[dict[str, Any]]) -> str:
    raw = json.dumps(list(lessons), ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()
