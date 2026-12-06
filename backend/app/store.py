import json
import os
import re
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .models import SettingsInput


class ScoreLockedError(ValueError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def identifier() -> str:
    return uuid4().hex


def safe_name(value: str) -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")[:32]
    reserved = {"CON", "PRN", "AUX", "NUL", *[f"COM{number}" for number in range(1, 10)], *[f"LPT{number}" for number in range(1, 10)]}
    if not value or value.upper().split(".")[0] in reserved:
        return "未命名"
    return value


def atomic_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def atomic_json(path: Path, content: dict | list) -> None:
    atomic_text(path, json.dumps(content, ensure_ascii=False, indent=2))


class Store:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "app.sqlite3"
        with self.connect() as connection:
            connection.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS exams (id TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS students (
                    id TEXT PRIMARY KEY, exam_id TEXT NOT NULL REFERENCES exams(id),
                    student_no TEXT NOT NULL, body TEXT NOT NULL, UNIQUE(exam_id, student_no)
                );
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, exam_id TEXT NOT NULL REFERENCES exams(id),
                    student_id TEXT NOT NULL REFERENCES students(id), body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_students_exam ON students(exam_id);
                CREATE INDEX IF NOT EXISTS idx_jobs_exam ON jobs(exam_id);
                CREATE TABLE IF NOT EXISTS config (id INTEGER PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS final_scores (
                    student_id TEXT PRIMARY KEY REFERENCES students(id), body TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS final_scores_no_update
                BEFORE UPDATE ON final_scores BEGIN
                    SELECT RAISE(ABORT, 'Final scores are immutable');
                END;
                CREATE TABLE IF NOT EXISTS score_reviews (
                    id TEXT PRIMARY KEY, student_id TEXT NOT NULL REFERENCES students(id),
                    version INTEGER NOT NULL, body TEXT NOT NULL, UNIQUE(student_id, version)
                );
                CREATE TRIGGER IF NOT EXISTS score_reviews_no_update
                BEFORE UPDATE ON score_reviews BEGIN
                    SELECT RAISE(ABORT, 'Score reviews are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS score_reviews_no_delete
                BEFORE DELETE ON score_reviews BEGIN
                    SELECT RAISE(ABORT, 'Score reviews are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS final_scores_no_delete
                BEFORE DELETE ON final_scores BEGIN
                    SELECT RAISE(ABORT, 'Final scores are immutable');
                END;
            """)
        self.migrate_scores()

    def final_score(self, student_id: str, connection=None) -> dict | None:
        if connection is None:
            with self.connect() as reader:
                return self.final_score(student_id, reader)
        row = connection.execute("SELECT body FROM final_scores WHERE student_id=?", (student_id,)).fetchone()
        return json.loads(row["body"]) if row else None

    def migrate_scores(self) -> None:
        with self.connect() as connection:
            for row in connection.execute("SELECT body FROM exams").fetchall():
                exam = json.loads(row["body"])
                exam["require_review"] = False
                self.write(connection, "exams", exam)
            for row in connection.execute("SELECT body FROM students").fetchall():
                student = json.loads(row["body"])
                student.setdefault("ocr_illegible", False)
                student.setdefault("remark", None)
                result = self.final_score(student["id"], connection)
                if result is None and student.get("score") is None:
                    histories = connection.execute("SELECT body FROM jobs WHERE student_id=? ORDER BY rowid DESC", (student["id"],)).fetchall()
                    previous = next((json.loads(history["body"]) for history in histories if json.loads(history["body"]).get("score") is not None), None)
                    if previous:
                        for key in ("score", "max_score", "model", "mode", "exam_revision"):
                            if key in previous:
                                student[key] = previous[key]
                        student["scored_at"] = previous.get("finished_at")
                if result is None and student.get("score") is not None:
                    student.update(status="scored", remark=student.get("remark") or "-", score_locked=True)
                    result = student.copy()
                    connection.execute("INSERT INTO final_scores VALUES (?, ?)", (student["id"], json.dumps(result, ensure_ascii=False)))
                if result:
                    student.update(result)
                    student["status"] = "scored"
                    student["score_locked"] = True
                else:
                    student["score_locked"] = False
                self.write(connection, "students", student)

    def commit_score(self, student: dict, job: dict) -> None:
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if self.final_score(student["id"], connection):
                raise ScoreLockedError("该作文已经生成分数，不可再次评阅")
            student.update(score_locked=True, status="scored", error="")
            job.update(status="scored", error="", finished_at=now())
            connection.execute("INSERT INTO final_scores VALUES (?, ?)", (student["id"], json.dumps(student, ensure_ascii=False)))
            self.write(connection, "students", student)
            self.write(connection, "jobs", job)

    def reviews(self, student_id: str, connection=None) -> list[dict]:
        if connection is None:
            with self.connect() as reader:
                return self.reviews(student_id, reader)
        return [json.loads(row["body"]) for row in connection.execute("SELECT body FROM score_reviews WHERE student_id=? ORDER BY version", (student_id,))]

    def score_view(self, student: dict) -> dict:
        reviews = self.reviews(student["id"])
        return {**student, "original_score": student["score"], "score": reviews[-1]["score"] if reviews else student["score"], "score_version": len(reviews), "score_reviews": reviews}

    def review_score(self, student: dict, payload) -> dict:
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            final = self.final_score(student["id"], connection)
            if not final:
                raise ScoreLockedError("尚无原始成绩，不能复核改分")
            if final["max_score"] != 60 or final.get("mode") == "demo":
                raise ScoreLockedError("旧版非60分成绩或演示成绩仅供查阅，请新建记录")
            reviews = self.reviews(student["id"], connection)
            if payload.expected_version != len(reviews):
                raise ScoreLockedError("成绩版本已变化，请关闭详情后重新打开再复核")
            record = {**payload.model_dump(exclude={"expected_version"}), "id": identifier(), "student_id": student["id"], "version": len(reviews) + 1, "old_score": reviews[-1]["score"] if reviews else final["score"], "original_score": final["score"], "exam_revision": final["exam_revision"], "effective_at": now(), "source": "teacher_review"}
            connection.execute("INSERT INTO score_reviews VALUES (?, ?, ?, ?)", (record["id"], student["id"], record["version"], json.dumps(record, ensure_ascii=False)))
        return record

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def get(self, table: str, record_id: str) -> dict | None:
        if table not in {"exams", "students", "jobs"}:
            raise ValueError("Invalid table")
        with self.connect() as connection:
            row = connection.execute(f"SELECT body FROM {table} WHERE id=?", (record_id,)).fetchone()
        return json.loads(row["body"]) if row else None

    def list(self, table: str, exam_id: str | None = None) -> list[dict]:
        if table not in {"exams", "students", "jobs"}:
            raise ValueError("Invalid table")
        query = f"SELECT body FROM {table}"
        arguments = ()
        if exam_id is not None and table != "exams":
            query += " WHERE exam_id=?"
            arguments = (exam_id,)
        query += " ORDER BY rowid DESC"
        with self.connect() as connection:
            return [json.loads(row["body"]) for row in connection.execute(query, arguments)]

    def save(self, table: str, record: dict) -> dict:
        with self.connect() as connection:
            self.write(connection, table, record)
        return record

    def write(self, connection: sqlite3.Connection, table: str, record: dict) -> None:
        if table == "students":
            result = self.final_score(record["id"], connection)
            if result and any(record.get(key) != result.get(key) for key in ("score", "remark", "text", "images", "max_score", "model", "mode", "exam_revision", "student_no", "name", "exam_id", "scored_at", "score_locked", "status")):
                raise ScoreLockedError("已生成的分数和对应作文已锁定，不能修改或重新评分")
        columns = {"exams": ["id"], "students": ["id", "exam_id", "student_no"], "jobs": ["id", "exam_id", "student_id"]}[table]
        values = [record[column] for column in columns] + [json.dumps(record, ensure_ascii=False)]
        columns = columns + ["body"]
        assignments = ",".join(f"{column}=excluded.{column}" for column in columns[1:])
        connection.execute(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)}) ON CONFLICT(id) DO UPDATE SET {assignments}", values)

    def settings(self, secrets: bool = False) -> dict:
        with self.connect() as connection:
            row = connection.execute("SELECT body FROM config WHERE id=1").fetchone()
        config = json.loads(row["body"]) if row else SettingsInput().model_dump(exclude={"grading": {"api_key", "clear_key"}, "ocr": {"api_key", "clear_key"}})
        config["mode"] = "live"
        secret_path = self.root / "secrets.json"
        keys = json.loads(secret_path.read_text("utf-8")) if secret_path.exists() else {}
        for kind in ("grading", "ocr"):
            key = keys.get(kind) or os.getenv(f"{kind.upper()}_API_KEY", "")
            config[kind]["has_key"] = bool(key)
            if secrets:
                config[kind]["api_key"] = key
        return config

    def save_settings(self, settings: SettingsInput) -> dict:
        config = settings.model_dump()
        secret_path = self.root / "secrets.json"
        keys = json.loads(secret_path.read_text("utf-8")) if secret_path.exists() else {}
        for kind in ("grading", "ocr"):
            provider = config[kind]
            key = provider.pop("api_key")
            clear_key = provider.pop("clear_key")
            if clear_key:
                keys.pop(kind, None)
            elif key:
                keys[kind] = key
        atomic_json(secret_path, keys)
        if os.name != "nt":
            secret_path.chmod(0o600)
        with self.connect() as connection:
            connection.execute("INSERT INTO config VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET body=excluded.body", (json.dumps(config),))
        return self.settings()

    def resolve(self, relative: str) -> Path:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root / "records"):
            raise ValueError("Invalid archive path")
        return path

    def archive_exam(self, exam: dict) -> None:
        atomic_json(self.resolve(exam["folder"]) / "exam.json", exam)

    def archive_student(self, student: dict) -> None:
        folder = self.resolve(student["folder"])
        atomic_json(folder / "student.json", student)
        atomic_text(folder / "essay.txt", student.get("text", ""))
        atomic_json(folder / "score.json", {key: student.get(key) for key in ("id", "student_no", "name", "score", "remark", "score_locked", "max_score", "status", "scored_at", "model", "mode", "exam_revision")})
        atomic_json(folder / "effective_score.json", self.score_view(student))
