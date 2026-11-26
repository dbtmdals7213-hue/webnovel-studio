"""Five departments and ten logical roles of the web-novel studio.

Stage 1: registry (department, duty, default AI, existing tasks per role).
Stage 2 additions: estimated load per role, a usage-balanced default split between the two
subscriptions, and saved per-role settings (AI, on/off) plus the parallel cap.
No role is started automatically; jobs still start only from an order the person agreed to.
"""
from collections import namedtuple
import time

from . import novel_orders

Role = namedtuple('Role', 'id dept name duty agent note')

DEPARTMENTS = (
    ('A', '세계관·설정 기획부'),
    ('B', '스토리 구성부'),
    ('C', '집필부'),
    ('D', '편집·품질검수부'),
    ('E', '작품 기억·연속성 관리부'),
)
DEPT_NAME = dict(DEPARTMENTS)

# Default AI per role: balanced by estimated usage (see ROLE_LOAD), and the AI that makes something
# is never the one that checks it (A1→A2, B2→C1, C1→D1·D2, D→C2 all cross between the two AIs).
ROLES = (
    Role('A1', 'A', '설정 설계자', '세계관·장소·조직·능력·인물 설정 제안', 'claude', ''),
    Role('A2', 'A', '규칙 검증자', '기존 정설과 새 설정의 모순·영향 범위 검토', 'codex', ''),
    Role('B1', 'B', '장기 플래너', '10~30화 단위 아크, 갈등·반전·복선 시점 설계', 'claude', ''),
    Role('B2', 'B', '회차 설계자', '회차 목표, 사건 순서, 장면 구성, 클리프행어', 'codex', ''),
    Role('C1', 'C', '본문 작가', '승인된 설계와 기억을 바탕으로 본문 집필', 'claude', ''),
    Role('C2', 'C', '문체 편집자', '검수 의견을 한 번에 반영한 수정, 문체 일관성 보정', 'claude', ''),
    Role('D1', 'D', '문장 편집자', '오탈자, 반복 표현, 가독성, 문장 리듬 검토', 'codex', ''),
    Role('D2', 'D', '서사 검수자', '인과관계, 동기, 긴장감, 설정 위반, 복선 검토', 'codex', ''),
    Role('E1', 'E', '기록 관리자', '확정 회차에서 사건·인물·시간선·복선 기록', 'codex', '프로그램 처리 우선, 필요할 때만 AI'),
    Role('E2', 'E', '연속성 감사자', '이전 기록과 비교해 시간선·인물·복선 충돌 감지', 'codex', ''),
)
ROLE = {role.id: role for role in ROLES}
PROMPT_DEFAULTS = {'A1': 'codex', 'A2': 'codex', 'B1': 'codex', 'B2': 'claude', 'C1': 'claude', 'C2': 'claude',
                   'D1': 'claude', 'D2': 'codex', 'E1': 'codex', 'E2': 'codex'}   # the request document's first draft

# Estimated usage per episode, relative units (writing one episode of about 6,500 characters = 10).
# Estimates, not measurements: reading a whole manuscript and writing a long answer dominate.
ROLE_LOAD = {
    'A1': (0.5, '작품 시작·설정 변경 때만'),
    'A2': (0.5, '작품 시작·설정 변경 때만'),
    'B1': (0.5, '10~30화마다 한 번'),
    'B2': (3, '매 회차 · 짧은 설계안'),
    'C1': (10, '매 회차 · 본문 전체 작성'),
    'C2': (6, '검수 뒤 수정이 필요할 때 · 원고 전체 재작성'),
    'D1': (4, '매 회차 · 원고 전체 읽기'),
    'D2': (5, '매 회차 · 원고와 설정 읽기'),
    'E1': (1, '확정 회차마다 · 대부분 프로그램 처리'),
    'E2': (4, '매 회차 또는 몇 화마다 · 원고와 기록 읽기'),
}

# Existing job tasks and the role they already play. Roles missing here have no runnable task yet.
TASK_ROLE = {
    'order-draft': 'C1', 'draft': 'C1',
    'order-polish': 'C2', 'revise': 'C2',
    'review': 'D1',
    'summary': 'E1', 'synopsis': 'E1',
    'thread-review': 'E2',
    'dept-B2': 'B2', 'dept-C1': 'C1', 'dept-D1': 'D1', 'dept-D2': 'D2', 'dept-C2': 'C2',   # department orders
    'memory-extract': 'E1',                                                                # stage 4 proposals
}
READY_ROLES = frozenset(TASK_ROLE.values())
REQUIRED_ROLES = frozenset({'C1'})          # writing cannot be switched off
PARALLEL_SAFE = frozenset({'D1', 'D2'})     # independent reviews of one fixed manuscript version
TEAMS = ('claude', 'codex')
MAX_PARALLEL = 2                            # only one episode's D1·D2 can overlap


def ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS novel_role_settings(
        role TEXT PRIMARY KEY, agent TEXT NOT NULL CHECK(agent IN ('codex','claude')),
        enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)), updated_at REAL NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS novel_pipeline_settings(
        key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL NOT NULL)""")


def settings(conn):
    """{'agents': role -> AI, 'enabled': set of role ids, 'parallel': int} with defaults filled in."""
    ensure(conn)
    agents = {role.id: role.agent for role in ROLES}
    enabled = {role.id for role in ROLES}
    for role, agent, on in conn.execute('SELECT role, agent, enabled FROM novel_role_settings'):
        if role in ROLE:
            agents[role] = agent
            if not on and role not in REQUIRED_ROLES:
                enabled.discard(role)
    row = conn.execute("SELECT value FROM novel_pipeline_settings WHERE key='parallel'").fetchone()
    parallel = min(int(row[0]), MAX_PARALLEL) if row and row[0].isdigit() and int(row[0]) >= 1 else 1   # an old 3 reads as 2
    return {'agents': agents, 'enabled': enabled, 'parallel': parallel}


def save(conn, agents, enabled, parallel):
    """Store the whole role table at once. Unknown roles or AIs, or a required role switched off, are refused."""
    from .novel import NovelError
    if set(agents) != set(ROLE) or any(agent not in TEAMS for agent in agents.values()):
        raise NovelError('INVALID_ROLE_SETTINGS')
    if not set(enabled) <= set(ROLE) or not REQUIRED_ROLES <= set(enabled):
        raise NovelError('INVALID_ROLE_SETTINGS')
    if not 1 <= parallel <= MAX_PARALLEL:
        raise NovelError('INVALID_PARALLEL')
    ensure(conn)
    now = time.time()
    with conn:
        for role in ROLES:
            conn.execute("""INSERT INTO novel_role_settings(role, agent, enabled, updated_at) VALUES(?,?,?,?)
                ON CONFLICT(role) DO UPDATE SET agent=excluded.agent, enabled=excluded.enabled,
                updated_at=excluded.updated_at""", (role.id, agents[role.id], int(role.id in enabled), now))
        conn.execute("""INSERT INTO novel_pipeline_settings(key, value, updated_at) VALUES('parallel',?,?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""", (str(parallel), now))


def assignments(order=None, saved=None):
    """Role id -> AI for now: saved settings (or defaults); the latest order still decides who writes
    and, in AI-team mode, who polishes, because that is what its jobs actually run."""
    agents = dict(saved) if saved else {role.id: role.agent for role in ROLES}
    if order:
        agents['C1'] = order['agent']
        if order.get('mode') == 'team':
            agents['C2'] = novel_orders.POLISHER[order['agent']]
    return agents


def team_roles(team, order=None, saved=None):
    """Roles seated in one AI's team room, in department order."""
    agents = assignments(order, saved)
    return [role for role in ROLES if agents[role.id] == team]


def load_share(agents, enabled=None):
    """Estimated share of per-episode usage for each AI, in percent, from ROLE_LOAD."""
    enabled = set(ROLE) if enabled is None else set(enabled)
    units = {team: sum(ROLE_LOAD[rid][0] for rid, agent in agents.items() if agent == team and rid in enabled)
             for team in TEAMS}
    total = sum(units.values()) or 1
    return {'units': units, 'percent': {team: round(units[team] * 100 / total) for team in TEAMS}}


def role_of(task):
    return TASK_ROLE.get(task)
