"""CLI: explicit human-led handoffs, never executes untrusted agent commands."""
import argparse
import json
import os
import sys
from pathlib import Path
from . import core
from . import agent_adapter, sandbox, offline_agents, orchestrator, handoff, patch_review, staging

def main(argv=None):
    p=argparse.ArgumentParser(description='AI Studio local workflow / review room')
    p.add_argument('--db',default=os.environ.get('AI_STUDIO_DB',str(Path.home()/'.local/share/ai-studio/studio.sqlite3')))
    sub=p.add_subparsers(dest='cmd',required=True)
    a=sub.add_parser('project');a.add_argument('name');a.add_argument('--mode',choices=core.MODES,required=True)
    a=sub.add_parser('task');a.add_argument('project_id');a.add_argument('title');a.add_argument('--role',choices=core.ROLES,required=True)
    a=sub.add_parser('state');a.add_argument('task_id');a.add_argument('state',choices=core.STATES)
    a=sub.add_parser('submit');a.add_argument('task_id');a.add_argument('--agent',choices=('codex','claude'),required=True);a.add_argument('--kind',choices=('implementation','review','test'),required=True);a.add_argument('--file',required=True)
    a=sub.add_parser('decision');a.add_argument('task_id');a.add_argument('--value',choices=('approve','reject','skip-cross-review'),required=True);a.add_argument('--reason',required=True)
    a=sub.add_parser('report');a.add_argument('task_id')
    a=sub.add_parser('room');a.add_argument('task_id')
    a=sub.add_parser('list');a.add_argument('--project')
    a=sub.add_parser('team');a.add_argument('project_id');a.add_argument('--assign',action='append',default=[],help='role=codex or role=claude')
    a=sub.add_parser('team-show');a.add_argument('project_id')
    a=sub.add_parser('plan');a.add_argument('task_id');a.add_argument('--risk',choices=orchestrator.RISK,default='L2')
    a=sub.add_parser('plan-show');a.add_argument('task_id')
    a=sub.add_parser('approval-request');a.add_argument('task_id');a.add_argument('--commit',required=True);a.add_argument('--tests-pass',action='store_true');a.add_argument('--security-pass',action='store_true');a.add_argument('--reviewer',choices=('codex','claude'))
    a=sub.add_parser('approval-decide');a.add_argument('request_id');a.add_argument('--value',choices=('approve','reject'),required=True);a.add_argument('--reason',required=True);a.add_argument('--commit',required=True)
    a=sub.add_parser('handoff-prepare');a.add_argument('task_id');a.add_argument('--kind',choices=handoff.KINDS,required=True);a.add_argument('--commit',required=True);a.add_argument('--prompt-file',required=True)
    a=sub.add_parser('handoff-import');a.add_argument('request_id');a.add_argument('--commit',required=True);a.add_argument('--result-file',required=True)
    a=sub.add_parser('handoff-status');a.add_argument('task_id')
    a=sub.add_parser('patch-check');a.add_argument('--workspace',required=True);a.add_argument('--patch-file',required=True)
    a=sub.add_parser('patch-rehearse');a.add_argument('--workspace',required=True);a.add_argument('--patch-file',required=True)
    sub.add_parser('overview')
    sub.add_parser('audit-verify')
    sub.add_parser('sandbox-check')
    sub.add_parser('agent-preflight')
    a=sub.add_parser('agent-run');a.add_argument('task_id');a.add_argument('--agent',choices=('codex','claude'),required=True);a.add_argument('--kind',choices=('implementation','review','test'),required=True);a.add_argument('--workspace',required=True);a.add_argument('--prompt-file',required=True);a.add_argument('--execute',action='store_true');a.add_argument('--timeout',type=int,default=120)
    args=p.parse_args(argv)
    try:
        c=core.init(args.db)
        if args.cmd=='project': out={'project_id':core.project(c,args.name,args.mode)}
        elif args.cmd=='task': out={'task_id':core.task(c,args.project_id,args.title,args.role)}
        elif args.cmd=='state': core.transition(c,args.task_id,args.state);out={'state':args.state}
        elif args.cmd=='submit':
            f=Path(args.file)
            if not f.is_file() or f.is_symlink() or f.stat().st_size>core.MAX_BYTES: raise ValueError('INVALID_SUBMISSION_FILE')
            out={'submission_id':core.submit(c,args.task_id,args.agent,args.kind,f.read_text(encoding='utf-8'))}
        elif args.cmd=='decision': out={'decision_id':core.approve(c,args.task_id,args.value,args.reason)}
        elif args.cmd=='team':
            assigns={}
            for value in args.assign:
                if value.count('=') != 1: raise ValueError('INVALID_ASSIGNMENT_FORMAT')
                role,agent=value.split('=',1)
                if role in assigns: raise ValueError('DUPLICATE_ASSIGNMENT')
                assigns[role]=agent
            out=orchestrator.configure_team(c,args.project_id,assigns)
        elif args.cmd=='team-show': out=orchestrator.team_for(c,args.project_id)
        elif args.cmd=='plan': out=orchestrator.plan(c,args.task_id,args.risk)
        elif args.cmd=='plan-show': out=orchestrator.get_plan(c,args.task_id)
        elif args.cmd=='approval-request': out=orchestrator.evidence(c,args.task_id,args.commit,args.tests_pass,args.security_pass,args.reviewer)
        elif args.cmd=='approval-decide': out=orchestrator.decide(c,args.request_id,args.value,args.reason,args.commit)
        elif args.cmd=='handoff-prepare': out=handoff.prepare(c,args.task_id,args.kind,args.commit,agent_adapter.read_prompt(args.prompt_file))
        elif args.cmd=='handoff-import': out=handoff.import_result(c,args.request_id,args.commit,args.result_file)
        elif args.cmd=='handoff-status': out=handoff.status(c,args.task_id)
        elif args.cmd=='patch-check': out=patch_review.inspect(args.workspace,args.patch_file)
        elif args.cmd=='patch-rehearse': out=staging.rehearse(args.workspace,args.patch_file)
        elif args.cmd=='overview': out=orchestrator.overview(c)
        elif args.cmd=='audit-verify': out=orchestrator.verify_audit(c)
        elif args.cmd=='sandbox-check': out=sandbox.smoke_probe()
        elif args.cmd=='agent-preflight': out=offline_agents.probe_all()
        elif args.cmd=='agent-run': out=agent_adapter.run(c,args.task_id,args.agent,args.kind,args.workspace,args.prompt_file,execute=args.execute,timeout=args.timeout)
        elif args.cmd in ('report','room'):
            out=core.report(c,args.task_id)
            if args.cmd=='room':
                out['review_room']={'cross_review_submitted':any(s['kind']=='review' for s in out['submissions']),'human_approval_required':True,'automated_merge':False}
        else:
            rows=c.execute('SELECT id,project_id,title,role,state FROM tasks WHERE (? IS NULL OR project_id=?) ORDER BY created',(args.project,args.project)).fetchall()
            out={'tasks':[dict(zip(('id','project_id','title','role','state'),r)) for r in rows]}
        print(json.dumps(out,ensure_ascii=False,indent=2));return 0
    except (ValueError,OSError,UnicodeError) as exc:
        print('ERROR:',str(exc),file=sys.stderr);return 2
if __name__=='__main__': sys.exit(main())
