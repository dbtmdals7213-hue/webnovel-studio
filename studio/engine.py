"""Durable, bounded AI execution engine. Live transport is intentionally fail-closed.

No authentication, network, workspace writes or model calls occur in this module.
Module 2 must supply an audited transport before real execution can be enabled.
"""
from __future__ import annotations
import hashlib
import json
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

AGENTS = ('codex', 'claude')
KINDS = ('implementation', 'review', 'test')
STATES = ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED', 'CANCELLED')
MAX_PROMPT_BYTES = 32000
MAX_NOVEL_PROMPT_BYTES = 100_000
MAX_NOVEL_DAILY_LIMIT = 1000
MAX_OUTPUT_BYTES = 100000

class EngineError(ValueError):
    pass


def process_identity(pid):
    """Linux boot and process start identity. None means the PID has exited."""
    stat = Path(f'/proc/{pid}/stat')
    if not Path('/proc/sys/kernel/random/boot_id').is_file():
        return 'unknown'
    try:
        fields = stat.read_text().rsplit(')', 1)[1].split()
        if fields[0] == 'Z':
            return None
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        return f'{boot}:{fields[19]}'
    except FileNotFoundError:
        return None
    except (OSError, IndexError):
        return 'unknown'


def record_live_audit(conn, event, job_id):
    conn.execute("""CREATE TABLE IF NOT EXISTS studio_live_audit (
        id INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT NOT NULL,
        job_id TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    conn.execute('INSERT INTO studio_live_audit(event,job_id) VALUES (?,?)', (event, job_id))

class Transport(Protocol):
    def execute(self, agent: str, kind: str, prompt: str, timeout: int) -> str: ...

@dataclass(frozen=True)
class OfflineTransport:
    """Deterministic end-to-end simulator, never connects to a model."""
    def execute(self, agent: str, kind: str, prompt: str, timeout: int) -> str:
        digest = hashlib.sha256(prompt.encode('utf-8')).hexdigest()[:16]
        return f'OFFLINE_SIMULATION agent={agent} kind={kind} prompt_sha256={digest}'

class LockedLiveTransport:
    def execute(self, agent: str, kind: str, prompt: str, timeout: int) -> str:
        raise EngineError('LIVE_EXECUTION_LOCKED_SECURITY_MODULE_REQUIRED')

class Engine:
    def __init__(self, db_path: str | Path, transport: Transport | None = None):
        self.transport = transport if transport is not None else LockedLiveTransport()
        self.db_path = Path(db_path).expanduser()
        if self.db_path.is_symlink():
            raise EngineError('DATABASE_SYMLINK_FORBIDDEN')
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), timeout=10, isolation_level=None)
        self.conn.execute('PRAGMA busy_timeout=10000')
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.execute("""CREATE TABLE IF NOT EXISTS engine_jobs (
            id TEXT PRIMARY KEY, agent TEXT NOT NULL, kind TEXT NOT NULL,
            prompt TEXT NOT NULL, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL, timeout INTEGER NOT NULL,
            result TEXT, error TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL)""")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS engine_events (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL,
            state TEXT NOT NULL, detail TEXT NOT NULL, created_at REAL NOT NULL)""")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS novel_jobs (
            job_id TEXT PRIMARY KEY, episode_id TEXT NOT NULL, task TEXT NOT NULL,
            version INTEGER, attempt_day TEXT, request_id TEXT NOT NULL UNIQUE)""")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS novel_live_settings (
            id INTEGER PRIMARY KEY CHECK (id=1), daily_limit INTEGER NOT NULL)""")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS novel_deleted_usage (
            day TEXT PRIMARY KEY, attempts INTEGER NOT NULL)""")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS novel_job_runs (
            job_id TEXT PRIMARY KEY, runner_pid INTEGER NOT NULL, runner_started_at TEXT NOT NULL,
            server_id TEXT NOT NULL, started_at REAL NOT NULL, dispatched INTEGER NOT NULL DEFAULT 0)""")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS novel_order_jobs (
            job_id TEXT PRIMARY KEY, order_id TEXT NOT NULL, number INTEGER NOT NULL)""")

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _event(self, job_id, state, detail):
        self.conn.execute('INSERT INTO engine_events(job_id,state,detail,created_at) VALUES(?,?,?,?)',
                          (job_id, state, detail, time.time()))

    def submit(self, agent: str, kind: str, prompt: str, *, timeout: int = 120, max_attempts: int = 1, novel_prompt: bool = False) -> str:
        if agent not in AGENTS or kind not in KINDS:
            raise EngineError('INVALID_AGENT_OR_KIND')
        prompt_limit = MAX_NOVEL_PROMPT_BYTES if novel_prompt else MAX_PROMPT_BYTES
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt.encode('utf-8')) > prompt_limit:
            raise EngineError('INVALID_PROMPT')
        if type(timeout) is not int or not 10 <= timeout <= 600:
            raise EngineError('INVALID_TIMEOUT')
        if type(max_attempts) is not int or not 1 <= max_attempts <= 3:
            raise EngineError('INVALID_RETRY_LIMIT')
        job_id = uuid.uuid4().hex
        now = time.time()
        self.conn.execute("""INSERT INTO engine_jobs
            (id,agent,kind,prompt,state,max_attempts,timeout,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?)""",
            (job_id,agent,kind,prompt,'QUEUED',max_attempts,timeout,now,now))
        self._event(job_id, 'QUEUED', 'submitted')
        return job_id

    def status(self, job_id: str) -> dict:
        row = self.conn.execute("""SELECT id,agent,kind,state,attempts,max_attempts,timeout,result,error
            FROM engine_jobs WHERE id=?""", (job_id,)).fetchone()
        if row is None:
            raise EngineError('JOB_NOT_FOUND')
        return dict(zip(('id','agent','kind','state','attempts','max_attempts','timeout','result','error'), row))

    def events(self, job_id: str) -> list[dict]:
        self.status(job_id)
        rows = self.conn.execute('SELECT seq,state,detail FROM engine_events WHERE job_id=? ORDER BY seq', (job_id,)).fetchall()
        return [dict(zip(('seq','state','detail'), r)) for r in rows]

    def cancel(self, job_id: str) -> dict:
        self.status(job_id)
        updated = self.conn.execute("UPDATE engine_jobs SET state='CANCELLED',updated_at=? WHERE id=? AND state='QUEUED'",
                                    (time.time(),job_id)).rowcount
        if not updated:
            raise EngineError('JOB_NOT_CANCELLABLE')
        self._event(job_id,'CANCELLED','user_cancelled')
        return self.status(job_id)

    def run_job(self, job_id: str, *, novel_live=False, order_id=None, server_id='') -> dict:
        """Execute only the specifically approved queued job; never another queued job."""
        self.claim(job_id, novel_live=novel_live, order_id=order_id, server_id=server_id)
        return self.execute_claimed(job_id, novel_live=novel_live)

    def claim(self, job_id, *, novel_live=False, server_id='', order_id=None):
        self.conn.execute('BEGIN IMMEDIATE')
        try:
            self.claim_in(job_id, novel_live=novel_live, server_id=server_id, order_id=order_id)
            self.conn.execute('COMMIT')
        except BaseException:
            self.conn.execute('ROLLBACK')
            raise

    def claim_in(self, job_id, *, novel_live=False, server_id='', order_id=None):
        """The checks and changes of claim() inside the caller's write transaction; never commits.
        Lets a department card be started, its job claimed, the attempt counted and audited together."""
        if not self.conn.in_transaction:
            raise EngineError('TRANSACTION_REQUIRED')
        row = self.conn.execute("SELECT 1 FROM engine_jobs WHERE id=? AND state='QUEUED'", (job_id,)).fetchone()
        if row is None:
            raise EngineError('JOB_NOT_QUEUED')
        novel_job = self.conn.execute('SELECT task FROM novel_jobs WHERE job_id=?', (job_id,)).fetchone()
        if bool(novel_job) != novel_live:
            raise EngineError('JOB_SCOPE_MISMATCH')
        if novel_job and novel_job[0].startswith(('order-', 'dept-')):
            member = self.conn.execute("""SELECT o.id, o.error FROM novel_order_jobs m
                JOIN novel_orders o ON o.id=m.order_id
                WHERE m.job_id=? AND o.state='RUNNING'""", (job_id,)).fetchone()
            if order_id is None or member is None or member[0] != order_id:
                raise EngineError('JOB_SCOPE_MISMATCH')
            if member[1] == 'ORDER_USER_STOP':
                raise EngineError('ORDER_USER_STOP')
            if novel_job[0] in ('order-draft', 'order-polish'):
                latest = self.conn.execute("""SELECT MAX(v.version) FROM novel_versions v JOIN novel_jobs n
                    ON n.episode_id=v.episode_id WHERE n.job_id=?""", (job_id,)).fetchone()[0]
                # A draft needs an empty episode; a polish needs exactly the untouched v1 draft.
                if latest != (None if novel_job[0] == 'order-draft' else 1):
                    raise EngineError('ORDER_MANUSCRIPT_CONFLICT')
        if novel_live:
            if novel_job[0] in ('synopsis', 'thread-review'):
                from . import novel_jobs
                job = novel_jobs.get_job(self, job_id)
                if not novel_jobs.continuity_snapshot_current(self.conn, job):
                    raise EngineError('CONTINUITY_JOB_OUTDATED')
            day = self.novel_day()
            used, limit = self.novel_usage(day)
            if used >= limit:
                raise EngineError('NOVEL_DAILY_LIMIT')
            self.conn.execute('UPDATE novel_jobs SET attempt_day=? WHERE job_id=?', (day, job_id))
            record_live_audit(self.conn, 'NOVEL_JOB_APPROVED', job_id)
            pid = os.getpid()
            self.conn.execute("""INSERT INTO novel_job_runs
                (job_id,runner_pid,runner_started_at,server_id,started_at) VALUES (?,?,?,?,?)""",
                              (job_id, pid, process_identity(pid) or 'unknown', server_id, time.time()))
        self.conn.execute("UPDATE engine_jobs SET state='RUNNING',attempts=attempts+1,updated_at=? WHERE id=?", (time.time(),job_id))
        self._event(job_id,'RUNNING','approved_specific_job')
    def execute_claimed(self, job_id, *, novel_live=False):
        row = self.conn.execute("""SELECT agent,kind,prompt,timeout FROM engine_jobs
            WHERE id=? AND state='RUNNING' AND
            (EXISTS (SELECT 1 FROM novel_jobs WHERE job_id=engine_jobs.id))=?""",
                                (job_id, int(novel_live))).fetchone()
        if row is None:
            raise EngineError('JOB_NOT_RUNNING')
        if novel_live and not self.conn.execute("""UPDATE novel_job_runs SET dispatched=1
            WHERE job_id=? AND dispatched=0 AND runner_pid=?
            AND EXISTS (SELECT 1 FROM engine_jobs WHERE id=? AND state='RUNNING')""",
                                                (job_id, os.getpid(), job_id)).rowcount:
            raise EngineError('JOB_ALREADY_DISPATCHED')
        agent, kind, prompt, timeout = row
        try:
            output = self.transport.execute(agent,kind,prompt,timeout)
            if not isinstance(output,str) or not output.strip() or len(output.encode('utf-8')) > MAX_OUTPUT_BYTES:
                raise EngineError('INVALID_AGENT_OUTPUT')
        except Exception as exc:
            error = 'TRANSPORT_FAILED'
            if novel_live and isinstance(exc, EngineError) and str(exc) in {
                    'MODEL_TIMEOUT', 'CLI_NOT_INSTALLED', 'STDIN_NOT_CONFIRMED'}:
                error = str(exc)
            self.finish_claimed(job_id, error=error)
        else:
            self.finish_claimed(job_id, output=output)
        return self.status(job_id)

    def finish_claimed(self, job_id, *, error=None, output=None):
        state = 'FAILED' if error else 'SUCCEEDED'
        self.conn.execute('BEGIN IMMEDIATE')
        try:
            updated = self.conn.execute("""UPDATE engine_jobs SET state=?,result=?,error=?,updated_at=?
                WHERE id=? AND state='RUNNING'""", (state, output, error, time.time(), job_id)).rowcount
            if updated:
                self._event(job_id, state, error or 'result_saved')
            elif output is not None:
                self._event(job_id, self.status(job_id)['state'], 'LATE_RESULT_DISCARDED')
            self.conn.execute('COMMIT')
        except BaseException:
            self.conn.execute('ROLLBACK')
            raise

    def recover_novel_runs(self):
        rows = self.conn.execute("""SELECT j.id,r.runner_pid,r.runner_started_at
            FROM engine_jobs j JOIN novel_jobs n ON n.job_id=j.id
            LEFT JOIN novel_job_runs r ON r.job_id=j.id WHERE j.state='RUNNING'""").fetchall()
        for job_id, pid, stored in rows:
            current = process_identity(pid) if pid else None
            if current is None or (current != 'unknown' and stored != 'unknown' and current != stored):
                self.finish_claimed(job_id, error='SERVER_INTERRUPTED')

    @staticmethod
    def novel_day():
        return datetime.now(timezone(timedelta(hours=9))).date().isoformat()

    def novel_usage(self, day=None):
        limit = self.conn.execute('SELECT daily_limit FROM novel_live_settings WHERE id=1').fetchone()
        used = self.conn.execute('''SELECT
            (SELECT COUNT(*) FROM novel_jobs WHERE attempt_day=?1) +
            COALESCE((SELECT attempts FROM novel_deleted_usage WHERE day=?1), 0)''',
                                 (day or self.novel_day(),)).fetchone()[0]
        return used, limit[0] if limit else 0

    def set_novel_limit(self, limit):
        if type(limit) is not int or not 0 <= limit <= MAX_NOVEL_DAILY_LIMIT:
            raise EngineError('INVALID_NOVEL_DAILY_LIMIT')
        self.conn.execute('INSERT OR REPLACE INTO novel_live_settings VALUES (1, ?)', (limit,))

    def run_next(self) -> dict | None:
        """One worker step. Atomic claim prevents double execution across workers.

        If a process dies mid-run, job remains RUNNING for explicit operator recovery;
        no automatic replay of potentially paid calls.
        """
        self.conn.execute('BEGIN IMMEDIATE')
        try:
            row = self.conn.execute("""SELECT id,agent,kind,prompt,timeout,attempts,max_attempts
                FROM engine_jobs WHERE state='QUEUED' AND NOT EXISTS (
                SELECT 1 FROM novel_jobs WHERE job_id=engine_jobs.id) ORDER BY created_at,id LIMIT 1""").fetchone()
            if row is None:
                self.conn.execute('COMMIT')
                return None
            job_id,agent,kind,prompt,timeout,attempts,max_attempts = row
            self.conn.execute("UPDATE engine_jobs SET state='RUNNING',attempts=attempts+1,updated_at=? WHERE id=?", (time.time(),job_id))
            self._event(job_id,'RUNNING','claimed')
            self.conn.execute('COMMIT')
        except BaseException:
            self.conn.execute('ROLLBACK')
            raise
        try:
            output = self.transport.execute(agent,kind,prompt,timeout)
            if not isinstance(output,str) or not output.strip() or len(output.encode('utf-8')) > MAX_OUTPUT_BYTES:
                raise EngineError('INVALID_AGENT_OUTPUT')
        except Exception as exc:
            # Do not persist raw exceptions, which could contain secrets.
            code = str(exc) if isinstance(exc,EngineError) and str(exc) in (
                'LIVE_EXECUTION_LOCKED_SECURITY_MODULE_REQUIRED','INVALID_AGENT_OUTPUT') else 'TRANSPORT_FAILED'
            retry = attempts + 1 < max_attempts and code != 'LIVE_EXECUTION_LOCKED_SECURITY_MODULE_REQUIRED'
            state = 'QUEUED' if retry else 'FAILED'
            self.conn.execute('UPDATE engine_jobs SET state=?,error=?,updated_at=? WHERE id=?',
                              (state,code,time.time(),job_id))
            self._event(job_id,state,code)
        else:
            self.conn.execute("UPDATE engine_jobs SET state='SUCCEEDED',result=?,error=NULL,updated_at=? WHERE id=?",
                              (output,time.time(),job_id))
            self._event(job_id,'SUCCEEDED','result_saved')
        return self.status(job_id)

    def run_until_idle(self, *, limit: int = 100) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise EngineError('INVALID_STEP_LIMIT')
        completed = []
        for _ in range(limit):
            job = self.run_next()
            if job is None:
                break
            completed.append(job)
        return completed
