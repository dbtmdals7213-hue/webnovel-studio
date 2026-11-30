"""CLI for the bounded execution engine. Only --offline enables simulated runs."""
import argparse
import json
import sys
from .engine import Engine, EngineError, OfflineTransport
from .live_runner import LiveRunner

def main(argv=None):
    parser=argparse.ArgumentParser(description='AI Studio engine module')
    parser.add_argument('--db',required=True)
    sub=parser.add_subparsers(dest='command',required=True)
    submit=sub.add_parser('submit')
    submit.add_argument('--agent',choices=('codex','claude'),required=True)
    submit.add_argument('--kind',choices=('implementation','review','test'),required=True)
    submit.add_argument('--prompt-file',required=True)
    submit.add_argument('--timeout',type=int,default=120)
    submit.add_argument('--max-attempts',type=int,default=1)
    run=sub.add_parser('run')
    run.add_argument('--offline',action='store_true',help='Explicit simulation only; never calls AI')
    run.add_argument('--live',action='store_true',help='Run real host CLI; explicit approval required')
    run.add_argument('--confirm-live',action='store_true',help='Authorize exactly one model request')
    run.add_argument('--limit',type=int,default=100)
    status=sub.add_parser('status');status.add_argument('job_id')
    events=sub.add_parser('events');events.add_argument('job_id')
    cancel=sub.add_parser('cancel');cancel.add_argument('job_id')
    args=parser.parse_args(argv)
    try:
        if args.command=='run' and args.offline and args.live: raise EngineError('CONFLICTING_EXECUTION_MODES')
        if args.command=='run' and args.live and not args.confirm_live: raise EngineError('LIVE_EXECUTION_NOT_APPROVED')
        if args.command=='run' and args.confirm_live and not args.live: raise EngineError('LIVE_EXECUTION_NOT_APPROVED')
        transport=(OfflineTransport() if args.command=='run' and args.offline else
                   LiveRunner(enabled=True) if args.command=='run' and args.live and args.confirm_live else None)
        with_engine=Engine(args.db, transport)
        try:
            if args.command=='submit':
                from pathlib import Path
                p=Path(args.prompt_file)
                if p.is_symlink() or not p.is_file() or p.stat().st_size>32000: raise EngineError('INVALID_PROMPT_FILE')
                result={'job_id':with_engine.submit(args.agent,args.kind,p.read_text(encoding='utf-8'),timeout=args.timeout,max_attempts=args.max_attempts)}
            elif args.command=='run':
                if args.live and args.limit!=1: raise EngineError('LIVE_LIMIT_MUST_BE_ONE')
                result={'jobs':with_engine.run_until_idle(limit=args.limit),
                        'mode':'LIVE' if args.live else 'OFFLINE' if args.offline else 'LOCKED'}
            elif args.command=='status': result=with_engine.status(args.job_id)
            elif args.command=='events': result={'events':with_engine.events(args.job_id)}
            else: result=with_engine.cancel(args.job_id)
            print(json.dumps(result,ensure_ascii=False,indent=2));return 0
        finally: with_engine.close()
    except (EngineError,OSError,UnicodeError) as exc:
        print('ERROR:',str(exc),file=sys.stderr);return 2
if __name__=='__main__': sys.exit(main())
