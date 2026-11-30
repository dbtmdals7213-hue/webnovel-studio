"""V0-43: bounded, non-executing code artifact staging and explicit promotion.

This module does not execute generated code or touch user repositories.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile

MAX_FILES = 12
MAX_BYTES = 128_000
MAX_FILE_BYTES = 32_000
FENCE = re.compile(r'^```(?:[a-zA-Z0-9_+.-]+)?\s+file:([^\r\n]+)\n(.*?)^```\s*$', re.MULTILINE | re.DOTALL)
# Also support the explicit file-first syntax, avoiding ambiguous plain fenced code.
FILE_FIRST = re.compile(r'^```file:([^\r\n]+)\n(.*?)^```\s*$', re.MULTILINE | re.DOTALL)

class ArtifactError(ValueError):
    pass

def safe_name(raw):
    if not raw or len(raw)>160 or '\\' in raw or '\x00' in raw or ':' in raw:
        raise ArtifactError('INVALID_FILE_PATH')
    p=PurePosixPath(raw)
    if p.is_absolute() or any(x in ('', '.', '..') for x in raw.split('/')) or len(p.parts)>6:
        raise ArtifactError('INVALID_FILE_PATH')
    if any(part.startswith('.') for part in p.parts):
        raise ArtifactError('HIDDEN_PATH_FORBIDDEN')
    if p.suffix not in ('.py','.txt','.md','.json','.toml','.yaml','.yml'):
        raise ArtifactError('FILE_TYPE_NOT_ALLOWED')
    return str(p)

def parse_files(result):
    # Explicit file blocks take precedence.
    matches = list(FILE_FIRST.finditer(result))
    pairs = [(m.group(1).strip(), m.group(2)) for m in matches]

    if not pairs:
        # Accept only a Markdown heading containing exactly one
        # backtick-quoted filename immediately followed by a code block.
        # Match an explicitly named Markdown file heading.
        # An optional parenthesized description is permitted.
        # Closing fences must occupy their own line.
        heading = re.compile(
            '^#{1,6}[ \\t]+(?:\\d+\\.[ \\t]+)?`([^`\\r\\n]+)`(?:[ \\t]+\\([^\\r\\n]*\\))?[ \\t]*\\r?\\n(?:[ \\t]*\\r?\\n)*[ \\t]*```(?:python|py|text|json|toml|yaml|yml|markdown|md)[ \\t]*\\r?\\n(.*?)^```[ \\t]*$',
            re.MULTILINE | re.DOTALL | re.IGNORECASE
        )
        pairs = [(m.group(1).strip(), m.group(2))
                 for m in heading.finditer(result)]

    if not pairs:
        raise ArtifactError("NO_FILE_BLOCKS")
    if len(pairs) > MAX_FILES:
        raise ArtifactError("TOO_MANY_FILES")

    out = {}
    for raw_name, content in pairs:
        name = safe_name(raw_name)
        data = content.encode("utf-8")
        if not data or len(data) > MAX_FILE_BYTES:
            raise ArtifactError("INVALID_FILE_SIZE")
        if name in out:
            raise ArtifactError("DUPLICATE_FILE")
        out[name] = content

    if sum(len(v.encode("utf-8")) for v in out.values()) > MAX_BYTES:
        raise ArtifactError("ARTIFACT_TOO_LARGE")
    return out

def _root(base, wid):
    if not re.fullmatch(r'[0-9a-f]{32}',wid):
        raise ArtifactError('INVALID_WORKFLOW_ID')
    return Path(base).expanduser().resolve() / wid

def _write_new(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink() or path.exists():
        raise ArtifactError('TARGET_ALREADY_EXISTS')
    # No overwrite, no symlink-follow on final component.
    fd=os.open(path, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd,'wb') as f:
        f.write(content.encode('utf-8'))

def stage(base, wid, results):
    """Stage implementation outputs from succeeded jobs; never run them."""
    root=_root(base,wid)
    dest=root/'staged'
    if dest.exists() or dest.is_symlink():
        raise ArtifactError('ALREADY_STAGED')
    files={}
    for agent,result in results:
        for name,content in parse_files(result).items():
            # Keep two agents' proposals separate to prevent collision.
            files[safe_name(agent+'/'+name)]=content
    if len(files)>MAX_FILES*2 or sum(len(v.encode()) for v in files.values())>MAX_BYTES*2:
        raise ArtifactError('ARTIFACT_TOO_LARGE')
    dest.mkdir(parents=True,exist_ok=False)
    manifest={}
    for name,content in files.items():
        _write_new(dest/name,content)
        manifest[name]=hashlib.sha256(content.encode()).hexdigest()
    _write_new(dest/'manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
    return manifest

def promote(base,wid,confirmation):
    """Explicitly copy unchanged staged files to a new, dedicated output folder."""
    if confirmation!='APPLY':
        raise ArtifactError('APPROVAL_REQUIRED')
    root=_root(base,wid)
    staged=root/'staged'
    target=root/'approved'
    if not staged.is_dir() or staged.is_symlink() or target.exists() or target.is_symlink():
        raise ArtifactError('INVALID_PROMOTION_STATE')
    manifest=json.loads((staged/'manifest.json').read_text())
    if not manifest or len(manifest)>MAX_FILES*2:
        raise ArtifactError('INVALID_MANIFEST')
    content={}
    for name,digest in manifest.items():
        safe_name(name)
        path=staged/name
        if path.is_symlink() or not path.is_file():
            raise ArtifactError('INVALID_STAGED_FILE')
        data=path.read_bytes()
        if len(data)>MAX_FILE_BYTES or hashlib.sha256(data).hexdigest()!=digest:
            raise ArtifactError('ARTIFACT_CHANGED')
        content[name]=data.decode('utf-8')
    target.mkdir(parents=True,exist_ok=False)
    for name,value in content.items():
        _write_new(target/name,value)
    return target
