"""Versioned story bible and saved episode selections."""
from contextlib import contextmanager
import time

from . import novel


CATEGORIES = {'character': '인물', 'world': '세계관', 'setting': '설정',
              'thread': '복선', 'fact': '확정 사실'}
MAX_BODY = 7000
MAX_SELECTION = 100


def ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS novel_bible (
        id TEXT NOT NULL, revision INTEGER NOT NULL,
        novel_id TEXT NOT NULL REFERENCES novels(id),
        category TEXT NOT NULL, title TEXT NOT NULL, content TEXT NOT NULL,
        archived INTEGER NOT NULL DEFAULT 0, updated_at REAL NOT NULL,
        PRIMARY KEY (id, revision))""")
    conn.execute("""CREATE INDEX IF NOT EXISTS novel_bible_novel
        ON novel_bible(novel_id, id, revision)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS novel_bible_selections (
        episode_id TEXT NOT NULL REFERENCES novel_episodes(id),
        item_id TEXT NOT NULL, PRIMARY KEY (episode_id, item_id))""")


@contextmanager
def write(conn):
    conn.execute('BEGIN IMMEDIATE')
    try:
        yield
        conn.execute('COMMIT')
    except BaseException:
        if conn.in_transaction:
            conn.execute('ROLLBACK')
        raise


def _item(row):
    return dict(zip(('id', 'revision', 'novel_id', 'category', 'title', 'content', 'archived',
                     'updated_at'), row))


def history(conn, nid, item_id):
    rows = conn.execute('SELECT * FROM novel_bible WHERE novel_id=? AND id=? ORDER BY revision DESC',
                        (nid, item_id))
    return [_item(row) for row in rows]


def items(conn, nid):
    rows = conn.execute("""SELECT * FROM novel_bible b WHERE novel_id=? AND revision=(
        SELECT MAX(revision) FROM novel_bible WHERE id=b.id) ORDER BY title, id""", (nid,))
    return [_item(row) for row in rows]


def save(conn, nid, item_id, base, category, title, content):
    title = title.strip()
    content = novel.normalize(content)
    if category not in CATEGORIES or not title or len(title) > novel.MAX_TITLE:
        raise novel.NovelError('BIBLE_FIELDS')
    if not content.strip() or len(content) > MAX_BODY:
        raise novel.NovelError('BIBLE_CONTENT')
    with write(conn):
        novel.get_novel(conn, nid)
        row = conn.execute('SELECT * FROM novel_bible WHERE id=? ORDER BY revision DESC LIMIT 1',
                           (item_id,)).fetchone()
        if row:
            current = _item(row)
            if current['novel_id'] != nid or current['archived']:
                raise novel.NovelError('BIBLE_NOT_FOUND')
            if (current['category'], current['title'], current['content']) == (category, title, content):
                return
            if current['revision'] != base:
                raise novel.NovelError('BIBLE_CONFLICT')
        elif base != 0:
            raise novel.NovelError('BIBLE_NOT_FOUND')
        conn.execute('INSERT INTO novel_bible VALUES (?, ?, ?, ?, ?, ?, 0, ?)',
                     (item_id, base + 1, nid, category, title, content, time.time()))


def archive(conn, nid, item_id, base):
    with write(conn):
        versions = history(conn, nid, item_id)
        if not versions:
            raise novel.NovelError('BIBLE_NOT_FOUND')
        current = versions[0]
        if current['archived']:
            return
        if current['revision'] != base:
            raise novel.NovelError('BIBLE_CONFLICT')
        conn.execute('INSERT INTO novel_bible VALUES (?, ?, ?, ?, ?, ?, 1, ?)',
                     (item_id, base + 1, nid, current['category'], current['title'],
                      current['content'], time.time()))


def unarchive(conn, nid, item_id, base):
    """Bring an archived item back as a NEW revision (archived=0, same content); history is kept.

    Episode selections made before archiving are cleared, so a restored item is never silently
    re-included in AI inputs — the writer selects it again per episode. Returns False if the item
    was already active (repeat click).
    """
    with write(conn):
        versions = history(conn, nid, item_id)
        if not versions:
            raise novel.NovelError('BIBLE_NOT_FOUND')
        current = versions[0]
        if not current['archived']:
            return False
        if current['revision'] != base:
            raise novel.NovelError('BIBLE_CONFLICT')
        conn.execute('INSERT INTO novel_bible VALUES (?, ?, ?, ?, ?, ?, 0, ?)',
                     (item_id, base + 1, nid, current['category'], current['title'],
                      current['content'], time.time()))
        conn.execute('DELETE FROM novel_bible_selections WHERE item_id=?', (item_id,))
        return True


def selection(conn, eid):
    return {row[0] for row in conn.execute(
        'SELECT item_id FROM novel_bible_selections WHERE episode_id=?', (eid,))}


def resolve(conn, nid, selected):
    available = {item['id']: item for item in items(conn, nid) if not item['archived']}
    if len(selected) > MAX_SELECTION or selected - available.keys():
        raise novel.NovelError('BIBLE_SELECTION')
    return [item for key, item in available.items() if key in selected]


def save_selection(conn, ep, selected):
    with write(conn):
        resolve(conn, ep['novel_id'], selected)
        conn.execute('DELETE FROM novel_bible_selections WHERE episode_id=?', (ep['id'],))
        conn.executemany('INSERT INTO novel_bible_selections VALUES (?, ?)',
                         ((ep['id'], item_id) for item_id in selected))
