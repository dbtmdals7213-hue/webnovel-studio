"""Audited, offline team meeting and independent cross-review coordination.

All submissions are untrusted text. No AI calls, shell, or Git changes occur here.
"""
import json
import sqlite3
import uuid
from . import core, orchestrator as o

ROUNDS = ('proposal', 'review', 'resolution')
VERDICTS = ('approve', 'changes_requested')

def ensure(c):
    o.ensure(c)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS collab_meetings (
        id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
        plan_sha256 TEXT NOT NULL, proposer TEXT NOT NULL, reviewer TEXT NOT NULL,
        state TEXT NOT NULL, created TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS collab_turns (
        id TEXT PRIMARY KEY, meeting_id TEXT NOT NULL REFERENCES collab_meetings(id),
        round TEXT NOT NULL, agent TEXT NOT NULL, verdict TEXT,
        content TEXT NOT NULL, content_sha256 TEXT NOT NULL,
        created TEXT NOT NULL, UNIQUE(meeting_id,round));
    """)
    c.commit()

def _meeting(c, meeting_id):
    row=c.execute('SELECT task_id,plan_sha256,proposer,reviewer,state FROM collab_meetings WHERE id=?',(meeting_id,)).fetchone()
    if row is None: raise ValueError('MEETING_NOT_FOUND')
    task_id, plan_hash, proposer, reviewer, state=row
    if o.get_plan(c,task_id)['sha256'] != plan_hash: raise ValueError('PLAN_CHANGED_RESTART_MEETING')
    return task_id,proposer,reviewer,state

def start(c,task_id):
    ensure(c)
    plan=o.get_plan(c,task_id)
    if c.execute("SELECT 1 FROM collab_meetings WHERE task_id=? AND state NOT IN ('ACCEPTED','REJECTED')",(task_id,)).fetchone():
        raise ValueError('ACTIVE_MEETING_EXISTS')
    stages={s['phase']:s for s in plan['stages']}
    proposer=stages['implementation']['agent']
    reviewer=stages['review']['agent']
    if plan['mode'] in ('dual','mixed') and proposer == reviewer:
        raise ValueError('INDEPENDENT_REVIEW_REQUIRED')
    mid=uuid.uuid4().hex
    with c:
        c.execute('INSERT INTO collab_meetings VALUES(?,?,?,?,?,?,?)',
                  (mid,task_id,plan['sha256'],proposer,reviewer,'AWAITING_PROPOSAL',core.now()))
        o.audit(c,'meeting_started',mid,{'task_id':task_id,'plan':plan['sha256'],'proposer':proposer,'reviewer':reviewer})
    return detail(c,mid)

def submit(c,meeting_id,round,agent,content,verdict=None):
    ensure(c)
    task_id,proposer,reviewer,state=_meeting(c,meeting_id)
    expected={
      'AWAITING_PROPOSAL':('proposal',proposer,None,'AWAITING_REVIEW'),
      'AWAITING_REVIEW':('review',reviewer,VERDICTS,'ACCEPTED'),
      'DISPUTED':('resolution',proposer,None,'AWAITING_REVIEW_AGAIN'),
      'AWAITING_REVIEW_AGAIN':('review',reviewer,VERDICTS,'ACCEPTED'),
    }
    if state not in expected: raise ValueError('MEETING_CLOSED')
    want,who,allowed,next_state=expected[state]
    if round != want or agent != who: raise ValueError('WRONG_TURN_OR_AGENT')
    if not isinstance(content,str) or not content.strip() or len(content.encode('utf-8'))>32000:
        raise ValueError('INVALID_MEETING_CONTENT')
    if (allowed is None and verdict is not None) or (allowed is not None and verdict not in allowed):
        raise ValueError('INVALID_REVIEW_VERDICT')
    if round=='review' and state=='AWAITING_REVIEW_AGAIN':
        # Keep the first review immutable; the second review is a distinct round.
        round='final_review'
    if verdict=='changes_requested':
        if state=='AWAITING_REVIEW_AGAIN': next_state='REJECTED'
        else: next_state='DISPUTED'
    record={'round':round,'agent':agent,'content':content,'verdict':verdict}
    with c:
        c.execute('INSERT INTO collab_turns VALUES(?,?,?,?,?,?,?,?)',
                  (uuid.uuid4().hex,meeting_id,round,agent,verdict,content,o.digest(record),core.now()))
        c.execute('UPDATE collab_meetings SET state=? WHERE id=?',(next_state,meeting_id))
        o.audit(c,'meeting_turn',meeting_id,{'round':round,'agent':agent,'digest':o.digest(record),'state':next_state})
    return detail(c,meeting_id)

def detail(c,meeting_id):
    ensure(c)
    task_id,proposer,reviewer,state=_meeting(c,meeting_id)
    turns=[]
    for round,agent,verdict,content,checksum in c.execute('SELECT round,agent,verdict,content,content_sha256 FROM collab_turns WHERE meeting_id=? ORDER BY rowid',(meeting_id,)):
        record={'round':round,'agent':agent,'content':content,'verdict':verdict}
        if o.digest(record)!=checksum: raise ValueError('MEETING_TURN_TAMPERED')
        turns.append(record)
    return {'meeting_id':meeting_id,'task_id':task_id,'proposer':proposer,'reviewer':reviewer,
            'state':state,'turns':turns,'automatic_merge':False,'live_ai_calls':False}

def decision_ready(c,meeting_id):
    result=detail(c,meeting_id)
    if result['state']!='ACCEPTED': raise ValueError('MEETING_NOT_ACCEPTED')
    if not result['turns'] or result['turns'][-1]['verdict']!='approve':
        raise ValueError('REVIEW_NOT_APPROVED')
    return {'task_id':result['task_id'],'meeting_id':meeting_id,'reviewer':result['reviewer'],
            'human_approval_required':True,'automatic_merge':False}
