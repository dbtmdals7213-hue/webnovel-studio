"""Read-only Git patch inspection. No apply, checkout, commit or model calls."""
import hashlib
import os
import re
import subprocess
from pathlib import Path
from .agent_adapter import checked_workspace

MAX_PATCH = 512_000
MAX_FILES = 100

def inspect(workspace, patch_file):
    root = checked_workspace(workspace)
    patch = Path(patch_file).expanduser()
    if patch.is_symlink() or not patch.is_file() or patch.stat().st_size > MAX_PATCH:
        raise ValueError('INVALID_PATCH_FILE')
    raw = patch.read_bytes()
    if not raw or b'\x00' in raw:
        raise ValueError('INVALID_PATCH_FILE')
    try: data = raw.decode('utf-8')
    except UnicodeDecodeError as exc: raise ValueError('PATCH_NOT_UTF8') from exc
    if not data.startswith('diff --git '): raise ValueError('INVALID_PATCH_FORMAT')
    # Reject mode changes, binary content, symlink changes, and paths not confined to workspace.
    forbidden = ('GIT binary patch', 'Binary files ', 'new file mode 120000',
                 'deleted file mode 120000', 'old mode ', 'new mode ',
                 'rename from ', 'rename to ', 'copy from ', 'copy to ',
                 'similarity index ', 'dissimilarity index ')
    if any(line.startswith(forbidden) for line in data.splitlines()):
        raise ValueError('UNSUPPORTED_PATCH_OPERATION')
    paths=[]
    for line in data.splitlines():
        if not line.startswith('diff --git '): continue
        m=re.fullmatch(r'diff --git a/([^\n]+) b/([^\n]+)',line)
        if not m or m.group(1)!=m.group(2): raise ValueError('INVALID_PATCH_PATH')
        rel=m.group(1)
        parts=Path(rel).parts
        if (not parts or rel.startswith(('/', '-')) or '\\' in rel or
            any(p in ('..','.') for p in parts) or '\x00' in rel or
            any(ord(ch)<32 for ch in rel) or rel.startswith('.git/') or rel=='.git'):
            raise ValueError('UNSAFE_PATCH_PATH')
        # Existing symlinks (including intermediate components) are not accepted.
        cur=root
        for part in parts:
            cur=cur/part
            if cur.is_symlink(): raise ValueError('PATCH_SYMLINK_PATH')
        if not (root/rel).resolve(strict=False).is_relative_to(root):
            raise ValueError('PATCH_PATH_ESCAPES_WORKSPACE')
        paths.append(rel)
    if not paths or len(paths)>MAX_FILES or len(set(paths))!=len(paths):
        raise ValueError('INVALID_PATCH_FILE_COUNT')
    # Git may read config; neutralize environment and global/system configuration.
    env={'PATH':'/usr/bin:/bin','HOME':'/nonexistent', 'LC_ALL':'C',
         'GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null',
         'GIT_OPTIONAL_LOCKS':'0','GIT_NO_REPLACE_OBJECTS':'1'}
    cmd=['/usr/bin/git','-c','core.hooksPath=/dev/null','-c','core.attributesFile=/dev/null',
         'apply','--check',str(patch.resolve())]
    try:
        result=subprocess.run(cmd,cwd=root,env=env,stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                              timeout=15,check=False)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise ValueError('PATCH_CHECK_UNAVAILABLE') from exc
    if result.returncode!=0: raise ValueError('PATCH_CHECK_FAILED')
    return {'status':'PATCH_CHECK_OK','files':paths,'file_count':len(paths),
            'sha256':hashlib.sha256(raw).hexdigest(),'applied':False,
            'ai_called':False,'human_approval_required':True}
