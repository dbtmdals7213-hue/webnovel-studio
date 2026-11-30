"""v0.50 human-gated revision lifecycle; no implicit AI invocation or file execution."""
import re
from . import feedback_loop, review_room, workflow, revision_compare

class RevisionCycleError(ValueError):
    pass

def _source_guard(eng, base, revision_id):
    if not isinstance(revision_id,str) or not re.fullmatch(r'[0-9a-f]{32}',revision_id):
        raise RevisionCycleError('INVALID_REVISION_ID')
    feedback_loop.ensure(eng.conn)
    row=eng.conn.execute("""SELECT source_workflow_id,source_evidence_sha256,feedback_sha256
        FROM studio_feedback_revisions WHERE revision_workflow_id=?""",(revision_id,)).fetchone()
    if not row: raise RevisionCycleError('REVISION_NOT_FOUND')
    source_id,source_hash,feedback_hash=row
    import hashlib
    revision=workflow.get(eng,revision_id)
    if hashlib.sha256(revision['goal'].encode('utf-8')).hexdigest()!=feedback_hash:
        raise RevisionCycleError('REVISION_FEEDBACK_CHANGED')
    try:
        snap=review_room.snapshot(eng,base,source_id)
    except (ValueError,OSError,RuntimeError) as exc:
        raise RevisionCycleError('SOURCE_VERIFICATION_FAILED') from exc
    if not snap['static_review']['passed'] or review_room.evidence_hash(snap)!=source_hash:
        raise RevisionCycleError('SOURCE_EVIDENCE_CHANGED')
    return revision

def advance(eng,base,revision_id,confirmation):
    """Only queue the next stage after explicit human NEXT; no model execution."""
    if confirmation!='NEXT': raise RevisionCycleError('NEXT_CONFIRMATION_REQUIRED')
    revision=_source_guard(eng,base,revision_id)
    if revision['state']=='COMPLETE': raise RevisionCycleError('REVISION_ALREADY_COMPLETE')
    return workflow.advance(eng,revision_id)

def status(eng,base,revision_id):
    """Read-only status; distinguish queued, completed, and review-ready."""
    data=revision_compare.compare(eng,base,revision_id)
    revision=workflow.get(eng,revision_id)
    stage=revision['stage']
    jobs=[j for j in revision['jobs'] if j[0]==stage]
    ready=revision['state']=='READY' or (revision['state']=='WAITING' and bool(jobs) and all(j[3]=='SUCCEEDED' and j[4] for j in jobs))
    opinions=[]
    if revision['state']=='COMPLETE':
        opinions=[j[1] for j in revision['jobs'] if j[0]==4 and j[3]=='SUCCEEDED' and j[4]]
    required={'codex','claude'} if revision['roles']['review']=='both' else {revision['roles']['review']}
    cross_review=revision['state']=='COMPLETE' and required.issubset(set(opinions))
    checks=data['checks']
    blocked=[]
    if not checks['feedback_sha256']:
        blocked.append('수정 요청 내용이 변경되었습니다. 수정 전후 비교에서 확인하세요.')
    if not checks['source_evidence_sha256']:
        blocked.append('원본 증거 검증에 실패했습니다. 수정 전후 비교에서 확인하세요.')
    if revision['state']=='COMPLETE':
        blocked.append('모든 단계가 완료되었습니다. 검토 결과와 관리자 판단을 확인하세요.')
    elif not ready:
        if revision['state']=='WAITING':
            if not jobs:
                blocked.append('현재 단계에 연결된 작업이 없습니다. 작업 연결 상태를 확인하세요.')
            for job in jobs:
                if job[3]!='SUCCEEDED':
                    blocked.append(f'{job[1]} 작업 상태: {job[3]}. AI 작업 대기열에서 확인하세요.')
                elif not job[4]:
                    blocked.append(f'{job[1]} 작업 결과가 비어 있습니다. 작업 결과를 확인하세요.')
        else:
            blocked.append(f'현재 상태({revision["state"]})에서는 다음 단계를 등록할 수 없습니다.')
    next_label=(workflow.LABELS[workflow.STAGES[stage]] if revision['state']=='READY'
                else workflow.LABELS[workflow.STAGES[stage+1]] if stage+1<len(workflow.STAGES)
                else '협업 완료 확정')
    return {'revision_id':revision_id,'state':revision['state'],
            'advance_blockers':blocked, 'next_stage_label':next_label,
            'stage':workflow.STAGES[stage], 'stage_label':workflow.LABELS[workflow.STAGES[stage]],
            'can_advance':bool(ready and revision['state']!='COMPLETE' and
                checks['feedback_sha256'] and checks['source_evidence_sha256']),
            'can_stage':bool(checks['feedback_sha256'] and checks['source_evidence_sha256'] and
                any(j[0]==2 and j[3]=='SUCCEEDED' and j[4] for j in revision['jobs'])),
            'cross_review_complete':bool(cross_review),
            'ready_for_human_decision':bool(data['revision_ready_for_review'] and cross_review),
            'checks':checks,'ai_code_executed':False,'auto_approved':False}

def decide(eng,base,revision_id,decision,confirmation,reason):
    """Revision decisions require complete verified cross-review when approving."""
    _source_guard(eng,base,revision_id)
    if decision=='APPROVE' and not status(eng,base,revision_id)['ready_for_human_decision']:
        raise RevisionCycleError('REVISION_NOT_READY_FOR_APPROVAL')
    return review_room.decide(eng,base,revision_id,decision,confirmation,reason)
