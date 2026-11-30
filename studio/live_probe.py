"""Manual one-shot host CLI test. Requires affirmative consent for each call."""
import argparse
import sys
from .live_runner import LiveRunner
from .engine import EngineError

def main(argv=None):
    p=argparse.ArgumentParser()
    p.add_argument('--agent',choices=('codex','claude'),required=True)
    p.add_argument('--confirm-live',action='store_true',help='Explicitly authorize ONE real model request')
    p.add_argument('--timeout',type=int,default=120)
    args=p.parse_args(argv)
    if not args.confirm_live:
        print('LIVE_EXECUTION_NOT_APPROVED',file=sys.stderr)
        return 2
    prompt='Reply with exactly AI_STUDIO_LIVE_OK and no other text. Do not use tools.'
    try:
        out=LiveRunner(enabled=True).execute(args.agent,'test',prompt,args.timeout)
    except EngineError as e:
        print('LIVE_PROBE_FAILED:',str(e),file=sys.stderr)
        return 2
    if out.strip() != 'AI_STUDIO_LIVE_OK':
        print('LIVE_PROBE_RESPONSE_MISMATCH (response not printed)',file=sys.stderr)
        return 2
    print(f'LIVE_MODEL_PROBE_PASS ({args.agent}, one authorized request)')
    return 0

if __name__=='__main__':
    sys.exit(main())
