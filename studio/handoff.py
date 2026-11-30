"""Offline, integrity-checked AI result handoff. No AI calls or Git mutations."""
import hashlib
import json
import uuid
from pathlib import Path
from . import core, orchestrator as o

KINDS = ('implementation', 'test', 'review')
MAX_RESULT_BYTES = 256_000

def ensure(c):
    o.ensure(c)
    c.execute("""CREATE TABLE IF NOT EXISTS handoff_requests(
        id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id), agent TEXT NOT NULL,
        kind TEXT NOT NULL, commit_hash TEXT NOT NULL, plan_hash TEXT NOT NULL,
        prompt_sha256 TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS handoff_results(
        request_id TEXT PRIMARY KEY REFERENCES handoff_requests(id), content_sha256 TEXT NOT NULL,
        submission_id TEXT NOT NULL, imported TEXT NOT NULL)""")
    c.commit()

def _sha(data):
    return hashlib.sha256(data).hexdigest()

def _commit(value):
    if not isinstance(value, str) or len(value) not in (40,64) or any(ch not in '0123456789abcdef' for ch in value):
        raise ValueError('INVALID_COMMIT_HASH')
    return value

def _agent(c, task_id, kind):
    row = c.execute('SELECT t.role,p.id,p.mode,t.state FROM tasks t JOIN projects p ON t.project_id=p.id WHERE t.id=?',(task_id,)).fetchone()
    if not row: raise ValueError('TASK_NOT_FOUND')
    role,pid,mode,state=row
    if state not in ('RUNNING','REVIEW'): raise ValueError('TASK_NOT_ACTIVE')
    team=o.team_for(c,pid)['assignments']
    implementer=team[role]
    if kind=='implementation': return implementer
    if kind=='test': return team['qa']
    return ('claude' if implementer=='codex' else 'codex') if mode in ('dual','mixed') else implementer

def prepare(c, task_id, kind, commit, prompt):
    ensure(c)
    if kind not in KINDS: raise ValueError('INVALID_HANDOFF_KIND')
    _commit(commit)
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt.encode('utf-8'))>32000: raise ValueError('INVALID_HANDOFF_PROMPT')
    plan=o.get_plan(c,task_id)
    agent=_agent(c,task_id,kind)
    if kind=='review' and c.execute('SELECT state FROM tasks WHERE id=?',(task_id,)).fetchone()[0]!='REVIEW':
        raise ValueError('REVIEW_STATE_REQUIRED')
    request_id=uuid.uuid4().hex[:16]
    prompt_hash=_sha(prompt.encode('utf-8'))
    with c:
        c.execute('INSERT INTO handoff_requests VALUES(?,?,?,?,?,?,?,?,?)',
            (request_id,task_id,agent,kind,commit,plan['sha256'],prompt_hash,'OPEN',core.now()))
        o.audit(c,'handoff_prepared',request_id,{'task':task_id,'agent':agent,'kind':kind,'commit':commit,'prompt_hash':prompt_hash})
    return {'request_id':request_id,'task_id':task_id,'agent':agent,'kind':kind,
            'commit':commit,'plan_sha256':plan['sha256'],'prompt_sha256':prompt_hash,
            'prompt':prompt,'execution':'MANUAL_EXTERNAL_ONLY','auth_mounted':False,
            'instructions':'Run the prompt separately in the chosen CLI; save only its answer as a UTF-8 text file. No automated AI call occurs.'}

def import_result(c,request_id,commit,path):
    ensure(c)
    _commit(commit)
    row=c.execute('SELECT task_id,agent,kind,commit_hash,plan_hash,status FROM handoff_requests WHERE id=?',(request_id,)).fetchone()
    if not row: raise ValueError('HANDOFF_NOT_FOUND')
    task_id,agent,kind,expected,plan_hash,status=row
    if status!='OPEN': raise ValueError('HANDOFF_ALREADY_USED')
    if commit!=expected: raise ValueError('COMMIT_CHANGED_REVALIDATION_REQUIRED')
    if o.get_plan(c,task_id)['sha256']!=plan_hash: raise ValueError('PLAN_CHANGED_REVALIDATION_REQUIRED')
    if _agent(c,task_id,kind)!=agent: raise ValueError('TEAM_CHANGED_REVALIDATION_REQUIRED')
    p=Path(path).expanduser()
    if p.is_symlink() or not p.is_file() or p.stat().st_size>MAX_RESULT_BYTES: raise ValueError('INVALID_RESULT_FILE')
    raw=p.read_bytes()
    if not raw or b'\x00' in raw: raise ValueError('INVALID_RESULT_FILE')
    try: content=raw.decode('utf-8')
    except UnicodeDecodeError as exc: raise ValueError('RESULT_NOT_UTF8') from exc
    if not content.strip(): raise ValueError('EMPTY_RESULT')
    # Submission and handoff state share a single transaction: a failed import cannot consume the request.
    with c:
        sid=core.submit(c,task_id,agent,kind,content)
        updated=c.execute('UPDATE handoff_requests SET status=? WHERE id=? AND status=?',('IMPORTED',request_id,'OPEN'))
        if updated.rowcount!=1: raise ValueError('HANDOFF_ALREADY_USED')
        c.execute('INSERT INTO handoff_results VALUES(?,?,?,?)',(request_id,_sha(raw),sid,core.now()))
        o.audit(c,'handoff_imported',request_id,{'submission_id':sid,'sha256':_sha(raw)})
    return {'status':'IMPORTED','request_id':request_id,'submission_id':sid,'agent':agent,'kind':kind,'sha256':_sha(raw)}

def status(c,task_id):
    ensure(c)
    o.get_plan(c,task_id)
    rows=c.execute('SELECT id,agent,kind,status,commit_hash FROM handoff_requests WHERE task_id=? ORDER BY created,id',(task_id,)).fetchall()
    return {'task_id':task_id,'handoffs':[dict(zip(('id','agent','kind','status','commit'),r)) for r in rows],
            'real_execution_enabled':False,'automatic_merge':False}
