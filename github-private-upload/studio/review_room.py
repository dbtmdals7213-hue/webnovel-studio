"""v0.46: human-reviewed, append-only cross-agent review room.

AI output is untrusted display data. No model execution or file mutation.
"""
import hashlib
import json
import re
import time
import uuid
from pathlib import Path
from . import review_center, workflow

class ReviewRoomError(ValueError):
    pass


def ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS studio_review_decisions (
      id TEXT PRIMARY KEY, workflow_id TEXT NOT NULL, decision TEXT NOT NULL,
      reason TEXT NOT NULL, evidence_sha256 TEXT NOT NULL,
      created_at REAL NOT NULL)""")


def snapshot(eng, base, wid):
    if not isinstance(wid, str) or not re.fullmatch(r'[0-9a-f]{32}', wid):
        raise ReviewRoomError('INVALID_WORKFLOW_ID')
    wf = workflow.get(eng, wid)
    if wf['state'] != 'COMPLETE':
        raise ReviewRoomError('WORKFLOW_NOT_COMPLETE')
    # Review stage (4) is the authoritative source of workflow review opinions.
    opinions = []
    for stage, agent, jid, state, result in wf['jobs']:
        if stage == 4:
            opinions.append({'agent':agent, 'job_id':jid, 'state':state,
                             'text': (result or '')[:12000]})
    static = review_center.review_approved(base, wid)
    report_list = review_center.reports(base, wid, limit=30)
    reports = [{'file':entry['file'], 'kind':entry['report'].get('kind','unknown'),
                'passed':entry['report']['passed']} for entry in report_list]
    return {'workflow_id':wid, 'opinions':opinions,
            'static_review':static, 'reports':reports,
            'ai_code_executed':False}


def evidence_hash(snap):
    # Exclude report list (new diagnostics should not invalidate an existing decision).
    data = {'workflow_id':snap['workflow_id'], 'opinions':snap['opinions'],
            'static_review':snap['static_review']}
    return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False,
                                     separators=(',',':')).encode('utf-8')).hexdigest()


def decide(eng, base, wid, decision, confirmation, reason):
    if decision not in ('APPROVE','REJECT') or confirmation != decision:
        raise ReviewRoomError('DECISION_CONFIRMATION_REQUIRED')
    if not isinstance(reason,str) or not 5 <= len(reason.strip()) <= 500:
        raise ReviewRoomError('REASON_LENGTH_INVALID')
    snap = snapshot(eng,base,wid)
    if decision == 'APPROVE':
        # All approval entry points enforce the same review-role policy for revisions.
        from . import feedback_loop
        feedback_loop.ensure(eng.conn)
        revision_row=eng.conn.execute(
            'SELECT 1 FROM studio_feedback_revisions WHERE revision_workflow_id=?',(wid,)).fetchone()
        if revision_row:
            # Source evidence and revision feedback must remain intact at approval.
            from . import revision_cycle
            revision_cycle._source_guard(eng,base,wid)
            wf=workflow.get(eng,wid)
            required={'codex','claude'} if wf['roles']['review']=='both' else {wf['roles']['review']}
            present={o['agent'] for o in snap['opinions'] if o['state']=='SUCCEEDED' and o['text'].strip()}
            if not required.issubset(present):
                raise ReviewRoomError('REVISION_CROSS_REVIEW_INCOMPLETE')
    if decision == 'APPROVE':
        if not snap['static_review']['passed']:
            raise ReviewRoomError('STATIC_REVIEW_FAILED')
        if not snap['opinions'] or any(x['state']!='SUCCEEDED' or not x['text'].strip()
                                       for x in snap['opinions']):
            raise ReviewRoomError('REVIEW_OPINIONS_INCOMPLETE')
    ensure(eng.conn)
    record = {'id':uuid.uuid4().hex, 'workflow_id':wid, 'decision':decision,
              'reason':reason.strip(), 'evidence_sha256':evidence_hash(snap),
              'created_at':time.time()}
    eng.conn.execute("""INSERT INTO studio_review_decisions
        (id,workflow_id,decision,reason,evidence_sha256,created_at)
        VALUES (:id,:workflow_id,:decision,:reason,:evidence_sha256,:created_at)""",record)
    return record


def history(conn,wid,limit=20):
    ensure(conn)
    rows=conn.execute("""SELECT id,decision,reason,evidence_sha256,created_at
      FROM studio_review_decisions WHERE workflow_id=? ORDER BY created_at DESC,id DESC
      LIMIT ?""",(wid,min(max(int(limit),1),100))).fetchall()
    return [dict(zip(('id','decision','reason','evidence_sha256','created_at'),r)) for r in rows]
