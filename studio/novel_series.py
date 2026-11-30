"""Step 4: episode confirmation, summaries with human approval, and hand-over to the next episode.

Everything is append-only (history is never rewritten):
- novel_confirmations: which manuscript version a human confirmed, in order. Current = latest row.
- novel_summaries: summary drafts, each tied to the manuscript version it was written from.
- novel_summary_approvals: which summary a human approved, in order. Current = latest row.

"Stale" means a review/summary was made from a manuscript version other than the episode's
reference version (the confirmed version if any, otherwise the latest saved version).
No model calls here.
"""
from contextlib import contextmanager
import time
import uuid

from . import novel

MAX_SUMMARY = 3000          # characters
HANDOVER_SUMMARIES = 3      # previous episodes whose approved summaries go into a draft input
SCENE_CHARS = 1500          # tail of the previous episode offered as "직전 장면"
ORIGINS = {'human': '직접 작성', 'ai': 'AI 초안'}


def ensure(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS novel_confirmations (
        id INTEGER PRIMARY KEY AUTOINCREMENT, episode_id TEXT NOT NULL REFERENCES novel_episodes(id),
        version INTEGER NOT NULL, confirmed_at REAL NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS novel_summaries (
        id TEXT PRIMARY KEY, episode_id TEXT NOT NULL REFERENCES novel_episodes(id),
        source_version INTEGER NOT NULL, content TEXT NOT NULL, origin TEXT NOT NULL,
        job_id TEXT UNIQUE, created_at REAL NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS novel_summary_approvals (
        id INTEGER PRIMARY KEY AUTOINCREMENT, episode_id TEXT NOT NULL REFERENCES novel_episodes(id),
        summary_id TEXT NOT NULL REFERENCES novel_summaries(id), approved_at REAL NOT NULL)''')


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

# ------------------------------------------------------------------ confirmation

def confirmed(conn, eid):
    row = conn.execute('SELECT version, confirmed_at FROM novel_confirmations WHERE episode_id=? ORDER BY id DESC LIMIT 1',
                       (eid,)).fetchone()
    return {'version': row[0], 'confirmed_at': row[1]} if row else None


def reference_version(conn, eid):
    """The version summaries and the next episode should rely on."""
    current = confirmed(conn, eid)
    return current['version'] if current else novel.latest_version(conn, eid)


def confirm(conn, eid, version):
    """Confirm `version`, which must be the latest saved version (what the writer is looking at).

    Returns True if a new confirmation was recorded, False if it was already the confirmed version.
    """
    if type(version) is not int or version < 1:
        raise novel.NovelError('INVALID_VERSION')
    with _write(conn):
        novel.get_episode(conn, eid)
        if version != novel.latest_version(conn, eid):
            raise novel.NovelError('CONFIRM_NOT_LATEST')
        current = confirmed(conn, eid)
        if current and current['version'] == version:
            return False
        now = time.time()
        conn.execute('INSERT INTO novel_confirmations(episode_id, version, confirmed_at) VALUES (?,?,?)', (eid, version, now))
        conn.execute("UPDATE novel_episodes SET status='CONFIRMED', updated_at=? WHERE id=?", (now, eid))
        return True

# ------------------------------------------------------------------ summaries

def _summary(row):
    return dict(zip(('id', 'episode_id', 'source_version', 'content', 'origin', 'job_id', 'created_at'), row))


def get_summary(conn, sid):
    row = conn.execute('SELECT id,episode_id,source_version,content,origin,job_id,created_at FROM novel_summaries WHERE id=?',
                       (sid,)).fetchone()
    if row is None:
        raise novel.NovelError('SUMMARY_NOT_FOUND')
    return _summary(row)


def add_summary(conn, eid, source_version, content, *, origin='human', job_id=None):
    """Store a summary draft. Repeats (same job, or same text for the same version) return the existing id."""
    content = novel.normalize(content).strip()
    if not content or len(content) > MAX_SUMMARY:
        raise novel.NovelError('SUMMARY_CONTENT')
    if origin not in ORIGINS:
        raise novel.NovelError('INVALID_SOURCE')
    if type(source_version) is not int or novel.get_version(conn, eid, source_version) is None:
        raise novel.NovelError('VERSION_NOT_FOUND')
    with _write(conn):
        novel.get_episode(conn, eid)
        if job_id:
            row = conn.execute('SELECT id FROM novel_summaries WHERE job_id=?', (job_id,)).fetchone()
            if row:
                return row[0]
        row = conn.execute('SELECT id FROM novel_summaries WHERE episode_id=? AND source_version=? AND content=?',
                           (eid, source_version, content)).fetchone()
        if row:
            return row[0]
        sid = uuid.uuid4().hex
        conn.execute('INSERT INTO novel_summaries VALUES (?,?,?,?,?,?,?)',
                     (sid, eid, source_version, content, origin, job_id, time.time()))
        return sid


def approved_id(conn, eid):
    row = conn.execute('SELECT summary_id FROM novel_summary_approvals WHERE episode_id=? ORDER BY id DESC LIMIT 1',
                       (eid,)).fetchone()
    return row[0] if row else None


def approve(conn, eid, sid):
    """Make `sid` the episode's approved summary. Returns False if it already was."""
    with _write(conn):
        summary = get_summary(conn, sid)
        if summary['episode_id'] != eid:
            raise novel.NovelError('SUMMARY_NOT_FOUND')
        if approved_id(conn, eid) == sid:
            return False
        conn.execute('INSERT INTO novel_summary_approvals(episode_id, summary_id, approved_at) VALUES (?,?,?)',
                     (eid, sid, time.time()))
        return True


def list_summaries(conn, eid):
    reference = reference_version(conn, eid)
    current = approved_id(conn, eid)
    rows = conn.execute('SELECT id,episode_id,source_version,content,origin,job_id,created_at FROM novel_summaries '
                        'WHERE episode_id=? ORDER BY created_at DESC', (eid,)).fetchall()
    out = []
    for row in rows:
        item = _summary(row)
        item['approved'] = item['id'] == current
        item['stale'] = item['source_version'] != reference
        out.append(item)
    return out


def approved_summary(conn, eid):
    sid = approved_id(conn, eid)
    if sid is None:
        return None
    item = get_summary(conn, sid)
    item['reference'] = reference_version(conn, eid)
    item['stale'] = item['source_version'] != item['reference']
    return item

# ------------------------------------------------------------------ progress (step 5 UI)

FLOW = ('원고 저장', '회차 확정', '요약 승인', '다음 화로')


def episode_progress(conn, eid):
    """Where an episode is in the write → confirm → next episode flow.

    step: index into FLOW of the next thing to do (3 = this episode is finished).
    """
    latest = novel.latest_version(conn, eid)
    if not latest:
        return {'step': 0, 'label': 'AI로 원고 쓰기', 'tone': 'idle', 'href': f'/novel-write?id={eid}'}
    current = confirmed(conn, eid)
    if not current or current['version'] != latest:
        label = '다시 확정하기' if current else '확정하기'
        return {'step': 1, 'label': label, 'tone': 'act', 'href': f'/episode?id={eid}'}
    return {'step': 3, 'label': '완료', 'tone': 'done', 'href': f'/episode?id={eid}'}


def novel_next(conn, nid):
    """First unfinished episode of a novel and its next action; or a prompt to add the next episode."""
    episodes = novel.list_episodes(conn, nid)
    for ep in episodes:
        progress = episode_progress(conn, ep['id'])
        if progress['step'] < 3:
            return {**progress, 'number': ep['number'], 'title': ep['title']}
    if not episodes:
        return {'step': 0, 'label': '1화 추가하기', 'tone': 'idle', 'href': f'/novel?id={nid}', 'number': 1, 'title': ''}
    return {'step': 3, 'label': '다음 화 추가', 'tone': 'done', 'href': f'/novel?id={nid}',
            'number': novel.next_number(conn, nid), 'title': ''}

# ------------------------------------------------------------------ recent activity (home)

ACTIVITY_LIMIT = 12
_TASK_LABEL = {'draft': '집필', 'review': '검토', 'revise': '퇴고', 'summary': '요약',
               'synopsis': '누적 줄거리 갱신', 'thread-review': '복선 점검', 'order-draft': '주문 집필',
               'order-polish': '주문 다듬기', 'dept-B2': '회차 설계', 'dept-C1': '부서 집필', 'dept-D1': '문장 검수',
               'dept-D2': '서사 검수', 'dept-C2': '통합 수정', 'memory-extract': '기록 후보'}
_SOURCE_LABEL = {'human': '직접 편집', 'restore': '복원', 'ai': 'AI 결과 저장'}
_JOB_ERROR = {'MODEL_TIMEOUT': '시간 초과', 'SERVER_INTERRUPTED': '서버 중단',
              'CLI_NOT_INSTALLED': 'CLI 확인 필요', 'STDIN_NOT_CONFIRMED': 'CLI 확인 필요'}


def recent_activity(conn, limit=ACTIVITY_LIMIT):
    """Latest web-novel events across all novels, newest first, built from existing records.

    Kinds: manuscript saves, confirmations, summary approvals and finished AI jobs. Consecutive
    saves of the same episode are folded into one line ("v3–v7 저장 · 5번") so editing sessions
    do not flood the list. Each item links to the episode, summary page or job it came from.
    """
    def has(table):
        return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    episode = 'JOIN novel_episodes e ON e.id={col} JOIN novels n ON n.id=e.novel_id'
    # columns: kind, at, prio, rid, nid, eid, number, ep_title, novel_title, version, extra, info, ref
    parts = [
        f"""SELECT 'save', v.created_at, 5, v.id, n.id, e.id, e.number, e.title, n.title, v.version, v.source, v.chars, NULL
            FROM novel_versions v {episode.format(col='v.episode_id')}""",
        f"""SELECT 'confirm', c.confirmed_at, 4, CAST(c.id AS TEXT), n.id, e.id, e.number, e.title, n.title, c.version, NULL, NULL, NULL
            FROM novel_confirmations c {episode.format(col='c.episode_id')}""",
        f"""SELECT 'approve', a.approved_at, 3, CAST(a.id AS TEXT), n.id, e.id, e.number, e.title, n.title, s.source_version, s.origin, NULL, s.content
            FROM novel_summary_approvals a JOIN novel_summaries s ON s.id=a.summary_id {episode.format(col='a.episode_id')}""",
    ]
    if has('novel_jobs') and has('engine_jobs'):
        parts.append(f"""SELECT 'job', j.updated_at, 2, j.id, n.id, e.id, e.number, e.title, n.title, nj.version, nj.task,
                j.state || '|' || COALESCE(j.error,'') || '|' || j.agent, j.id
            FROM novel_jobs nj JOIN engine_jobs j ON j.id=nj.job_id {episode.format(col='nj.episode_id')}
            WHERE j.state IN ('SUCCEEDED','FAILED','CANCELLED')""")
    if has('novel_synopsis_approvals'):
        parts.append("""SELECT 'synopsis', a.approved_at, 1, CAST(a.id AS TEXT), n.id, NULL, s.through_number, '', n.title,
                s.through_number, NULL, NULL, s.content
            FROM novel_synopsis_approvals a JOIN novel_synopses s ON s.id=a.synopsis_id JOIN novels n ON n.id=a.novel_id""")
    if has('novel_thread_marks'):
        parts.append(f"""SELECT 'thread', m.created_at, 1, CAST(m.id AS TEXT), n.id, e.id, e.number, e.title, n.title,
                m.source_version, m.state,
                (SELECT b.title FROM novel_bible b WHERE b.id=m.item_id ORDER BY b.revision DESC LIMIT 1), m.note
            FROM novel_thread_marks m {episode.format(col='m.episode_id')}""")
    # Fold consecutive saves of the same episode FIRST (gaps-and-islands), then limit the folded lines,
    # so a long editing session can neither be truncated nor hide older activity.
    sql = f"""WITH ev(kind, at, prio, rid, nid, eid, number, ep_title, novel_title, version, extra, info, ref)
            AS ({' UNION ALL '.join(parts)}),
        ordered AS (SELECT kind, at, prio, rid, nid, eid, number, ep_title, novel_title, version, extra, info, ref,
                    ROW_NUMBER() OVER (ORDER BY at DESC, prio, version DESC, rid DESC) AS pos FROM ev),
        flagged AS (SELECT ordered.*, CASE WHEN kind='save' AND LAG(kind) OVER w='save' AND LAG(eid) OVER w=eid
                    THEN 0 ELSE 1 END AS starts FROM ordered WINDOW w AS (ORDER BY pos)),
        grouped AS (SELECT flagged.*, SUM(starts) OVER (ORDER BY pos ROWS UNBOUNDED PRECEDING) AS grp FROM flagged),
        heads AS (SELECT grp, COUNT(*) AS cnt, MIN(version) AS first_version, MIN(pos) AS head
                  FROM grouped GROUP BY grp ORDER BY grp LIMIT ?)
        SELECT g.kind, g.at, g.nid, g.eid, g.number, g.ep_title, g.novel_title, g.version, g.extra, g.info, g.ref,
               h.cnt, h.first_version
        FROM heads h JOIN grouped g ON g.pos=h.head ORDER BY h.grp"""
    rows = conn.execute(sql, (limit,)).fetchall()
    items = []
    for kind, at, nid, eid, number, ep_title, novel_title, version, extra, info, ref, count, first in rows:
        base = {'kind': kind, 'at': at, 'novel': novel_title, 'number': number, 'episode': ep_title, 'episode_id': eid}
        if kind == 'save':
            folded = count > 1
            items.append({**base, 'version': version, 'first': first, 'count': count,
                          'label': f'원고 v{first}–v{version} 저장' if folded else f'원고 v{version} 저장',
                          'detail': f'{count}번 저장' if folded else f'{_SOURCE_LABEL.get(extra, extra)} · {info:,}자',
                          'tone': 'idle', 'href': f'/episode?id={eid}'})
        elif kind == 'synopsis':
            text = ' '.join((ref or '').split())
            items.append({**base, 'number': number, 'episode': '', 'label': f'누적 줄거리 승인 (1~{number}화)',
                          'detail': f'{text[:40]}{"…" if len(text) > 40 else ""}',
                          'tone': 'done', 'href': f'/novel-memory?id={nid}'})
        elif kind == 'thread':
            state = {'open': '열림', 'resolved': '회수', 'dropped': '포기'}.get(extra, extra)
            items.append({**base, 'label': f'복선 {state} · {info or ""}',
                          'detail': f'v{version} 기준' + (f' · {ref[:30]}' if ref else ''),
                          'tone': 'act' if extra == 'open' else 'done', 'href': f'/novel-memory?id={nid}'})
        elif kind == 'confirm':
            items.append({**base, 'episode_id': eid, 'label': f'회차 확정 v{version}', 'detail': '회차 원고로 확정',
                          'tone': 'done', 'href': f'/episode?id={eid}'})
        elif kind == 'approve':
            text = ' '.join((ref or '').split())
            items.append({**base, 'episode_id': eid, 'label': '요약 승인',
                          'detail': f'v{version} 기준 · {text[:40]}{"…" if len(text) > 40 else ""}',
                          'tone': 'done', 'href': f'/episode-summary?id={eid}'})
        else:
            state, error, agent = info.split('|')
            outcome = {'SUCCEEDED': '완료', 'CANCELLED': '취소'}.get(state) or _JOB_ERROR.get(error, '실패')
            tone = {'SUCCEEDED': 'done', 'CANCELLED': 'idle'}.get(state, 'alert')
            items.append({**base, 'episode_id': eid, 'label': f'AI {_TASK_LABEL.get(extra, extra)} {outcome}',
                          'detail': f'{"Claude" if agent == "claude" else "Codex"}' + (f' · v{version} 대상' if version else ''),
                          'tone': tone, 'href': f'/novel-job?id={ref}'})
    return items

# ------------------------------------------------------------------ hand-over to the next episode

def _previous_episodes(conn, ep, limit):
    rows = conn.execute('SELECT id, number, title FROM novel_episodes WHERE novel_id=? AND number>0 AND number<? ORDER BY number DESC LIMIT ?',
                        (ep['novel_id'], ep['number'], limit)).fetchall()
    return list(reversed(rows))


def previous_summaries(conn, ep, limit=HANDOVER_SUMMARIES):
    """Approved summaries of up to `limit` previous episodes, oldest first.

    Episodes without an approved summary are included with content None so the screen can warn.
    """
    out = []
    for eid, number, title in _previous_episodes(conn, ep, limit):
        item = approved_summary(conn, eid)
        out.append({'episode_id': eid, 'number': number, 'title': title,
                    'content': item['content'] if item else None,
                    'source_version': item['source_version'] if item else None,
                    'reference': item['reference'] if item else reference_version(conn, eid),
                    'stale': bool(item and item['stale'])})
    return out


def previous_scene(conn, ep, chars=SCENE_CHARS):
    """(number, tail text) of the previous episode's reference version, or None."""
    rows = _previous_episodes(conn, ep, 1)
    if not rows:
        return None
    eid, number, _ = rows[0]
    version = novel.get_version(conn, eid, reference_version(conn, eid))
    if version is None:
        return None
    text = version['content'].rstrip()
    if len(text) > chars:
        text = text[-chars:]
        cut = text.find('\n')
        if 0 <= cut < chars // 3:          # start at a paragraph boundary when one is near
            text = text[cut + 1:]
    return number, text
