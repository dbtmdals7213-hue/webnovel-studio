"""Fail-closed authorization boundary for AI Studio.

No credentials, network, or paid AI calls are made by this module.
Approval tokens are one-use, expiring, HMAC-authenticated and scoped to a
specific request digest.  The audit chain is tamper-evident (not tamper-proof).
"""
from __future__ import annotations
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

class SecurityError(ValueError):
    pass

def digest_request(agent: str, kind: str, prompt: str) -> str:
    if agent not in ('codex','claude') or kind not in ('implementation','review','test'):
        raise SecurityError('INVALID_REQUEST')
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt.encode()) > 32000:
        raise SecurityError('INVALID_REQUEST')
    payload=json.dumps([agent,kind,prompt],ensure_ascii=False,separators=(',',':')).encode()
    return hashlib.sha256(payload).hexdigest()

@dataclass(frozen=True)
class NetworkPolicy:
    """Network target validation; does not implement OS-level egress filtering."""
    hosts: tuple[str,...] = ('api.openai.com','api.anthropic.com')
    def validate(self,url: str) -> str:
        try:
            u=urlsplit(url)
            host=(u.hostname or '').lower().rstrip('.')
            port=u.port
        except (ValueError,TypeError):
            raise SecurityError('NETWORK_TARGET_DENIED')
        if (u.scheme!='https' or not host or host not in self.hosts or
            u.username is not None or u.password is not None or
            port not in (None,443) or u.fragment or chr(92) in url or
            any(ord(c)<32 for c in url)):
            raise SecurityError('NETWORK_TARGET_DENIED')
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise SecurityError('NETWORK_TARGET_DENIED')
        return host

class SecurityGate:
    def __init__(self, db: str | Path, secret: bytes):
        if not isinstance(secret,bytes) or len(secret)<32:
            raise SecurityError('WEAK_APPROVAL_KEY')
        self.key=secret
        path=Path(db).expanduser()
        if path.is_symlink():
            raise SecurityError('SECURITY_DB_SYMLINK_DENIED')
        path.parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(path)
        self.db.execute('PRAGMA busy_timeout=10000')
        self.db.execute("""CREATE TABLE IF NOT EXISTS approvals(
            nonce TEXT PRIMARY KEY, request_hash TEXT NOT NULL,
            expires REAL NOT NULL, consumed INTEGER NOT NULL DEFAULT 0)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS audit(
            seq INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT NOT NULL,
            detail TEXT NOT NULL, prev_hash TEXT NOT NULL, entry_hash TEXT NOT NULL)""")
        self.db.commit()
    def close(self):
        self.db.close()
    def _audit(self,action,detail):
        previous=self.db.execute('SELECT entry_hash FROM audit ORDER BY seq DESC LIMIT 1').fetchone()
        prev=previous[0] if previous else '0'*64
        payload=json.dumps([action,detail,prev],separators=(',',':'))
        entry=hashlib.sha256(payload.encode()).hexdigest()
        self.db.execute('INSERT INTO audit(action,detail,prev_hash,entry_hash) VALUES(?,?,?,?)',(action,detail,prev,entry))
    def issue(self, request_hash: str, ttl: int=300) -> str:
        if not isinstance(request_hash,str) or len(request_hash)!=64 or any(c not in '0123456789abcdef' for c in request_hash):
            raise SecurityError('INVALID_REQUEST_HASH')
        if type(ttl)!=int or not 1<=ttl<=900:
            raise SecurityError('INVALID_TTL')
        nonce=secrets.token_hex(24)
        expiry=int(time.time())+ttl
        payload=f'{nonce}.{request_hash}.{expiry}'
        mac=hmac.new(self.key,payload.encode(),hashlib.sha256).hexdigest()
        with self.db:
            self.db.execute('INSERT INTO approvals(nonce,request_hash,expires) VALUES(?,?,?)',(nonce,request_hash,expiry))
            self._audit('APPROVED',request_hash[:16])
        return payload+'.'+mac
    def consume(self,token: str, request_hash: str) -> bool:
        try:
            nonce,claimed,expiry,mac=token.split('.')
            payload=f'{nonce}.{claimed}.{expiry}'
            good=(len(nonce)==48 and len(mac)==64 and claimed==request_hash and
                  hmac.compare_digest(hmac.new(self.key,payload.encode(),hashlib.sha256).hexdigest(),mac) and
                  int(expiry)>=time.time())
        except (AttributeError,ValueError,TypeError):
            good=False
        if not good:
            raise SecurityError('APPROVAL_DENIED')
        with self.db:
            row=self.db.execute('UPDATE approvals SET consumed=1 WHERE nonce=? AND request_hash=? AND consumed=0 AND expires>=?',(nonce,request_hash,time.time()))
            if row.rowcount!=1:
                raise SecurityError('APPROVAL_DENIED')
            self._audit('CONSUMED',request_hash[:16])
        return True
    def audit_verify(self) -> bool:
        prev='0'*64
        for action,detail,recorded_prev,entry in self.db.execute('SELECT action,detail,prev_hash,entry_hash FROM audit ORDER BY seq'):
            expected=hashlib.sha256(json.dumps([action,detail,prev],separators=(',',':')).encode()).hexdigest()
            if recorded_prev!=prev or not hmac.compare_digest(expected,entry):
                return False
            prev=entry
        return True

class CredentialBoundary:
    """No ambient credential inheritance; this is not a live auth broker."""
    BLOCKED=('OPENAI_API_KEY','ANTHROPIC_API_KEY','AWS_SECRET_ACCESS_KEY','GITHUB_TOKEN','GH_TOKEN','CODEX_API_KEY')
    @staticmethod
    def isolated_env():
        return {'PATH':'/usr/bin:/bin','HOME':'/agent-home',
                'CODEX_HOME':'/agent-home/.codex','CLAUDE_CONFIG_DIR':'/agent-home/.claude'}
    @classmethod
    def assert_isolated(cls,env):
        if any(key in env for key in cls.BLOCKED) or env.get('HOME')!='/agent-home':
            raise SecurityError('CREDENTIAL_BOUNDARY_VIOLATION')
        return True

class LiveExecutionGate:
    """Live calls stay denied until a separate isolated network/auth broker exists."""
    def __init__(self, policy: NetworkPolicy | None=None):
        self.policy=policy or NetworkPolicy()
    def execute(self,*args,**kwargs):
        raise SecurityError('LIVE_BROKER_NOT_CONFIGURED')
