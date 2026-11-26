"""Local orchestration plans, immutable evidence approvals, and audit records.

No model execution, Git mutation, or automatic merge happens here.
"""
import hashlib
import json
import sqlite3
import uuid
from pathlib import Path
from . import core

AGENTS = ('codex', 'claude')
PHASES = ('planning', 'implementation', 'testing', 'review', 'approval')
RISK = ('L1', 'L2', 'L3')
DEFAULTS = {
    'codex': {'pm': 'codex', 'frontend': 'codex', 'backend': 'codex', 'database': 'codex', 'qa': 'codex'},
    'claude': {'pm': 'claude', 'frontend': 'claude', 'backend': 'claude', 'database': 'claude', 'qa': 'claude'},
    'mixed': {'pm': 'codex', 'frontend': 'claude', 'backend': 'claude', 'database': 'claude', 'qa': 'codex'},
    'dual': {'pm': 'codex', 'frontend': 'claude', 'backend': 'claude', 'database': 'claude', 'qa': 'codex'},
}

def canonical(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(',', ':'))

def digest(data):
    return hashlib.sha256(canonical(data).encode('utf-8')).hexdigest()

def ensure(c):
    c.executescript('''
    CREATE TABLE IF NOT EXISTS team_assignments(project_id TEXT NOT NULL REFERENCES projects(id), role TEXT NOT NULL, agent TEXT NOT NULL, PRIMARY KEY(project_id,role));
    CREATE TABLE IF NOT EXISTS work_plans(task_id TEXT PRIMARY KEY REFERENCES tasks(id), plan_json TEXT NOT NULL, plan_sha256 TEXT NOT NULL, risk TEXT NOT NULL, created TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS approval_requests(id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id), evidence_json TEXT NOT NULL, evidence_sha256 TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, decided TEXT, reason TEXT);
    CREATE TABLE IF NOT EXISTS studio_audit(id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT NOT NULL, subject TEXT NOT NULL, payload_sha256 TEXT NOT NULL, previous_hash TEXT NOT NULL, record_hash TEXT NOT NULL, created TEXT NOT NULL);
    ''')
    c.commit()

def audit(c, action, subject, payload):
    previous = c.execute('SELECT record_hash FROM studio_audit ORDER BY id DESC LIMIT 1').fetchone()
    previous_hash = previous[0] if previous else '0' * 64
    stamp = core.now()
    payload_hash = digest(payload)
    record_hash = digest([previous_hash, action, subject, payload_hash, stamp])
    c.execute('INSERT INTO studio_audit(action,subject,payload_sha256,previous_hash,record_hash,created) VALUES(?,?,?,?,?,?)',
              (action, subject, payload_hash, previous_hash, record_hash, stamp))

def verify_audit(c):
    previous = '0' * 64
    count = 0
    for action, subject, payload_hash, prev, recorded, stamp in c.execute('SELECT action,subject,payload_sha256,previous_hash,record_hash,created FROM studio_audit ORDER BY id'):
        if prev != previous or recorded != digest([prev, action, subject, payload_hash, stamp]):
            raise ValueError('AUDIT_CHAIN_TAMPERED')
        previous = recorded
        count += 1
    return {'status': 'AUDIT_CHAIN_OK', 'records': count, 'last_hash': previous}

def configure_team(c, project_id, assignments=None):
    ensure(c)
    row = c.execute('SELECT mode FROM projects WHERE id=?', (project_id,)).fetchone()
    if not row:
        raise ValueError('PROJECT_NOT_FOUND')
    mode = row[0]
    team = dict(DEFAULTS[mode])
    if assignments:
        if not isinstance(assignments, dict) or set(assignments) - set(core.ROLES):
            raise ValueError('INVALID_TEAM_ROLE')
        team.update(assignments)
    if any(agent not in AGENTS for agent in team.values()):
        raise ValueError('INVALID_TEAM_AGENT')
    if mode in AGENTS and any(agent != mode for agent in team.values()):
        raise ValueError('AGENT_NOT_IN_MODE')
    with c:
        for role, agent in team.items():
            c.execute('INSERT OR REPLACE INTO team_assignments VALUES(?,?,?)', (project_id, role, agent))
        audit(c, 'team_configured', project_id, team)
    return {'project_id': project_id, 'mode': mode, 'assignments': team}

def team_for(c, project_id):
    ensure(c)
    row = c.execute('SELECT mode FROM projects WHERE id=?', (project_id,)).fetchone()
    if not row:
        raise ValueError('PROJECT_NOT_FOUND')
    assignments = dict(c.execute('SELECT role,agent FROM team_assignments WHERE project_id=?', (project_id,)))
    return {'project_id': project_id, 'mode': row[0], 'assignments': {**DEFAULTS[row[0]], **assignments}}

def plan(c, task_id, risk='L2'):
    ensure(c)
    if risk not in RISK:
        raise ValueError('INVALID_RISK')
    row = c.execute('SELECT t.role,t.state,p.id,p.mode FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?', (task_id,)).fetchone()
    if not row:
        raise ValueError('TASK_NOT_FOUND')
    role, state, project_id, mode = row
    if state not in ('DRAFT', 'READY'):
        raise ValueError('PLAN_REQUIRES_DRAFT_OR_READY')
    team = team_for(c, project_id)['assignments']
    implementer = team[role]
    reviewer = ('claude' if implementer == 'codex' else 'codex') if mode in ('dual', 'mixed') else implementer
    stages = [
        {'phase': 'planning', 'agent': team['pm'], 'manual': True},
        {'phase': 'implementation', 'agent': implementer, 'manual': True},
        {'phase': 'testing', 'agent': team['qa'], 'manual': True},
        {'phase': 'review', 'agent': reviewer, 'manual': True, 'cross_review': reviewer != implementer},
        {'phase': 'approval', 'agent': 'human', 'manual': True},
    ]
    data = {'task_id': task_id, 'mode': mode, 'role': role, 'risk': risk, 'stages': stages,
            'required_checks': ['unit_tests', 'security_checks'] + (['independent_review'] if risk == 'L3' else []),
            'execution': 'LOCKED', 'automatic_merge': False}
    checksum = digest(data)
    with c:
        c.execute('INSERT OR REPLACE INTO work_plans VALUES(?,?,?,?,?)', (task_id, canonical(data), checksum, risk, core.now()))
        audit(c, 'plan_created', task_id, {'checksum': checksum})
    return {**data, 'sha256': checksum}

def get_plan(c, task_id):
    ensure(c)
    row = c.execute('SELECT plan_json,plan_sha256 FROM work_plans WHERE task_id=?', (task_id,)).fetchone()
    if not row:
        raise ValueError('PLAN_NOT_FOUND')
    data = json.loads(row[0])
    if digest(data) != row[1]:
        raise ValueError('PLAN_TAMPERED')
    return {**data, 'sha256': row[1]}

def evidence(c, task_id, commit, tests_passed, security_passed, reviewer=None):
    ensure(c)
    if not isinstance(commit, str) or len(commit) not in (40, 64) or any(ch not in '0123456789abcdef' for ch in commit):
        raise ValueError('INVALID_COMMIT_HASH')
    if type(tests_passed) is not bool or type(security_passed) is not bool:
        raise ValueError('INVALID_CHECK_RESULT')
    if not tests_passed or not security_passed:
        raise ValueError('MANDATORY_CHECKS_NOT_PASSED')
    data = get_plan(c, task_id)
    row = c.execute('SELECT state FROM tasks WHERE id=?', (task_id,)).fetchone()
    if row[0] != 'WAITING_APPROVAL':
        raise ValueError('NOT_AWAITING_APPROVAL')
    if data['risk'] == 'L3' and (not reviewer or reviewer not in AGENTS):
        raise ValueError('INDEPENDENT_REVIEW_REQUIRED')
    snapshot = {'task_id': task_id, 'commit': commit, 'plan_sha256': data['sha256'],
                'tests_passed': True, 'security_passed': True, 'reviewer': reviewer, 'risk': data['risk']}
    request_id = uuid.uuid4().hex[:16]
    with c:
        c.execute('INSERT INTO approval_requests(id,task_id,evidence_json,evidence_sha256,status,created) VALUES(?,?,?,?,?,?)',
                  (request_id, task_id, canonical(snapshot), digest(snapshot), 'OPEN', core.now()))
        audit(c, 'approval_requested', request_id, snapshot)
    return {'request_id': request_id, 'status': 'OPEN', 'evidence': snapshot, 'sha256': digest(snapshot)}

def decide(c, request_id, decision, reason, current_commit):
    ensure(c)
    if decision not in ('approve', 'reject') or not isinstance(reason, str) or not reason.strip():
        raise ValueError('INVALID_DECISION')
    row = c.execute('SELECT task_id,evidence_json,evidence_sha256,status FROM approval_requests WHERE id=?', (request_id,)).fetchone()
    if not row:
        raise ValueError('APPROVAL_REQUEST_NOT_FOUND')
    task_id, raw, checksum, status = row
    if status != 'OPEN':
        raise ValueError('APPROVAL_ALREADY_DECIDED')
    snapshot = json.loads(raw)
    if digest(snapshot) != checksum:
        raise ValueError('EVIDENCE_TAMPERED')
    if current_commit != snapshot['commit']:
        raise ValueError('COMMIT_CHANGED_REVALIDATION_REQUIRED')
    if get_plan(c, task_id)['sha256'] != snapshot['plan_sha256']:
        raise ValueError('PLAN_CHANGED_REVALIDATION_REQUIRED')
    with c:
        updated = c.execute('UPDATE approval_requests SET status=?,decided=?,reason=? WHERE id=? AND status=?',
                            ('APPROVED' if decision == 'approve' else 'REJECTED', core.now(), reason, request_id, 'OPEN'))
        if updated.rowcount != 1:
            raise ValueError('APPROVAL_RACE_DETECTED')
        audit(c, 'approval_decided', request_id, {'decision': decision, 'reason': reason, 'sha256': checksum})
    return {'request_id': request_id, 'status': 'APPROVED' if decision == 'approve' else 'REJECTED', 'automatic_merge': False}

def overview(c):
    ensure(c)
    projects = [dict(zip(('id','name','mode'), row)) for row in c.execute('SELECT id,name,mode FROM projects ORDER BY created DESC')]
    counts = dict(c.execute('SELECT state,COUNT(*) FROM tasks GROUP BY state'))
    requests = [dict(zip(('id','task_id','status','created'), row)) for row in c.execute('SELECT id,task_id,status,created FROM approval_requests ORDER BY created DESC LIMIT 100')]
    return {'projects': projects, 'task_states': counts, 'approval_requests': requests,
            'engine': 'OFF', 'real_ai_execution': 'LOCKED', 'automatic_merge': False}
