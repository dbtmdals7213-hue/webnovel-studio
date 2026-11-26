"""Fail-closed Bubblewrap preflight and no-network, no-auth smoke probes.

This module does NOT implement a credential broker or authorize AI execution.
"""
import os
import shlex
import shutil
import subprocess
from pathlib import Path

class SandboxError(ValueError):
    pass


def safe_agent_env():
    """Never forward ambient secrets or shell startup hooks to child processes."""
    keys = ('LANG', 'LC_ALL', 'LC_CTYPE', 'TERM')
    env = {k: os.environ[k] for k in keys if k in os.environ}
    env['PATH'] = '/usr/bin:/bin'
    env['HOME'] = '/agent-home'
    return env


def base_command():
    if not shutil.which('bwrap'):
        raise SandboxError('BWRAP_NOT_INSTALLED')
    return [
        'bwrap', '--unshare-user', '--unshare-pid', '--unshare-net',
        '--unshare-ipc', '--unshare-uts', '--die-with-parent',
        '--new-session', '--clearenv',
        '--ro-bind', '/usr', '/usr', '--ro-bind', '/bin', '/bin',
        '--ro-bind', '/lib', '/lib', '--ro-bind-try', '/lib64', '/lib64',
        '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp',
        '--tmpfs', '/agent-home', '--dir', '/opt', '--dir', '/agent-home/.codex',
        '--dir', '/agent-home/.claude', '--setenv', 'HOME', '/agent-home',
        '--setenv', 'CODEX_HOME', '/agent-home/.codex',
        '--setenv', 'CLAUDE_CONFIG_DIR', '/agent-home/.claude',
        '--setenv', 'PATH', '/usr/bin:/bin',
    ]


def smoke_probe(timeout=15):
    """Verify sandbox isolation without AI, network or credentials.

    Use a host-home sentinel to test actual visibility rather than relying on
    whether the sandbox root happens to contain an empty /home directory.
    """
    import tempfile
    with tempfile.TemporaryDirectory(prefix='.ai-studio-sandbox-probe-', dir=Path.home()) as sentinel_dir:
        sentinel = Path(sentinel_dir) / 'host-home-sentinel'
        sentinel.write_text('not-secret', encoding='ascii')
        checks = [
            ('home_hidden', f'test ! -e {shlex.quote(str(sentinel))}'),
            ('tmp_writable', 'test -w /tmp'),
            ('agent_home_writable', 'test -w /agent-home'),
            ('system_readonly', 'test ! -w /usr/bin'),
            ('shadow_hidden', 'test ! -r /etc/shadow'),
            ('no_new_privs', 'grep -Eq "^NoNewPrivs:[[:space:]]*1$" /proc/self/status'),
            ('network_isolated', 'test ! -e /proc/net/route || ! grep -qE "^[^[:space:]]+[[:space:]]+00000000" /proc/net/route'),
        ]
        # Emit only named check outcomes; never print filesystem or auth content.
        script = '; '.join(f'if {check}; then echo {name}=PASS; else echo {name}=FAIL; fi' for name, check in checks)
        cmd = base_command() + ['/bin/sh', '-c', script]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True,
                                    timeout=timeout, env=safe_agent_env(), check=False)
        except subprocess.TimeoutExpired as exc:
            raise SandboxError('SANDBOX_TIMEOUT') from exc
    observed = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
    failed = [name for name, _ in checks if observed.get(name) != 'PASS']
    if result.returncode != 0 or failed:
        detail = ','.join(failed) if failed else 'bwrap_launch_failed'
        raise SandboxError(f'SANDBOX_PROBE_FAILED_EXIT_{result.returncode}: {detail}; stderr={getattr(result, 'stderr', '')[:300]!r}')
    return {'status': 'SANDBOX_SMOKE_OK', 'checks': observed,
            'network': 'unshared', 'host_home': 'not_mounted',
            'auth': 'not_mounted', 'ai_called': False}
