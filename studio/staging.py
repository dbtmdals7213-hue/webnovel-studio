"""Ephemeral patch rehearsal. Never changes the user's workspace or merges code."""
import hashlib
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path
from . import patch_review

MAX_INPUT_FILE = 2_000_000

def rehearse(workspace, patch_file):
    info = patch_review.inspect(workspace, patch_file)
    root = Path(workspace).resolve(strict=True)
    source = Path(patch_file).resolve(strict=True)
    # Refuse changed patch since validation, including replacement between steps.
    original = source.read_bytes()
    if hashlib.sha256(original).hexdigest() != info['sha256']:
        raise ValueError('PATCH_CHANGED_DURING_VALIDATION')
    with tempfile.TemporaryDirectory(prefix='ai-studio-stage-') as tmp:
        stage = Path(tmp) / 'workspace'
        stage.mkdir(mode=0o700)
        for rel in info['files']:
            src = root / rel
            target = stage / rel
            if src.is_symlink():
                raise ValueError('PATCH_SYMLINK_PATH')
            if src.exists():
                mode = src.stat().st_mode
                if not stat.S_ISREG(mode) or src.stat().st_size > MAX_INPUT_FILE:
                    raise ValueError('UNSAFE_STAGE_SOURCE')
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, target, follow_symlinks=False)
                target.chmod(0o600)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
        staged_patch = Path(tmp) / 'validated.patch'
        staged_patch.write_bytes(original)
        env = {'PATH':'/usr/bin:/bin','HOME':'/nonexistent','LC_ALL':'C',
               'GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null',
               'GIT_OPTIONAL_LOCKS':'0','GIT_NO_REPLACE_OBJECTS':'1'}
        cmd = ['/usr/bin/git','-c','core.hooksPath=/dev/null',
               '-c','core.attributesFile=/dev/null','apply','--',str(staged_patch)]
        try:
            result = subprocess.run(cmd,cwd=stage,env=env,stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                    timeout=15,check=False)
        except (OSError,subprocess.TimeoutExpired) as exc:
            raise ValueError('STAGING_APPLY_UNAVAILABLE') from exc
        if result.returncode:
            raise ValueError('STAGING_APPLY_FAILED')
        outputs=[]
        for rel in info['files']:
            f = stage / rel
            if f.is_symlink():
                raise ValueError('STAGING_SYMLINK_OUTPUT')
            if f.exists():
                if not f.is_file() or f.stat().st_size > MAX_INPUT_FILE:
                    raise ValueError('UNSAFE_STAGE_OUTPUT')
                outputs.append({'path':rel,'status':'present',
                                'sha256':hashlib.sha256(f.read_bytes()).hexdigest()})
            else:
                outputs.append({'path':rel,'status':'deleted'})
        return {'status':'STAGING_REHEARSAL_OK','patch_sha256':info['sha256'],
                'outputs':outputs,'workspace_modified':False,'merged':False,
                'ai_called':False,'temporary_stage_deleted_on_exit':True}
