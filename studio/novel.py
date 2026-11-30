"""Web-novel store: novels, episodes and immutable manuscript versions (SQLite is the only source of truth).

No model calls, no file writes. Exports are returned as text for the caller to deliver.
Manuscripts are never overwritten: every save or restore appends a new version, and a save is
accepted only against the latest version the editor was showing (prevents lost updates and
duplicate submissions).
"""
import hashlib
import sqlite3
import time
import uuid
from pathlib import Path

MAX_TITLE = 120
MAX_GENRE = 40
MAX_LOGLINE = 500
MAX_STYLE = 4000
MAX_NOTE = 200
MAX_MANUSCRIPT = 25000          # characters; one web-novel episode is ~5,500
SOURCES = {'human': '직접 편집', 'restore': '복원', 'ai': 'AI 생성'}
STATUS = {'WRITING': '집필 중', 'CONFIRMED': '확정'}

class NovelError(ValueError):
    pass

def connect(db):
    """Own connection with explicit transactions; safe to open alongside other modules."""
    path = Path(db).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10, isolation_level=None)
    conn.execute('PRAGMA busy_timeout=10000')
    conn.execute('PRAGMA foreign_keys=ON')
    ensure(conn)
    from . import novel_series          # step 4 tables; imported here to avoid a circular import
    novel_series.ensure(conn)
    from . import novel_bible, novel_continuity   # continuity (C1) tables reference bible items
    novel_bible.ensure(conn)
    novel_continuity.ensure(conn)
    return conn

def ensure(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS novels (
        id TEXT PRIMARY KEY, title TEXT NOT NULL, genre TEXT NOT NULL DEFAULT '',
        logline TEXT NOT NULL DEFAULT '', style_notes TEXT NOT NULL DEFAULT '',
        target_chars INTEGER NOT NULL DEFAULT 5500,
        created_at REAL NOT NULL, updated_at REAL NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS novel_plans (
        novel_id TEXT PRIMARY KEY REFERENCES novels(id), expected_final INTEGER NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS novel_story_guides (
        novel_id TEXT PRIMARY KEY REFERENCES novels(id),
        introduction TEXT NOT NULL, direction TEXT NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS novel_auto_memory (
        episode_id TEXT NOT NULL REFERENCES novel_episodes(id), version INTEGER NOT NULL,
        note TEXT NOT NULL, created_at REAL NOT NULL, PRIMARY KEY(episode_id, version))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS novel_continuity_records (
        episode_id TEXT NOT NULL REFERENCES novel_episodes(id), version INTEGER NOT NULL,
        kind TEXT NOT NULL, subject TEXT NOT NULL, detail TEXT NOT NULL, quote TEXT NOT NULL,
        PRIMARY KEY(episode_id, version, kind, subject))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS novel_episodes (
        id TEXT PRIMARY KEY, novel_id TEXT NOT NULL REFERENCES novels(id),
        number INTEGER NOT NULL, title TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'WRITING',
        created_at REAL NOT NULL, updated_at REAL NOT NULL,
        UNIQUE(novel_id, number))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS novel_versions (
        id TEXT PRIMARY KEY, episode_id TEXT NOT NULL REFERENCES novel_episodes(id),
        version INTEGER NOT NULL, content TEXT NOT NULL, chars INTEGER NOT NULL,
        sha256 TEXT NOT NULL, source TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
        restored_from INTEGER, created_at REAL NOT NULL,
        UNIQUE(episode_id, version))''')

def _text(value, limit, code, required=False):
    if not isinstance(value, str):
        raise NovelError(code)
    value = value.strip()
    if (required and not value) or len(value) > limit:
        raise NovelError(code)
    return value

def normalize(content):
    """Line endings only; the text itself is preserved exactly (including the last paragraph)."""
    if not isinstance(content, str):
        raise NovelError('INVALID_MANUSCRIPT')
    return content.replace('\r\n', '\n').replace('\r', '\n')

def _tx(conn):
    conn.execute('BEGIN IMMEDIATE')

# ------------------------------------------------------------------ novels

def create_novel(conn, title, genre='', logline='', style_notes='', target_chars=5500):
    title = _text(title, MAX_TITLE, 'INVALID_NOVEL_TITLE', required=True)
    genre = _text(genre, MAX_GENRE, 'INVALID_GENRE')
    logline = _text(logline, MAX_LOGLINE, 'INVALID_LOGLINE')
    style_notes = _text(style_notes, MAX_STYLE, 'INVALID_STYLE_NOTES')
    if type(target_chars) is not int or not 500 <= target_chars <= MAX_MANUSCRIPT:
        raise NovelError('INVALID_TARGET_CHARS')
    nid = uuid.uuid4().hex
    now = time.time()
    conn.execute('INSERT INTO novels(id,title,genre,logline,style_notes,target_chars,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)',
                 (nid, title, genre, logline, style_notes, target_chars, now, now))
    return nid

def delete_novel(conn, nid, confirmation):
    from . import novel_bible, novel_orders

    novel_orders.ensure(conn)
    episodes = 'SELECT id FROM novel_episodes WHERE novel_id=:nid'
    orders = 'SELECT id FROM novel_orders WHERE novel_id=:nid'
    jobs = (f'SELECT job_id FROM novel_jobs WHERE episode_id IN ({episodes}) '
            f'UNION SELECT job_id FROM novel_order_jobs WHERE order_id IN ({orders})')
    params = {'nid': nid}
    with novel_bible.write(conn):
        if confirmation != get_novel(conn, nid)['title']:
            raise NovelError('NOVEL_DELETE_CONFIRMATION')
        if (conn.execute(f"SELECT 1 FROM engine_jobs WHERE id IN ({jobs}) AND state='RUNNING'", params).fetchone()
                or conn.execute("SELECT 1 FROM novel_orders WHERE novel_id=:nid AND state='RUNNING'", params).fetchone()
                or (conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='novel_tasks'").fetchone()
                    and conn.execute(f"SELECT 1 FROM novel_tasks WHERE order_id IN ({orders}) AND state='RUNNING'",
                                     params).fetchone())):
            raise NovelError('NOVEL_DELETE_RUNNING')
        conn.execute(f'''INSERT INTO novel_deleted_usage(day, attempts)
            SELECT attempt_day, COUNT(*) FROM novel_jobs
            WHERE job_id IN ({jobs}) AND attempt_day IS NOT NULL GROUP BY attempt_day
            ON CONFLICT(day) DO UPDATE SET attempts=attempts+excluded.attempts''', params)
        for table in ('novel_synopsis_job_snapshots', 'novel_thread_job_snapshots', 'novel_job_runs', 'engine_events'):
            conn.execute(f'DELETE FROM {table} WHERE job_id IN ({jobs})', params)
        conn.execute(f'DELETE FROM engine_jobs WHERE id IN ({jobs})', params)
        conn.execute(f'DELETE FROM novel_jobs WHERE job_id IN ({jobs})', params)
        # Department orders: cards, reports and the plan fixed at consent go with the novel.
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='novel_facts'").fetchone():
            conn.execute('DELETE FROM novel_facts WHERE novel_id=:nid', params)
            conn.execute(f'DELETE FROM novel_fact_jobs WHERE episode_id IN ({episodes})', params)
        for table in ('novel_tasks', 'novel_dept_outputs', 'novel_dept_attempts', 'novel_order_dept'):
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                conn.execute(f'DELETE FROM {table} WHERE order_id IN ({orders})', params)
        conn.execute(f'DELETE FROM novel_order_jobs WHERE order_id IN ({orders})', params)
        conn.execute(f'DELETE FROM novel_order_extensions WHERE order_id IN ({orders}) OR base_id IN ({orders})', params)
        for table in ('novel_order_steps', 'novel_order_approvals'):
            conn.execute(f'DELETE FROM {table} WHERE order_id IN ({orders})', params)
        conn.execute(f'''DELETE FROM novel_synopsis_sources WHERE episode_id IN ({episodes})
            OR synopsis_id IN (SELECT id FROM novel_synopses WHERE novel_id=:nid)''', params)
        for table in ('novel_summary_approvals', 'novel_summaries', 'novel_confirmations',
                      'novel_bible_selections', 'novel_auto_memory', 'novel_continuity_records', 'novel_versions'):
            conn.execute(f'DELETE FROM {table} WHERE episode_id IN ({episodes})', params)
        for table in ('novel_synopsis_approvals', 'novel_synopses', 'novel_thread_marks', 'novel_bible',
                      'novel_orders', 'novel_plans', 'novel_story_guides', 'novel_episodes'):
            conn.execute(f'DELETE FROM {table} WHERE novel_id=:nid', params)
        conn.execute('DELETE FROM novels WHERE id=:nid', params)


def parse_expected_final(value):
    value = value.strip()
    if not value:
        return None
    if len(value) > 4 or not value.isascii() or not value.isdecimal() or int(value) < 1:
        raise NovelError('INVALID_EXPECTED_FINAL')
    return int(value)


def set_expected_final(conn, nid, expected_final):
    get_novel(conn, nid)
    if expected_final is None:
        conn.execute('DELETE FROM novel_plans WHERE novel_id=?', (nid,))
    else:
        conn.execute('INSERT INTO novel_plans VALUES (?,?) ON CONFLICT(novel_id) DO UPDATE SET expected_final=excluded.expected_final',
                     (nid, expected_final))


def _public_logline(conn, nid, logline):
    guide = conn.execute('SELECT introduction FROM novel_story_guides WHERE novel_id=?', (nid,)).fetchone()
    if guide and guide[0]:
        return guide[0]
    if logline and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='novel_orders'").fetchone():
        if conn.execute('SELECT 1 FROM novel_orders WHERE novel_id=? AND request=? LIMIT 1', (nid, logline)).fetchone():
            return ''
    return logline


def get_novel(conn, nid):
    row = conn.execute('''SELECT id,title,genre,logline,style_notes,target_chars,created_at,updated_at,
        (SELECT expected_final FROM novel_plans WHERE novel_id=novels.id) FROM novels WHERE id=?''', (nid,)).fetchone()
    if row is None:
        raise NovelError('NOVEL_NOT_FOUND')
    info = dict(zip(('id','title','genre','logline','style_notes','target_chars','created_at','updated_at','expected_final'), row))
    info['logline'] = _public_logline(conn, nid, info['logline'])
    return info

def list_novels(conn):
    rows = conn.execute('''SELECT n.id,n.title,n.genre,n.logline,n.target_chars,n.updated_at,
            (SELECT COUNT(*) FROM novel_episodes e WHERE e.novel_id=n.id AND e.number>0),
            (SELECT COALESCE(SUM(v.chars),0) FROM novel_episodes e JOIN novel_versions v ON v.episode_id=e.id
               WHERE e.novel_id=n.id AND e.number>0 AND v.version=(SELECT MAX(version) FROM novel_versions WHERE episode_id=e.id)),
            (SELECT expected_final FROM novel_plans WHERE novel_id=n.id)
        FROM novels n ORDER BY n.updated_at DESC''').fetchall()
    keys = ('id','title','genre','logline','target_chars','updated_at','episodes','total_chars','expected_final')
    items = [dict(zip(keys, row)) for row in rows]
    for item in items:
        item['logline'] = _public_logline(conn, item['id'], item['logline'])
    return items

# ------------------------------------------------------------------ episodes

def next_number(conn, nid):
    return conn.execute('SELECT COALESCE(MAX(number),0)+1 FROM novel_episodes WHERE novel_id=? AND number>0', (nid,)).fetchone()[0]

def create_episode(conn, nid, title, expected_number):
    """`expected_number` is the number the form showed; a repeated submit cannot create a second episode."""
    title = _text(title, MAX_TITLE, 'INVALID_EPISODE_TITLE')
    if type(expected_number) is not int or expected_number < 1:
        raise NovelError('INVALID_EPISODE_NUMBER')
    _tx(conn)
    try:
        get_novel(conn, nid)
        if next_number(conn, nid) != expected_number:
            raise NovelError('EPISODE_NUMBER_TAKEN')
        eid = uuid.uuid4().hex
        now = time.time()
        conn.execute('INSERT INTO novel_episodes(id,novel_id,number,title,created_at,updated_at) VALUES(?,?,?,?,?,?)',
                     (eid, nid, expected_number, title, now, now))
        conn.execute('UPDATE novels SET updated_at=? WHERE id=?', (now, nid))
        conn.execute('COMMIT')
        return eid
    except BaseException:
        conn.execute('ROLLBACK')
        raise

def archive_episode(conn, eid, confirmation):
    from . import novel_bible, novel_orders

    novel_orders.ensure(conn)
    with novel_bible.write(conn):
        ep = get_episode(conn, eid)
        nid = ep['novel_id']
        if confirmation != 'DELETE':
            raise NovelError('EPISODE_DELETE_CONFIRMATION')
        if ep['number'] != next_number(conn, nid) - 1:
            raise NovelError('EPISODE_DELETE_LATEST_ONLY')
        order = conn.execute("SELECT 1 FROM novel_orders WHERE novel_id=? AND state IN ('RUNNING','READY','PAUSED')", (nid,))
        jobs = conn.execute("""SELECT 1 FROM novel_jobs n JOIN engine_jobs j ON j.id=n.job_id
            WHERE n.episode_id=? AND j.state IN ('QUEUED','RUNNING')""", (eid,))
        if order.fetchone() or jobs.fetchone():
            raise NovelError('EPISODE_DELETE_BUSY')
        # Keep version references and free the positive episode number for a replacement.
        conn.execute("""UPDATE novel_episodes SET number=(
            SELECT MIN(0, COALESCE(MIN(number), 0))-1 FROM novel_episodes WHERE novel_id=?
            ), status='ARCHIVED' WHERE id=?""", (nid, eid))
        conn.execute('UPDATE novels SET updated_at=? WHERE id=?', (time.time(), nid))
        return nid


def rename_novel(conn, nid, title):
    title = _text(title, MAX_TITLE, 'INVALID_NOVEL_TITLE', required=True)
    _tx(conn)
    try:
        get_novel(conn, nid)
        conn.execute('UPDATE novels SET title=?,updated_at=? WHERE id=?', (title, time.time(), nid))
        conn.execute('COMMIT')
    except BaseException:
        conn.execute('ROLLBACK')
        raise

def rename_episode(conn, eid, title):
    """Title only; manuscript versions, confirmation and summaries are untouched."""
    title = _text(title, MAX_TITLE, 'INVALID_EPISODE_TITLE')
    _tx(conn)
    try:
        get_episode(conn, eid)
        conn.execute('UPDATE novel_episodes SET title=?,updated_at=? WHERE id=?', (title, time.time(), eid))
        conn.execute('COMMIT')
    except BaseException:
        conn.execute('ROLLBACK')
        raise

def get_episode(conn, eid):
    row = conn.execute('SELECT id,novel_id,number,title,status,created_at,updated_at FROM novel_episodes WHERE id=? AND number>0', (eid,)).fetchone()
    if row is None:
        raise NovelError('EPISODE_NOT_FOUND')
    return dict(zip(('id','novel_id','number','title','status','created_at','updated_at'), row))

def list_episodes(conn, nid):
    rows = conn.execute('''SELECT e.id,e.number,e.title,e.status,e.updated_at,
            COALESCE(v.version,0), COALESCE(v.chars,0)
        FROM novel_episodes e LEFT JOIN novel_versions v
          ON v.episode_id=e.id AND v.version=(SELECT MAX(version) FROM novel_versions WHERE episode_id=e.id)
        WHERE e.novel_id=? AND e.number>0 ORDER BY e.number''', (nid,)).fetchall()
    keys = ('id','number','title','status','updated_at','version','chars')
    return [dict(zip(keys, row)) for row in rows]

# ------------------------------------------------------------------ versions

def latest_version(conn, eid):
    return conn.execute('SELECT COALESCE(MAX(version),0) FROM novel_versions WHERE episode_id=?', (eid,)).fetchone()[0]

def get_version(conn, eid, version=None):
    """Full manuscript of one version (latest when `version` is None); None if nothing saved yet."""
    if version is None:
        version = latest_version(conn, eid)
    row = conn.execute('SELECT version,content,chars,sha256,source,note,restored_from,created_at FROM novel_versions WHERE episode_id=? AND version=?',
                       (eid, version)).fetchone()
    if row is None:
        return None
    return dict(zip(('version','content','chars','sha256','source','note','restored_from','created_at'), row))

def list_versions(conn, eid):
    rows = conn.execute('SELECT version,chars,source,note,restored_from,created_at FROM novel_versions WHERE episode_id=? ORDER BY version DESC', (eid,)).fetchall()
    return [dict(zip(('version','chars','source','note','restored_from','created_at'), row)) for row in rows]

def save_version(conn, eid, content, base_version, *, source='human', note='', restored_from=None):
    """Append a new version if `base_version` is still the latest. Identical text creates nothing.

    Returns (version, created). Opens and commits its own write transaction.
    """
    _tx(conn)
    try:
        result = save_version_in(conn, eid, content, base_version, source=source, note=note,
                                 restored_from=restored_from)
        conn.execute('COMMIT')
        return result
    except BaseException:
        conn.execute('ROLLBACK')
        raise


def save_version_in(conn, eid, content, base_version, *, source='human', note='', restored_from=None):
    """The body of save_version() inside the caller's write transaction; never commits.
    Used where a manuscript save must succeed or fail together with other rows (department cards)."""
    if not conn.in_transaction:
        raise NovelError('TRANSACTION_REQUIRED')
    content = normalize(content)
    if not content.strip():
        raise NovelError('EMPTY_MANUSCRIPT')
    if len(content) > MAX_MANUSCRIPT:
        raise NovelError('MANUSCRIPT_TOO_LONG')
    if source not in SOURCES:
        raise NovelError('INVALID_SOURCE')
    note = _text(note, MAX_NOTE, 'INVALID_NOTE')
    if type(base_version) is not int or base_version < 0:
        raise NovelError('INVALID_BASE_VERSION')
    episode = get_episode(conn, eid)
    latest = latest_version(conn, eid)
    if base_version != latest:
        raise NovelError('VERSION_CONFLICT')
    current = get_version(conn, eid, latest) if latest else None
    if current and current['content'] == content:
        return latest, False
    version = latest + 1
    now = time.time()
    conn.execute('INSERT INTO novel_versions(id,episode_id,version,content,chars,sha256,source,note,restored_from,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                 (uuid.uuid4().hex, eid, version, content, len(content),
                  hashlib.sha256(content.encode('utf-8')).hexdigest(), source, note, restored_from, now))
    conn.execute('UPDATE novel_episodes SET updated_at=? WHERE id=?', (now, eid))
    conn.execute('UPDATE novels SET updated_at=? WHERE id=?', (now, episode['novel_id']))
    return version, True


def restore_args(conn, eid, version):
    """(content, note, restored_from) for restoring `version` as a new version."""
    old = get_version(conn, eid, version) if type(version) is int else None
    if old is None:
        raise NovelError('VERSION_NOT_FOUND')
    return old['content'], f'v{version}에서 복원', version

def restore(conn, eid, version, base_version):
    """Restoring copies an old version into a new one; history is never rewritten."""
    content, note, restored_from = restore_args(conn, eid, version)
    return save_version(conn, eid, content, base_version, source='restore', note=note, restored_from=restored_from)

# ------------------------------------------------------------------ export

def _episode_md(number, title, content):
    heading = f'{number}화. {title}' if title else f'{number}화'
    return f'## {heading}\n\n{content}\n'

def export_episode(conn, eid):
    """(filename, markdown) for the latest version of one episode."""
    episode = get_episode(conn, eid)
    novel = get_novel(conn, episode['novel_id'])
    current = get_version(conn, eid)
    if current is None:
        raise NovelError('NOTHING_TO_EXPORT')
    body = f'# {novel["title"]}\n\n' + _episode_md(episode['number'], episode['title'], current['content'])
    return f'{novel["title"]}_{episode["number"]:03d}화.md', body

def export_novel(conn, nid):
    """(filename, markdown) of every episode's latest version, in order. Empty episodes are skipped."""
    novel = get_novel(conn, nid)
    parts = [f'# {novel["title"]}\n']
    if novel['logline']:
        parts.append(f'> {novel["logline"]}\n')
    for ep in list_episodes(conn, nid):
        current = get_version(conn, ep['id'])
        if current:
            parts.append(_episode_md(ep['number'], ep['title'], current['content']))
    if len(parts) == 1 + bool(novel['logline']):
        raise NovelError('NOTHING_TO_EXPORT')
    return f'{novel["title"]}_전체.md', '\n'.join(parts)
