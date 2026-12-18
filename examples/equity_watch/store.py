"""SQLite persistence for source snapshots, event revisions and run evidence."""

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from uuid import uuid4


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY, company TEXT NOT NULL, mode TEXT NOT NULL,
                    url TEXT NOT NULL, title TEXT NOT NULL, published TEXT,
                    discovered TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
                    origin_hint TEXT NOT NULL, error TEXT, processed INTEGER DEFAULT 0,
                    UNIQUE(company, mode, url));
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY, company TEXT NOT NULL, mode TEXT NOT NULL,
                    payload TEXT NOT NULL, updated TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS revisions (
                    id INTEGER PRIMARY KEY, event_id TEXT NOT NULL, run_id TEXT NOT NULL,
                    payload TEXT NOT NULL, created TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, company TEXT NOT NULL, mode TEXT NOT NULL,
                    state TEXT NOT NULL, started TEXT NOT NULL, finished TEXT,
                    payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS daily_briefs (
                    company TEXT NOT NULL, mode TEXT NOT NULL, day TEXT NOT NULL,
                    payload TEXT NOT NULL, run_id TEXT NOT NULL, updated TEXT NOT NULL,
                    PRIMARY KEY(company, mode, day));
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def add_document(
        self,
        *,
        company,
        mode,
        url,
        title,
        published="",
        kind="news",
        text="",
        origin_hint="unknown",
        error=None,
    ):
        document_id = hashlib.sha256(f"{company}|{mode}|{url}".encode()).hexdigest()[
            :16
        ]
        with self.connect() as db:
            db.execute(
                """INSERT INTO documents
                (id,company,mode,url,title,published,discovered,kind,text,origin_hint,error)
                VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING""",
                (
                    document_id,
                    company,
                    mode,
                    url,
                    title,
                    published,
                    now(),
                    kind,
                    text,
                    origin_hint,
                    error,
                ),
            )
        return document_id

    def documents(self, company, mode):
        with self.connect() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM documents WHERE company=? AND mode=? ORDER BY published DESC, discovered DESC",
                    (company, mode),
                )
            ]

    def document(self, document_id):
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM documents WHERE id=?", (document_id,)
            ).fetchone()
            if row is None:
                raise ValueError("Unknown document")
            return dict(row)

    def update_document(self, document_id, text, error=None):
        with self.connect() as db:
            db.execute(
                "UPDATE documents SET text=?, error=? WHERE id=?",
                (text, error, document_id),
            )

    def events(self, company, mode):
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM events WHERE company=? AND mode=? ORDER BY updated DESC",
                (company, mode),
            ).fetchall()
            return [
                {
                    "id": row["id"],
                    "updated": row["updated"],
                    **json.loads(row["payload"]),
                }
                for row in rows
            ]

    def start_run(self, company, mode):
        run_id = uuid4().hex
        with self.connect() as db:
            db.execute(
                "INSERT INTO runs VALUES (?,?,?,?,?,?,?)",
                (run_id, company, mode, "running", now(), None, "{}"),
            )
        return run_id

    def finish_run(self, run_id, state, payload):
        with self.connect() as db:
            db.execute(
                "UPDATE runs SET state=?,finished=?,payload=? WHERE id=?",
                (
                    state,
                    now(),
                    json.dumps(payload, ensure_ascii=False, default=str),
                    run_id,
                ),
            )

    def save_analysis(self, run_id, company, mode, analysis, processed_ids):
        created = now()
        with self.connect() as db:
            for event in analysis["events"]:
                event_id = (
                    event.get("updates_event_id")
                    or hashlib.sha256(
                        f"{company}|{mode}|{processed_ids[0]}|{event['event_date']}|{event['topic']}".encode()
                    ).hexdigest()[:16]
                )
                payload = json.dumps(event, ensure_ascii=False)
                db.execute(
                    "INSERT INTO events VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,updated=excluded.updated",
                    (event_id, company, mode, payload, created),
                )
                db.execute(
                    "INSERT INTO revisions(event_id,run_id,payload,created) VALUES (?,?,?,?)",
                    (event_id, run_id, payload, created),
                )
            db.executemany(
                "UPDATE documents SET processed=1 WHERE id=?",
                [(i,) for i in processed_ids],
            )

    def runs(self, company, mode):
        with self.connect() as db:
            return [
                {**dict(row), "payload": json.loads(row["payload"])}
                for row in db.execute(
                    "SELECT * FROM runs WHERE company=? AND mode=? ORDER BY started DESC LIMIT 20",
                    (company, mode),
                )
            ]

    def recover_runs(self):
        with self.connect() as db:
            db.execute(
                "UPDATE runs SET state='interrupted',finished=? WHERE state='running'",
                (now(),),
            )

    def save_daily_brief(self, run_id, company, mode, brief):
        with self.connect() as db:
            db.execute(
                """INSERT INTO daily_briefs VALUES (?,?,?,?,?,?)
                ON CONFLICT(company, mode, day) DO UPDATE SET
                payload=excluded.payload,run_id=excluded.run_id,updated=excluded.updated""",
                (
                    company,
                    mode,
                    brief["day"],
                    json.dumps(brief, ensure_ascii=False),
                    run_id,
                    now(),
                ),
            )

    def daily_briefs(self, company, mode):
        with self.connect() as db:
            return [
                {
                    **json.loads(row["payload"]),
                    "run_id": row["run_id"],
                    "updated": row["updated"],
                }
                for row in db.execute(
                    "SELECT * FROM daily_briefs WHERE company=? AND mode=? ORDER BY day DESC LIMIT 90",
                    (company, mode),
                )
            ]
