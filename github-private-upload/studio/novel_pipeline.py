"""Stage 2 orchestrator: task cards, dependencies (a small DAG per episode), states and the parallel cap.

This module only plans and tracks cards. It never calls a model: stage 3 connects READY cards to the
existing engine (claim / execute / finish) behind the same per-order consent, daily limit and live lock.

Episode flow (roles switched off are skipped and their dependents inherit their dependencies):
    B2 회차 설계 → C1 본문 → [D1 문장 검수 ∥ D2 서사 검수] → C2 통합 수정 (only when a review is on)

Transactions (who owns them):
- Public functions open their own write transaction (BEGIN IMMEDIATE) and refuse a connection that
  already has one open — they never commit someone else's work.
- `transaction(conn)` gives an integrator one write transaction; inside it use the `*_in` functions,
  which require that transaction and never commit. Everything then commits or rolls back together.
- `adopt` and `edit_and_invalidate` are the two save boundaries: input read + hash, result/edit save,
  card state and the next cards' READY all happen in one transaction. A failed save leaves the card
  RUNNING and its dependents waiting.
- Model calls happen outside any transaction.

Execution limits:
- A card runs only if no engine job outside the cards is RUNNING (existing orders and other live
  calls share the CLIs) and the studio-wide cap allows it. Only one episode's two reviews (D1·D2)
  can ever overlap, so the effective cap is at most 2. Until every live path shares one claim rule,
  PARALLEL_ENABLED is False and the cap is 1: the first stage-3 connection stays serial under the
  existing live lock.
- A card marked INPUT_CHANGED while running (`stopping`) still counts toward the cap until its
  executor reports back; its result is then refused.
"""
from contextlib import contextmanager
import hashlib
import json
import time
import uuid

from . import novel_departments
from .novel_departments import PARALLEL_SAFE, REQUIRED_ROLES

STATES = ('PENDING', 'READY', 'RUNNING', 'WAITING_APPROVAL', 'SUCCEEDED', 'FAILED', 'PAUSED', 'CANCELLED')
TRANSITIONS = {      # SUCCEEDED is reached only through complete_in / approve_in (input re-checked)
    'PENDING': {'READY', 'PAUSED', 'CANCELLED'},
    'READY': {'RUNNING', 'PAUSED', 'CANCELLED'},
    'RUNNING': {'FAILED', 'WAITING_APPROVAL', 'CANCELLED'},
    'WAITING_APPROVAL': {'FAILED', 'CANCELLED'},
    'FAILED': {'READY', 'CANCELLED'},          # a person may retry; never automatic
    'PAUSED': {'PENDING', 'CANCELLED'},
    'SUCCEEDED': set(),
    'CANCELLED': set(),
}
EPISODE_FLOW = (('B2', ()), ('C1', ('B2',)), ('D1', ('C1',)), ('D2', ('C1',)), ('C2', ('D1', 'D2')))
CARD_ROLES = tuple(role for role, _ in EPISODE_FLOW)
REVIEWS = ('D1', 'D2')
STOPPED = ('FAILED', 'CANCELLED')
INPUT_CHANGED = 'INPUT_CHANGED'
PARALLEL_ENABLED = False
COLUMNS = ('id', 'order_id', 'number', 'role', 'depends_on', 'state', 'job_id', 'input_hash', 'error',
           'outdated', 'updated_at')


class PipelineError(Exception):
    pass


# ---- transactions and schema -------------------------------------------------------------------

@contextmanager
def transaction(conn):
    """One write transaction owned by the caller of this context. Refuses an already open transaction."""
    if conn.in_transaction:
        raise PipelineError('TRANSACTION_ALREADY_OPEN')
    conn.execute('BEGIN IMMEDIATE')
    try:
        yield conn
        conn.execute('COMMIT')
    except BaseException:
        if conn.in_transaction:
            conn.execute('ROLLBACK')
        raise


def _need_tx(conn):
    if not conn.in_transaction:
        raise PipelineError('TRANSACTION_REQUIRED')


def _table_exists(conn, name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def ensure_in(conn):
    """Create or upgrade the table inside the caller's write transaction (check and ALTER under one lock)."""
    _need_tx(conn)
    conn.execute("""CREATE TABLE IF NOT EXISTS novel_tasks(
        id TEXT PRIMARY KEY, order_id TEXT NOT NULL, number INTEGER NOT NULL, role TEXT NOT NULL,
        depends_on TEXT NOT NULL, state TEXT NOT NULL, job_id TEXT, input_hash TEXT, error TEXT,
        outdated INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL, updated_at REAL NOT NULL, UNIQUE(order_id, number, role))""")
    if 'outdated' not in {row[1] for row in conn.execute('PRAGMA table_info(novel_tasks)')}:
        conn.execute('ALTER TABLE novel_tasks ADD COLUMN outdated INTEGER NOT NULL DEFAULT 0')
    novel_departments.ensure(conn)


def ensure(conn):
    with transaction(conn):
        ensure_in(conn)


# ---- planning ----------------------------------------------------------------------------------

def flow(enabled):
    """[(role, deps)] for the switched-on roles, with skipped roles bridged to their own dependencies."""
    enabled = set(enabled) | set(REQUIRED_ROLES)
    if not enabled & set(REVIEWS):
        enabled.discard('C2')                   # integrated revision only follows a review
    full = dict(EPISODE_FLOW)

    def resolve(role):
        out = []
        for dep in full[role]:
            for item in ([dep] if dep in enabled else resolve(dep)):
                if item not in out:
                    out.append(item)
        return out
    out, ancestors = [], {}
    for role, _ in EPISODE_FLOW:
        if role not in enabled:
            continue
        deps = resolve(role)
        deps = [d for d in deps if not any(d in ancestors[other] for other in deps if other != d)]   # drop implied
        ancestors[role] = set(deps).union(*(ancestors[d] for d in deps))
        out.append((role, tuple(deps)))
    return out


def plan_episode_in(conn, order_id, number, enabled):
    """Create the cards of one episode once (UNIQUE per order, episode, role)."""
    ensure_in(conn)
    now = time.time()
    for role, deps in flow(enabled):
        conn.execute("""INSERT OR IGNORE INTO novel_tasks(id, order_id, number, role, depends_on, state,
            created_at, updated_at) VALUES(?,?,?,?,?, 'PENDING', ?, ?)""",
                     (uuid.uuid4().hex, order_id, number, role, json.dumps(deps), now, now))
    refresh_in(conn, order_id)


def plan_episode(conn, order_id, number, enabled):
    with transaction(conn):
        plan_episode_in(conn, order_id, number, enabled)
    return cards(conn, order_id, number)


# ---- reading -----------------------------------------------------------------------------------

def _rows(conn, where, args):
    if not _table_exists(conn, 'novel_tasks'):
        return []
    order = {role: index for index, role in enumerate(CARD_ROLES)}
    rows = [dict(zip(COLUMNS, row)) for row in conn.execute(
        f'SELECT {", ".join(COLUMNS)} FROM novel_tasks WHERE {where}', args)]
    for row in rows:
        row['depends_on'] = tuple(json.loads(row['depends_on']))
        row['outdated'] = bool(row['outdated'])
        row['approval_blocked'] = row['state'] == 'WAITING_APPROVAL' and row['error'] == INPUT_CHANGED
    return sorted(rows, key=lambda row: (row['order_id'], row['number'], order[row['role']]))


def cards(conn, order_id, number=None):
    """Read-only; works inside or outside a transaction and before the table exists."""
    if number is None:
        return _rows(conn, 'order_id=?', (order_id,))
    return _rows(conn, 'order_id=? AND number=?', (order_id, number))


def running_count(conn):
    """RUNNING cards of the whole studio (also the ones marked stopping)."""
    return len(_rows(conn, "state='RUNNING'", ()))


def _external_running(conn, own_job=None):
    """RUNNING engine jobs that are not a card's job: existing orders, single jobs, other live calls.
    `own_job` is the job the starting card is about to link; it is not someone else's work."""
    if not _table_exists(conn, 'engine_jobs'):
        return 0
    linked = ' AND id NOT IN (SELECT job_id FROM novel_tasks WHERE job_id IS NOT NULL)' if _table_exists(
        conn, 'novel_tasks') else ''
    return conn.execute("SELECT COUNT(*) FROM engine_jobs WHERE state='RUNNING' AND id IS NOT ?" + linked,
                        (own_job,)).fetchone()[0]


def parallel_cap(conn):
    """The cap that applies now: the saved value (at most 2, the only overlap is D1·D2), or 1 while
    parallel calls are not enabled for every live path."""
    saved = novel_departments.settings(conn)['parallel'] if _table_exists(conn, 'novel_pipeline_settings') else 1
    return min(saved, novel_departments.MAX_PARALLEL) if PARALLEL_ENABLED else 1


# ---- state changes (inside a transaction) ------------------------------------------------------

def refresh_in(conn, order_id):
    """Move PENDING cards whose dependencies all succeeded to READY. Returns the blocked cards
    (a dependency failed or was cancelled); they stay PENDING until a person decides."""
    _need_tx(conn)
    by_key = {(card['number'], card['role']): card for card in _rows(conn, 'order_id=?', (order_id,))}
    blocked = []
    for card in by_key.values():
        if card['state'] != 'PENDING':
            continue
        deps = [by_key[(card['number'], dep)]['state'] for dep in card['depends_on']]
        if any(state in STOPPED for state in deps):
            blocked.append(card)
        elif all(state == 'SUCCEEDED' for state in deps):
            conn.execute("UPDATE novel_tasks SET state='READY', updated_at=? WHERE id=? AND state='PENDING'",
                         (time.time(), card['id']))
    return blocked


def _may_run(conn, card, running, cap, own_job=None):
    if _external_running(conn, own_job):
        return False
    if not running:
        return True
    if len(running) >= cap or card['role'] not in PARALLEL_SAFE:
        return False
    return all(other['role'] in PARALLEL_SAFE and other['order_id'] == card['order_id']
               and other['number'] == card['number'] for other in running)


def start_in(conn, card_id, job_id, digest):
    """READY → RUNNING exactly once and only within the studio-wide cap read in this transaction.
    Returns False if the card is not READY, another engine job runs, or the cap/parallel rule says no.
    Stage 3 links the engine job, counts the attempt and writes the audit row in this same transaction."""
    ensure_in(conn)
    found = _rows(conn, 'id=?', (card_id,))
    if not found or found[0]['state'] != 'READY':
        return False
    if not _may_run(conn, found[0], _rows(conn, "state='RUNNING'", ()), parallel_cap(conn), job_id):
        return False
    conn.execute("""UPDATE novel_tasks SET state='RUNNING', job_id=?, input_hash=?, error=NULL, outdated=0,
        updated_at=? WHERE id=? AND state='READY'""", (job_id, digest, time.time(), card_id))
    return True


def _adopt_in(conn, card_id, current_digest, expected):
    _need_tx(conn)
    found = _rows(conn, 'id=?', (card_id,))
    if not found:
        raise PipelineError('TASK_NOT_FOUND')
    card = found[0]
    if card['state'] != expected:
        raise PipelineError('TASK_TRANSITION_' + card['state'] + '_SUCCEEDED')
    fresh = card['error'] != INPUT_CHANGED and card['input_hash'] == current_digest
    conn.execute('UPDATE novel_tasks SET state=?, error=?, updated_at=? WHERE id=?',
                 ('SUCCEEDED' if fresh else 'CANCELLED', None if fresh else INPUT_CHANGED, time.time(), card_id))
    refresh_in(conn, card['order_id'])
    return fresh


def complete_in(conn, card_id, current_digest):
    """RUNNING → SUCCEEDED if the input is unchanged, else CANCELLED/INPUT_CHANGED. Never commits."""
    return _adopt_in(conn, card_id, current_digest, 'RUNNING')


def approve_in(conn, card_id, current_digest):
    """WAITING_APPROVAL → SUCCEEDED with the same input re-check as completion."""
    return _adopt_in(conn, card_id, current_digest, 'WAITING_APPROVAL')


def move_in(conn, card_id, state, error=None):
    """Any non-success transition, checked against TRANSITIONS."""
    _need_tx(conn)
    if state not in STATES:
        raise PipelineError('INVALID_TASK_STATE')
    row = conn.execute('SELECT state, order_id FROM novel_tasks WHERE id=?', (card_id,)).fetchone()
    if not row:
        raise PipelineError('TASK_NOT_FOUND')
    if state not in TRANSITIONS[row[0]]:
        raise PipelineError('TASK_TRANSITION_' + row[0] + '_' + state)
    conn.execute('UPDATE novel_tasks SET state=?, error=?, updated_at=? WHERE id=?', (state, error, time.time(), card_id))
    refresh_in(conn, row[1])


def invalidate_in(conn, order_id, number, role):
    """The output of `role` changed. For every card that reads it:
    not started → cancelled; RUNNING/WAITING_APPROVAL → marked INPUT_CHANGED ('stopping', result will be
    refused, still counts toward the cap); SUCCEEDED → kept but flagged outdated."""
    _need_tx(conn)
    result = {'cancelled': [], 'stopping': [], 'outdated': []}
    episode = {card['role']: card for card in _rows(conn, 'order_id=? AND number=?', (order_id, number))}
    dependents, frontier = set(), {role}
    while frontier:
        nxt = {r for r, card in episode.items() if set(card['depends_on']) & frontier} - dependents
        dependents |= nxt
        frontier = nxt
    now = time.time()
    for r in sorted(dependents):
        card = episode[r]
        if card['state'] in ('PENDING', 'READY', 'PAUSED'):
            conn.execute("UPDATE novel_tasks SET state='CANCELLED', error=?, updated_at=? WHERE id=?",
                         (INPUT_CHANGED, now, card['id']))
            result['cancelled'].append(r)
        elif card['state'] in ('RUNNING', 'WAITING_APPROVAL'):
            conn.execute('UPDATE novel_tasks SET error=?, updated_at=? WHERE id=?', (INPUT_CHANGED, now, card['id']))
            result['stopping'].append(r)
        elif card['state'] == 'SUCCEEDED':
            conn.execute('UPDATE novel_tasks SET outdated=1, updated_at=? WHERE id=?', (now, card['id']))
            result['outdated'].append(r)
    return result


def _runner_alive(conn, job_id):
    """Whether the process recorded as running this job still exists as the same process.
    A RUNNING engine row alone does not prove a CLI is alive (the server may have died)."""
    if not _table_exists(conn, 'novel_job_runs'):
        return False
    from .engine import process_identity
    row = conn.execute('SELECT runner_pid, runner_started_at FROM novel_job_runs WHERE job_id=?', (job_id,)).fetchone()
    if not row or not row[0]:
        return False
    current = process_identity(row[0])
    return current is not None and (current == 'unknown' or row[1] == 'unknown' or current == row[1])


def reconcile_in(conn):
    """After a restart (run it after Engine.recover_novel_runs): RUNNING cards whose engine job is not
    RUNNING, or whose recorded runner process is gone, were interrupted. They become
    FAILED/SERVER_INTERRUPTED (no automatic re-run); a person decides to resume."""
    ensure_in(conn)
    stuck = []
    for card in _rows(conn, "state='RUNNING'", ()):
        job = (conn.execute('SELECT state FROM engine_jobs WHERE id=?', (card['job_id'],)).fetchone()
               if card['job_id'] and _table_exists(conn, 'engine_jobs') else None)
        if not job or job[0] != 'RUNNING' or not _runner_alive(conn, card['job_id']):
            conn.execute("UPDATE novel_tasks SET state='FAILED', error='SERVER_INTERRUPTED', updated_at=? WHERE id=?",
                         (time.time(), card['id']))
            stuck.append(card['id'])
    return stuck


REATTACHABLE = ('SERVER_INTERRUPTED', 'SAVE_FAILED')


def reopen_in(conn, order_id, number, enabled):
    """A person resumed the order: cards cancelled because their input changed are planned again,
    failed cards go back to PENDING (READY once their dependencies hold). A failed card whose engine job had already SUCCEEDED (the result
    was never adopted) is put back to RUNNING instead, so its stored result is checked and adopted
    without calling the model again. Returns the reattached card ids."""
    ensure_in(conn)
    conn.execute("DELETE FROM novel_tasks WHERE order_id=? AND number=? AND state='CANCELLED' AND error=?",
                 (order_id, number, INPUT_CHANGED))
    reattached = []
    for card in _rows(conn, "order_id=? AND number=? AND state='FAILED'", (order_id, number)):
        job = (conn.execute('SELECT state FROM engine_jobs WHERE id=?', (card['job_id'],)).fetchone()
               if card['job_id'] and _table_exists(conn, 'engine_jobs') else None)
        if card['error'] in REATTACHABLE and job == ('SUCCEEDED',) and not _rows(conn, "state='RUNNING'", ()):
            conn.execute("UPDATE novel_tasks SET state='RUNNING', error=NULL, updated_at=? WHERE id=?",
                         (time.time(), card['id']))
            reattached.append(card['id'])
        else:
            conn.execute("UPDATE novel_tasks SET state='PENDING', error=NULL, job_id=NULL, input_hash=NULL, "
                         "updated_at=? WHERE id=?", (time.time(), card['id']))      # refresh_in readies it
    plan_episode_in(conn, order_id, number, enabled)
    return reattached


# ---- standalone wrappers (own transaction) -----------------------------------------------------

def refresh(conn, order_id):
    with transaction(conn):
        return refresh_in(conn, order_id)


def start(conn, card_id, job_id, digest):
    with transaction(conn):
        return start_in(conn, card_id, job_id, digest)


def complete(conn, card_id, current_digest):
    """Standalone completion for callers with nothing else to save. Prefer adopt()."""
    with transaction(conn):
        return complete_in(conn, card_id, current_digest)


def move(conn, card_id, state, error=None):
    with transaction(conn):
        move_in(conn, card_id, state, error)


def invalidate_after(conn, order_id, number, role):
    with transaction(conn):
        return invalidate_in(conn, order_id, number, role)


def reconcile(conn):
    with transaction(conn):
        return reconcile_in(conn)


def adopt(conn, card_id, read_input, save_result, *, approve=False):
    """The result save boundary. In one transaction: read the current input (after the lock is held)
    and hash it, adopt or refuse the card, save the result only if adopted, ready the next cards.
    read_input(conn) -> tuple of parts to hash; save_result(conn) writes the result rows.
    If save_result raises, everything rolls back: the card stays as it was and nothing downstream starts."""
    with transaction(conn):
        digest = input_hash(*read_input(conn))
        fresh = (approve_in if approve else complete_in)(conn, card_id, digest)
        if fresh:
            save_result(conn)
        return fresh


def edit_and_invalidate(conn, order_id, number, role, save_edit):
    """A person's manuscript save and the invalidation of the cards that read it, in one transaction."""
    with transaction(conn):
        save_edit(conn)
        return invalidate_in(conn, order_id, number, role)


def redo_in(conn, order_id, number, role, enabled):
    """A finished card's result is stale and must be made again (a new call, under the order's consent).
    Cards that read it are invalidated like after a manuscript change, the card goes back to PENDING
    (job and input hash cleared — its earlier result rows stay as history), and the cancelled readers are
    planned again. Refuses a card that is not SUCCEEDED."""
    _need_tx(conn)
    found = _rows(conn, 'order_id=? AND number=? AND role=?', (order_id, number, role))
    if not found or found[0]['state'] != 'SUCCEEDED':
        raise PipelineError('TASK_NOT_REDOABLE')
    invalidate_in(conn, order_id, number, role)
    conn.execute("""UPDATE novel_tasks SET state='PENDING', job_id=NULL, input_hash=NULL, error=NULL, outdated=0,
        updated_at=? WHERE id=?""", (time.time(), found[0]['id']))
    conn.execute("DELETE FROM novel_tasks WHERE order_id=? AND number=? AND state='CANCELLED' AND error=?",
                 (order_id, number, INPUT_CHANGED))
    plan_episode_in(conn, order_id, number, enabled)


def cancel_unfinished_in(conn, order_id, number, error='ORDER_RESOLVED'):
    """A person settled the episode (kept a manuscript or ended the order): its unstarted cards end."""
    _need_tx(conn)
    if not _table_exists(conn, 'novel_tasks'):
        return 0
    return conn.execute("""UPDATE novel_tasks SET state='CANCELLED', error=?, updated_at=?
        WHERE order_id=? AND number=? AND state IN ('PENDING','READY','PAUSED','FAILED')""",
                        (error, time.time(), order_id, number)).rowcount


def next_ready(conn, order_id, parallel=None, number=None):
    """Cards that may start now (a hint; start_in() is what enforces the cap). Never marks anything."""
    cap = parallel_cap(conn) if parallel is None else parallel
    running = _rows(conn, "state='RUNNING'", ())
    picked = []
    for card in (c for c in cards(conn, order_id, number) if c['state'] == 'READY'):
        if _may_run(conn, card, running + picked, cap):
            picked.append(card)
        elif not picked and not running:
            break
    return picked


def input_hash(*parts):
    """Hash of everything a card reads (manuscript version text, settings, outline) for cache and invalidation."""
    digest = hashlib.sha256()
    for part in parts:
        data = part.encode('utf-8') if isinstance(part, str) else bytes(part)
        digest.update(len(data).to_bytes(8, 'big') + data)
    return digest.hexdigest()
