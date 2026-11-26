# v0.49: read-only comparison; never runs models or generated code.
import hashlib
import re
from . import feedback_loop, review_room, workflow

class ComparisonError(ValueError):
    pass


def _digest(text):
    return hashlib.sha256((text or '').encode('utf-8')).hexdigest()


def _stage_rows(wf):
    rows=[]
    for stage in workflow.STAGES:
        jobs=[{'agent':agent,'state':state,'job_id':jid,
               'result_sha256':_digest(result), 'result_chars':len(result or ''),
               'preview':(result or '')[:1600]}
              for n,agent,jid,state,result in wf['jobs'] if n==workflow.STAGES.index(stage)]
        rows.append({'stage':stage,'label':workflow.LABELS[stage],
                     'assigned':wf['roles'].get(stage,'unknown'),'jobs':jobs})
    return rows


def list_pairs(eng, limit=100):
    feedback_loop.ensure(eng.conn)
    limit=max(1,min(int(limit),100))
    rows=eng.conn.execute('''SELECT source_workflow_id,revision_workflow_id,source_decision_id,
          source_evidence_sha256,feedback_sha256,created_at
          FROM studio_feedback_revisions ORDER BY created_at DESC,id DESC LIMIT ?''',(limit,)).fetchall()
    keys=('source_workflow_id','revision_workflow_id','source_decision_id',
          'source_evidence_sha256','feedback_sha256','created_at')
    return [dict(zip(keys,row)) for row in rows]


def compare(eng, base, revision_id):
    if not isinstance(revision_id,str) or not re.fullmatch('[0-9a-f]{32}',revision_id):
        raise ComparisonError('INVALID_REVISION_ID')
    feedback_loop.ensure(eng.conn)
    review_room.ensure(eng.conn)
    row=eng.conn.execute('''SELECT source_workflow_id,source_decision_id,
        source_evidence_sha256,feedback_sha256 FROM studio_feedback_revisions
        WHERE revision_workflow_id=?''',(revision_id,)).fetchone()
    if not row: raise ComparisonError('REVISION_NOT_FOUND')
    source_id,decision_id,source_hash,feedback_hash=row
    source=workflow.get(eng,source_id)
    revision=workflow.get(eng,revision_id)
    decision=eng.conn.execute('''SELECT decision,reason,evidence_sha256
        FROM studio_review_decisions WHERE id=? AND workflow_id=?''',
        (decision_id,source_id)).fetchone()
    if not decision or decision[0]!='REJECT' or decision[2]!=source_hash:
        raise ComparisonError('SOURCE_DECISION_MISMATCH')
    # The revision's goal is the original feedback payload. Detect tampering.
    feedback_ok=_digest(revision['goal'])==feedback_hash
    source_snapshot=None
    source_current=None
    try:
        source_snapshot=review_room.snapshot(eng,base,source_id)
        source_current=review_room.evidence_hash(source_snapshot)==source_hash
    except (ValueError,OSError,RuntimeError):
        source_current=False
    revision_snapshot=None
    revision_verified=False
    if revision['state']=='COMPLETE':
        try:
            revision_snapshot=review_room.snapshot(eng,base,revision_id)
            revision_verified=bool(revision_snapshot['static_review']['passed'])
        except (ValueError,OSError,RuntimeError):
            pass
    return {
        'source_id':source_id,'revision_id':revision_id,
        'source':{'state':source['state'],'goal':source['goal'][:2000],
                  'stages':_stage_rows(source), 'decisions':review_room.history(eng.conn,source_id)},
        'revision':{'state':revision['state'],'goal':revision['goal'][:2000],
                    'stages':_stage_rows(revision), 'decisions':review_room.history(eng.conn,revision_id)},
        'source_decision':{'id':decision_id,'decision':decision[0],'reason':decision[1]},
        'checks':{'feedback_sha256':feedback_ok,'source_evidence_sha256':source_current,
                  'revision_static_review':revision_verified},
        'revision_ready_for_review':bool(feedback_ok and source_current and revision_verified
                                         and revision['state']=='COMPLETE'),
        'source_reports':source_snapshot['reports'] if source_snapshot else [],
        'revision_reports':revision_snapshot['reports'] if revision_snapshot else [],
        'ai_code_executed':False,'automatically_approved':False,
    }
