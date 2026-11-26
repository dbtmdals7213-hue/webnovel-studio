"""Local-first review workflow. No AI/OS commands are run by this module."""
import hashlib
import json
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROLES = ('pm','frontend','backend','database','qa')
MODES = ('codex','claude','dual','mixed')
STATES = ('DRAFT','READY','RUNNING','REVIEW','WAITING_APPROVAL','PAUSED','FAILED','DONE','CANCELLED')
MAX_BYTES = 2_000_000

def now(): return datetime.now(timezone.utc).isoformat()
def identifier(value):
    if not isinstance(value,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',value): raise ValueError('INVALID_IDENTIFIER')
    return value

def init(db):
    db=Path(db); db.parent.mkdir(parents=True,exist_ok=True)
    conn=sqlite3.connect(db)
    conn.execute('PRAGMA foreign_keys=ON')
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, name TEXT NOT NULL, mode TEXT NOT NULL, created TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), title TEXT NOT NULL, role TEXT NOT NULL, state TEXT NOT NULL, created TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS submissions(id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id), agent TEXT NOT NULL, kind TEXT NOT NULL, content TEXT NOT NULL, digest TEXT NOT NULL, created TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS decisions(id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id), decision TEXT NOT NULL, reason TEXT NOT NULL, created TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, subject TEXT NOT NULL, detail TEXT NOT NULL, created TEXT NOT NULL);
    ''')
    conn.commit();return conn

def event(c,kind,subject,detail): c.execute('INSERT INTO events(kind,subject,detail,created) VALUES(?,?,?,?)',(kind,subject,detail,now()))
def project(c,name,mode):
    if mode not in MODES: raise ValueError('INVALID_MODE')
    pid=uuid.uuid4().hex[:16]
    with c:
        c.execute('INSERT INTO projects VALUES(?,?,?,?)',(pid,name,mode,now()));event(c,'project',pid,mode)
    return pid

def task(c,pid,title,role):
    if role not in ROLES: raise ValueError('INVALID_ROLE')
    if not c.execute('SELECT 1 FROM projects WHERE id=?',(pid,)).fetchone(): raise ValueError('PROJECT_NOT_FOUND')
    tid=uuid.uuid4().hex[:16]
    with c:
        c.execute('INSERT INTO tasks VALUES(?,?,?,?,?,?)',(tid,pid,title,role,'DRAFT',now()));event(c,'task',tid,title)
    return tid

def transition(c,tid,state):
    allowed={'DRAFT':{'READY','CANCELLED'},'READY':{'RUNNING','CANCELLED'},'RUNNING':{'REVIEW','PAUSED','FAILED'},'PAUSED':{'RUNNING','CANCELLED'},'REVIEW':{'WAITING_APPROVAL','RUNNING','FAILED'},'WAITING_APPROVAL':{'DONE','RUNNING','CANCELLED'},'FAILED':{'READY','CANCELLED'},'DONE':set(),'CANCELLED':set()}
    row=c.execute('SELECT state FROM tasks WHERE id=?',(tid,)).fetchone()
    if not row: raise ValueError('TASK_NOT_FOUND')
    if state not in allowed[row[0]]: raise ValueError('INVALID_TRANSITION')
    if state=='DONE' and not c.execute("SELECT 1 FROM decisions WHERE task_id=? AND decision='approve'",(tid,)).fetchone(): raise ValueError('APPROVAL_REQUIRED')
    with c:
        c.execute('UPDATE tasks SET state=? WHERE id=?',(state,tid));event(c,'state',tid,row[0]+' -> '+state)

def submit(c,tid,agent,kind,content):
    if agent not in ('codex','claude'): raise ValueError('INVALID_AGENT')
    if kind not in ('implementation','review','test'): raise ValueError('INVALID_SUBMISSION_KIND')
    if len(content.encode())>MAX_BYTES: raise ValueError('SUBMISSION_TOO_LARGE')
    row=c.execute('SELECT p.mode,t.state FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?',(tid,)).fetchone()
    if not row: raise ValueError('TASK_NOT_FOUND')
    mode,state=row
    if mode in ('codex','claude') and agent!=mode: raise ValueError('AGENT_NOT_IN_MODE')
    if state not in ('RUNNING','REVIEW'): raise ValueError('TASK_NOT_ACTIVE')
    sid=uuid.uuid4().hex[:16];digest=hashlib.sha256(content.encode()).hexdigest()
    with c:
        c.execute('INSERT INTO submissions VALUES(?,?,?,?,?,?,?)',(sid,tid,agent,kind,content,digest,now()));event(c,'submission',tid,agent+':'+kind+':'+digest)
    return sid

def approve(c,tid,decision,reason):
    if decision not in ('approve','reject','skip-cross-review'): raise ValueError('INVALID_DECISION')
    row=c.execute('SELECT t.state,p.mode FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?',(tid,)).fetchone()
    if not row or row[0]!='WAITING_APPROVAL': raise ValueError('NOT_AWAITING_APPROVAL')
    if not reason.strip(): raise ValueError('REASON_REQUIRED')
    submissions=c.execute('SELECT agent,kind FROM submissions WHERE task_id=?',(tid,)).fetchall()
    implementations={a for a,k in submissions if k=='implementation'}
    reviews={a for a,k in submissions if k=='review'}
    if decision=='approve':
        if not implementations: raise ValueError('IMPLEMENTATION_REQUIRED')
        if row[1] in ('dual','mixed') and not any(a not in implementations for a in reviews):
            skipped=c.execute("SELECT 1 FROM decisions WHERE task_id=? AND decision='skip-cross-review'",(tid,)).fetchone()
            if not skipped: raise ValueError('CROSS_REVIEW_REQUIRED_OR_EXPLICIT_SKIP')
    with c:
        did=uuid.uuid4().hex[:16]
        c.execute('INSERT INTO decisions VALUES(?,?,?,?,?)',(did,tid,decision,reason,now()));event(c,'decision',tid,decision+':'+reason)
    return did

def report(c,tid):
    row=c.execute('SELECT t.id,t.title,t.role,t.state,p.mode FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?',(tid,)).fetchone()
    if not row: raise ValueError('TASK_NOT_FOUND')
    submissions=c.execute('SELECT id,agent,kind,digest,created FROM submissions WHERE task_id=? ORDER BY created',(tid,)).fetchall()
    decisions=c.execute('SELECT decision,reason,created FROM decisions WHERE task_id=? ORDER BY created',(tid,)).fetchall()
    return {'task':dict(zip(('id','title','role','state','mode'),row)), 'submissions':[dict(zip(('id','agent','kind','sha256','created'),s)) for s in submissions], 'decisions':[dict(zip(('decision','reason','created'),d)) for d in decisions]}
