"""Long-term continuity, phase C1 (docs/NOVEL_CONTINUITY_DESIGN.md v2). No model calls.

- Accumulated synopsis ("누적 줄거리"): human-written, covers episodes 1..T, approved by a human.
  Every synopsis stores a full source snapshot (one row per covered episode: approved summary ID +
  manuscript version), copied from its parent plus the new delta (rule B).
- Range rule (A): a synopsis can only extend through consecutive episodes that have a *valid*
  approved summary; it stops before the first gap.
- Draft input (C): only synopses ending before the target episode; a stale latest one is excluded
  and replaced by the newest still-valid approved synopsis (decision D3=A) unless "include once".
- Thread ledger: append-only open/resolved/dropped marks on active `thread` bible items.
All tables are append-only. The final 32,000-byte check stays in novel_context/engine (rule D).
"""
from contextlib import contextmanager
import time
import uuid

from . import novel, novel_bible, novel_series

MAX_SYNOPSIS = 4000          # D1
BUDGETS = {'synopsis': 12000, 'continuity': 9000, 'threads': 4000}   # D2: warnings only
DELTA_EPISODES = 3           # D4
REFRESH_EVERY = 5            # D5
MAX_NOTE = 300
THREAD_STATES = {'open': '열림', 'resolved': '회수', 'dropped': '포기'}


def ensure(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS novel_synopses (
        id TEXT PRIMARY KEY, novel_id TEXT NOT NULL REFERENCES novels(id), through_number INTEGER NOT NULL,
        parent_id TEXT, content TEXT NOT NULL, origin TEXT NOT NULL, job_id TEXT UNIQUE, created_at REAL NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS novel_synopsis_sources (
        synopsis_id TEXT NOT NULL REFERENCES novel_synopses(id), episode_id TEXT NOT NULL REFERENCES novel_episodes(id),
        summary_id TEXT NOT NULL, source_version INTEGER NOT NULL, PRIMARY KEY (synopsis_id, episode_id))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS novel_synopsis_approvals (
        id INTEGER PRIMARY KEY AUTOINCREMENT, novel_id TEXT NOT NULL REFERENCES novels(id),
        synopsis_id TEXT NOT NULL REFERENCES novel_synopses(id), approved_at REAL NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS novel_synopsis_job_snapshots (
        job_id TEXT PRIMARY KEY, snapshot TEXT NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS novel_thread_job_snapshots (
        job_id TEXT PRIMARY KEY, snapshot TEXT NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS novel_thread_marks (
        id INTEGER PRIMARY KEY AUTOINCREMENT, novel_id TEXT NOT NULL REFERENCES novels(id), item_id TEXT NOT NULL,
        item_revision INTEGER NOT NULL, state TEXT NOT NULL, episode_id TEXT NOT NULL REFERENCES novel_episodes(id),
        source_version INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '', origin TEXT NOT NULL, created_at REAL NOT NULL)''')


@contextmanager
def _write(conn):
    conn.execute('BEGIN IMMEDIATE')
    try:
        yield
        conn.execute('COMMIT')
    except BaseException:
        if conn.in_transaction:
            conn.execute('ROLLBACK')
        raise

# ------------------------------------------------------------------ helpers

def _episodes(conn, nid):
    return conn.execute('SELECT id, number, title FROM novel_episodes WHERE novel_id=? ORDER BY number', (nid,)).fetchall()


def valid_summary(conn, eid):
    """The episode's approved summary if it is still based on the reference version, else None."""
    item = novel_series.approved_summary(conn, eid)
    return item if item and not item['stale'] else None


def gap_reason(conn, eid):
    item = novel_series.approved_summary(conn, eid)
    if item is None:
        return '승인 요약 없음'
    return f'이전 버전 기준 v{item["source_version"]} (현재 기준 v{item["reference"]})'


def coverage(conn, nid, after=0):
    """How far a synopsis covering 1..`after` can be extended (rule A).

    Returns (last_number, gap) where gap is (number, reason) of the first episode that blocks
    extension, or None if every later episode has a valid summary.
    """
    last = after
    for eid, number, _ in _episodes(conn, nid):
        if number <= after:
            continue
        if number != last + 1 or valid_summary(conn, eid) is None:
            return last, (number, gap_reason(conn, eid) if number == last + 1 else '회차 번호 누락')
        last = number
    return last, None

# ------------------------------------------------------------------ synopses

def _synopsis(row):
    return dict(zip(('id', 'novel_id', 'through', 'parent_id', 'content', 'origin', 'job_id', 'created_at'), row))


def get_synopsis(conn, sid, nid=None):
    row = conn.execute('SELECT id,novel_id,through_number,parent_id,content,origin,job_id,created_at FROM novel_synopses WHERE id=?',
                       (sid,)).fetchone()
    if row is None or (nid is not None and row[1] != nid):
        raise novel.NovelError('SYNOPSIS_NOT_FOUND')
    return _synopsis(row)


def sources(conn, sid):
    rows = conn.execute('''SELECT s.episode_id, e.number, s.summary_id, s.source_version FROM novel_synopsis_sources s
        JOIN novel_episodes e ON e.id=s.episode_id WHERE s.synopsis_id=? ORDER BY e.number''', (sid,)).fetchall()
    return [dict(zip(('episode_id', 'number', 'summary_id', 'source_version'), r)) for r in rows]


def check(conn, sid):
    """Validity of one synopsis from its own source snapshot (rule B-1).

    valid = every source still matches the episode's current valid approved summary, and the
    sources are exactly episodes 1..through of the novel. `changed` lists episode numbers that moved.
    """
    syn = get_synopsis(conn, sid)
    snap = sources(conn, sid)
    changed = []
    for src in snap:
        current = valid_summary(conn, src['episode_id'])
        if current is None or current['id'] != src['summary_id'] or current['source_version'] != src['source_version']:
            changed.append(src['number'])
    expected = [n for _, n, _ in _episodes(conn, syn['novel_id']) if n <= syn['through']]
    complete = [s['number'] for s in snap] == expected == list(range(1, syn['through'] + 1))
    return {'valid': complete and not changed, 'changed': changed, 'complete': complete}


def approval_history(conn, nid):
    """Approved synopsis IDs, most recent approval first, each listed once."""
    seen, out = set(), []
    for (sid,) in conn.execute('SELECT synopsis_id FROM novel_synopsis_approvals WHERE novel_id=? ORDER BY id DESC', (nid,)):
        if sid not in seen:
            seen.add(sid)
            out.append(sid)
    return out


def current_approved(conn, nid):
    history = approval_history(conn, nid)
    return history[0] if history else None


def latest_valid(conn, nid, before=None):
    """Newest approved synopsis that is still valid (and ends before episode `before`, if given)."""
    for sid in approval_history(conn, nid):
        syn = get_synopsis(conn, sid)
        if before is not None and syn['through'] >= before:
            continue
        if check(conn, sid)['valid']:
            return syn
    return None


def create(conn, nid, through, content, *, parent_id=None, origin='human', job_id=None):
    """Store a synopsis draft covering 1..`through` (rules A and B). Repeats return the existing ID."""
    content = novel.normalize(content).strip() if isinstance(content, str) else ''
    if not content or len(content) > MAX_SYNOPSIS:
        raise novel.NovelError('SYNOPSIS_CONTENT')
    if type(through) is not int or through < 1:
        raise novel.NovelError('SYNOPSIS_RANGE')
    with _write(conn):
        novel.get_novel(conn, nid)
        start, base_sources = 0, []
        if parent_id:
            parent = get_synopsis(conn, parent_id, nid)
            if parent_id not in approval_history(conn, nid) or not check(conn, parent_id)['valid']:
                raise novel.NovelError('SYNOPSIS_PARENT_INVALID')
            start, base_sources = parent['through'], sources(conn, parent_id)
        if through <= start:
            raise novel.NovelError('SYNOPSIS_RANGE')
        reach, gap = coverage(conn, nid, start)
        if through > reach:
            raise novel.NovelError(f'SYNOPSIS_GAP:{gap[0] if gap else reach + 1}')
        snapshot = [(s['episode_id'], s['summary_id'], s['source_version']) for s in base_sources]
        for eid, number, _ in _episodes(conn, nid):
            if start < number <= through:
                summary = valid_summary(conn, eid)
                snapshot.append((eid, summary['id'], summary['source_version']))
        matches = conn.execute('''SELECT id FROM novel_synopses
            WHERE novel_id=? AND through_number=? AND content=? AND parent_id IS ?
            AND origin=? AND job_id IS ? ORDER BY created_at DESC,id DESC''',
                               (nid, through, content, parent_id, origin, job_id))
        for (existing_id,) in matches:
            existing = [(s['episode_id'], s['summary_id'], s['source_version']) for s in sources(conn, existing_id)]
            if existing == snapshot:
                return existing_id
        sid = uuid.uuid4().hex
        conn.execute('INSERT INTO novel_synopses VALUES (?,?,?,?,?,?,?,?)',
                     (sid, nid, through, parent_id, content, origin, job_id, time.time()))
        conn.executemany('INSERT INTO novel_synopsis_sources VALUES (?,?,?,?)',
                         [(sid, eid, summary_id, version) for eid, summary_id, version in snapshot])
        return sid


def approve(conn, nid, sid):
    """Approve after re-checking the sources (rule B-3). Returns False if already the current one."""
    with _write(conn):
        get_synopsis(conn, sid, nid)
        state = check(conn, sid)
        if not state['valid']:
            raise novel.NovelError('SYNOPSIS_SOURCES_CHANGED')
        if current_approved(conn, nid) == sid:
            return False
        conn.execute('INSERT INTO novel_synopsis_approvals(novel_id, synopsis_id, approved_at) VALUES (?,?,?)',
                     (nid, sid, time.time()))
        return True


def list_synopses(conn, nid):
    current = current_approved(conn, nid)
    approved = set(approval_history(conn, nid))
    rows = conn.execute('SELECT id,novel_id,through_number,parent_id,content,origin,job_id,created_at FROM novel_synopses '
                        'WHERE novel_id=? ORDER BY created_at DESC', (nid,)).fetchall()
    out = []
    for row in rows:
        syn = _synopsis(row)
        syn.update(check(conn, syn['id']))
        syn['current'] = syn['id'] == current
        syn['was_approved'] = syn['id'] in approved
        out.append(syn)
    return out


def refresh_status(conn, nid):
    """D5: consecutive episodes with valid summaries after the newest valid synopsis."""
    base = latest_valid(conn, nid)
    start = base['through'] if base else 0
    reach, gap = coverage(conn, nid, start)
    return {'base': base, 'start': start, 'reach': reach, 'count': reach - start, 'gap': gap,
            'due': reach - start >= REFRESH_EVERY}


def update_plan(conn, nid, through):
    """Resolve a contiguous batch, returning immutable provenance and the text to summarize."""
    novel.get_novel(conn, nid)
    base = latest_valid(conn, nid)
    start = base['through'] if base else 0
    if type(through) is not int or through <= start:
        raise novel.NovelError('SYNOPSIS_RANGE')
    provenance = [[s['episode_id'], s['summary_id'], s['source_version']] for s in sources(conn, base['id'])] if base else []
    delta = []
    for eid, number, _ in _episodes(conn, nid):
        if number <= start:
            continue
        if number > through:
            break
        if number != start + len(delta) + 1:
            raise novel.NovelError('SYNOPSIS_RANGE')
        summary = valid_summary(conn, eid)
        if summary is None:
            raise novel.NovelError(f'SYNOPSIS_GAP:{number}')
        provenance.append([eid, summary['id'], summary['source_version']])
        delta.append((number, summary['content']))
    if start + len(delta) != through:
        raise novel.NovelError('SYNOPSIS_RANGE')
    snapshot = {'novel_id': nid, 'parent_id': base['id'] if base else None,
                'through': through, 'sources': provenance}
    return snapshot, base, delta


def adopt_job_snapshot(conn, job_id, snapshot, content):
    """Save an AI draft with its original provenance, even if the sources have since changed."""
    content = novel.normalize(content).strip()
    if not 0 < len(content) <= MAX_SYNOPSIS:
        raise novel.NovelError('SYNOPSIS_JOB_CONTENT')
    nid = snapshot['novel_id']
    with _write(conn):
        existing = conn.execute('SELECT id FROM novel_synopses WHERE job_id=?', (job_id,)).fetchone()
        if existing:
            return existing[0]
        sid = uuid.uuid4().hex
        conn.execute('INSERT INTO novel_synopses VALUES (?,?,?,?,?,?,?,?)',
                     (sid, nid, snapshot['through'], snapshot['parent_id'], content, 'ai', job_id, time.time()))
        conn.executemany('INSERT INTO novel_synopsis_sources VALUES (?,?,?,?)',
                         [(sid, *source) for source in snapshot['sources']])
        return sid

# ------------------------------------------------------------------ draft input plan (rule C)

def draft_plan(conn, ep, *, include_stale=False):
    """What continuity material a draft of `ep` would use, with reasons for everything left out."""
    n = ep['number']
    used, stale, fallback = None, None, False
    for sid in approval_history(conn, ep['novel_id']):
        syn = get_synopsis(conn, sid)
        if syn['through'] >= n:
            continue                                   # never feed content from this episode or later
        state = check(conn, sid)
        if state['valid']:
            used, fallback = syn, stale is not None
            break
        if stale is None:
            stale = {**syn, **state}
            if include_stale:
                used = {**syn, 'stale': True, 'changed': state['changed']}
                break
    start = used['through'] if used else 0
    window = []
    for eid, number, title in _episodes(conn, ep['novel_id']):
        if start < number < n:
            item = novel_series.approved_summary(conn, eid)
            window.append({'episode_id': eid, 'number': number, 'title': title,
                           'content': item['content'] if item else None,
                           'source_version': item['source_version'] if item else None,
                           'reference': item['reference'] if item else novel_series.reference_version(conn, eid),
                           'stale': bool(item and item['stale'])})
    handover = window[-DELTA_EPISODES:]
    omitted = [w['number'] for w in window[:-DELTA_EPISODES]] if len(window) > DELTA_EPISODES else []
    return {'synopsis': used, 'stale': stale, 'fallback': fallback, 'handover': handover, 'omitted': omitted}

# ------------------------------------------------------------------ thread ledger

def _active_thread(conn, nid, item_id):
    for item in novel_bible.items(conn, nid):
        if item['id'] == item_id and item['category'] == 'thread' and not item['archived']:
            return item
    raise novel.NovelError('THREAD_NOT_FOUND')


def _marks(conn, item_id):
    rows = conn.execute('''SELECT m.id, m.state, m.episode_id, e.number, m.source_version, m.note, m.item_revision,
            m.origin, m.created_at FROM novel_thread_marks m JOIN novel_episodes e ON e.id=m.episode_id
        WHERE m.item_id=? AND e.number>0 ORDER BY m.id DESC''', (item_id,)).fetchall()
    return [dict(zip(('id', 'state', 'episode_id', 'number', 'source_version', 'note', 'item_revision', 'origin', 'created_at'), r))
            for r in rows]


def mark(conn, nid, item_id, state, episode_id, note='', *, origin='human', expected=None):
    """Record a human thread-state change. Exact repeats on the same sources are ignored."""
    if state not in THREAD_STATES:
        raise novel.NovelError('THREAD_STATE')
    note = novel.normalize(note).strip() if isinstance(note, str) else ''
    if len(note) > MAX_NOTE:
        raise novel.NovelError('THREAD_NOTE')
    with _write(conn):
        item = _active_thread(conn, nid, item_id)
        ep = novel.get_episode(conn, episode_id)
        if ep['novel_id'] != nid:
            raise novel.NovelError('EPISODE_NOT_FOUND')
        version = novel_series.reference_version(conn, episode_id)
        if not version:
            raise novel.NovelError('THREAD_EPISODE_EMPTY')
        history = _marks(conn, item_id)
        if expected and (item['revision'], version, history[0]['id'] if history else None) != (
                expected['item_revision'], expected['source_version'], expected['mark_id']):
            raise novel.NovelError('THREAD_PROPOSAL_CHANGED')
        if history:
            latest = history[0]
            if (latest['state'], latest['episode_id'], latest['note'], latest['source_version'],
                    latest['item_revision']) == (state, episode_id, note, version, item['revision']):
                return False
        conn.execute('''INSERT INTO novel_thread_marks(novel_id,item_id,item_revision,state,episode_id,source_version,note,origin,created_at)
            VALUES (?,?,?,?,?,?,?,?,?)''', (nid, item_id, item['revision'], state, episode_id, version, note, origin, time.time()))
        return True


def thread_review_plan(conn, nid, item_id, eid):
    item = _active_thread(conn, nid, item_id)
    episode = novel.get_episode(conn, eid)
    if episode['novel_id'] != nid:
        raise novel.NovelError('EPISODE_NOT_FOUND')
    manuscript = novel.get_version(conn, eid, novel_series.reference_version(conn, eid))
    if not manuscript:
        raise novel.NovelError('THREAD_EPISODE_EMPTY')
    history = _marks(conn, item_id)
    latest = history[0] if history else None
    snapshot = {'novel_id': nid, 'item_id': item_id, 'item_revision': item['revision'],
                'episode_id': eid, 'source_version': manuscript['version'],
                'mark_id': latest['id'] if latest else None, 'title': item['title']}
    return snapshot, item, episode, manuscript, latest


def thread_board(conn, nid):
    """Active threads; marks on any older source revision need a check."""
    out = []
    for item in novel_bible.items(conn, nid):
        if item['category'] != 'thread' or item['archived']:
            continue
        history = _marks(conn, item['id'])
        latest = history[0] if history else None
        needs_check = bool(latest and (
            latest['source_version'] != novel_series.reference_version(conn, latest['episode_id'])
            or latest['item_revision'] != item['revision']))
        out.append({'item': item, 'state': latest['state'] if latest else 'open', 'mark': latest,
                    'history': history, 'needs_check': needs_check,
                    'text': (latest['note'] if latest and latest['note'] else item['content'])})   # D8: note first
    out.sort(key=lambda t: (t['mark']['number'] if t['mark'] else 0, t['item']['title']))
    return out


def thread_candidates(conn, nid):
    """Offer open threads and stale marks; only current open threads are checked by default."""
    return [{**t, 'default': t['state'] == 'open' and not t['needs_check']} for t in thread_board(conn, nid)
            if t['state'] == 'open' or t['needs_check']]
