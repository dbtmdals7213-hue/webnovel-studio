"""Human-approved, scoped patch application with rollback; no model calls.

The approval is bound to exact patch bytes and workspace path. This module does
not execute untrusted test code. It validates patch applicability and syntax of
changed Python files in an isolated temporary rehearsal before applying.
"""
from __future__ import annotations
import ast
import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path
from . import patch_review, staging

class DevelopmentError(ValueError):
    pass

def approval_digest(workspace, patch_file):
    root=Path(workspace).resolve(strict=True)
    info=patch_review.inspect(root,patch_file)
    payload=json.dumps([str(root),info['sha256'],info['files']],separators=(',',':')).encode()
    return hashlib.sha256(payload).hexdigest()

def _git_apply(root, patch):
    env={'PATH':'/usr/bin:/bin','HOME':'/nonexistent','LC_ALL':'C',
         'GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null',
         'GIT_OPTIONAL_LOCKS':'0','GIT_NO_REPLACE_OBJECTS':'1'}
    try:
        p=subprocess.run(['/usr/bin/git','-c','core.hooksPath=/dev/null',
             '-c','core.attributesFile=/dev/null','apply','--',str(patch)],
             cwd=root,env=env,stdin=subprocess.DEVNULL,capture_output=True,timeout=15)
    except (OSError,subprocess.TimeoutExpired) as e:
        raise DevelopmentError('PATCH_APPLY_UNAVAILABLE') from e
    if p.returncode:
        raise DevelopmentError('PATCH_APPLY_FAILED')

def _validate_python(stage, files):
    for rel in files:
        p=stage/rel
        if p.exists() and p.suffix=='.py':
            try: ast.parse(p.read_text(encoding='utf-8'),filename=rel)
            except (SyntaxError,UnicodeError) as e:
                raise DevelopmentError('PYTHON_SYNTAX_FAILED') from e

def apply_approved(workspace, patch_file, gate, token, *, expected_digest):
    """Apply only after one-use SecurityGate approval, or refuse. Caller must own workspace.

    A pre-existing concurrent writer is outside the guarantees; run with an
    exclusive workspace lock and no other writers. No git commit/merge is done.
    """
    root=Path(workspace).resolve(strict=True)
    patch=Path(patch_file).resolve(strict=True)
    info=patch_review.inspect(root,patch)
    digest=approval_digest(root,patch)
    if digest!=expected_digest:
        raise DevelopmentError('APPROVAL_SCOPE_MISMATCH')
    rehearsal=staging.rehearse(root,patch)
    with tempfile.TemporaryDirectory(prefix='ai-studio-dev-') as d:
        tmp=Path(d)
        stage=tmp/'stage'
        stage.mkdir()
        backup=tmp/'backup'
        backup.mkdir()
        originals={}
        for rel in info['files']:
            src=root/rel
            for parent in [src,*src.parents]:
                if parent==root: break
                if parent.is_symlink(): raise DevelopmentError('SYMLINK_PATH_DENIED')
            if src.exists():
                st=src.stat()
                if not stat.S_ISREG(st.st_mode) or st.st_size>2_000_000:
                    raise DevelopmentError('UNSAFE_SOURCE')
                originals[rel]=(True,src.read_bytes(),stat.S_IMODE(st.st_mode))
            else: originals[rel]=(False,b'',0)
            dst=stage/rel
            dst.parent.mkdir(parents=True,exist_ok=True)
            if originals[rel][0]:
                dst.write_bytes(originals[rel][1])
        # Pin the exact patch bytes for staging and final application.
        pinned=tmp/'approved.patch'
        pinned.write_bytes(patch.read_bytes())
        if hashlib.sha256(pinned.read_bytes()).hexdigest()!=info['sha256']:
            raise DevelopmentError('PATCH_CHANGED')
        _git_apply(stage,pinned)
        _validate_python(stage,info['files'])
        # Detect stale source before consuming the approval.
        for rel,(exists,data,mode) in originals.items():
            current=root/rel
            if current.is_symlink() or current.exists()!=exists or (exists and current.read_bytes()!=data):
                raise DevelopmentError('WORKSPACE_CHANGED')
        # Approval is consumed immediately before write; no credentials exposed.
        gate.consume(token,digest)
        changed=[]
        try:
            for rel in info['files']:
                dst=root/rel
                staged=stage/rel
                if staged.exists():
                    dst.parent.mkdir(parents=True,exist_ok=True)
                    if dst.is_symlink(): raise DevelopmentError('SYMLINK_PATH_DENIED')
                    os.replace(_write_temp(dst,staged.read_bytes()),dst)
                elif dst.exists():
                    dst.unlink()
                changed.append(rel)
        except BaseException:
            for rel in reversed(changed):
                dest=root/rel
                exists,data,mode=originals[rel]
                if exists:
                    os.replace(_write_temp(dest,data),dest)
                    os.chmod(dest,mode)
                elif dest.exists(): dest.unlink()
            raise
    return {'status':'APPROVED_PATCH_APPLIED','files':info['files'],
            'patch_sha256':info['sha256'],'python_syntax_checked':True,
            'unit_tests_executed':False,'git_merged':False,'ai_called':False,
            'rehearsal_status':rehearsal['status']}

def _write_temp(dest,data):
    fd,name=tempfile.mkstemp(prefix='.ai-studio-',dir=dest.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        return name
    except BaseException:
        os.unlink(name)
        raise
