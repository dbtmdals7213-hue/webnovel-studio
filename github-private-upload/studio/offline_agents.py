"""Offline CLI boot probes inside a credential-free, network-free Bubblewrap jail.

A successful probe does not authorize model execution or prove token isolation.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path
from . import sandbox

class OfflineAgentError(ValueError):
    pass


def _file(path):
    p = Path(path).expanduser().resolve(strict=True)
    if not p.is_file():
        raise OfflineAgentError('CLI_TARGET_NOT_FILE')
    return p


def _codex():
    executable = shutil.which('codex')
    node = shutil.which('node')
    if not executable or not node:
        raise OfflineAgentError('CODEX_OR_NODE_NOT_INSTALLED')
    node_file = _file(node)
    # Standard npm installation: <node-prefix>/bin/node and
    # <node-prefix>/lib/node_modules/@openai/codex/bin/codex.js
    prefix = node_file.parent.parent
    entry = _file(executable)
    try:
        rel = entry.relative_to(prefix)
    except ValueError as exc:
        raise OfflineAgentError('CODEX_NOT_IN_NODE_PREFIX') from exc
    if rel.parts[:2] != ('lib', 'node_modules') or 'codex' not in rel.parts:
        raise OfflineAgentError('CODEX_UNEXPECTED_INSTALL_LAYOUT')
    return (['--ro-bind', str(prefix), '/opt/node',
             '--setenv', 'PATH', '/opt/node/bin:/usr/bin:/bin'],
            ['/opt/node/bin/node', '/opt/node/' + rel.as_posix(), '--version'])


def _claude():
    executable = shutil.which('claude')
    if not executable:
        raise OfflineAgentError('CLAUDE_NOT_INSTALLED')
    target = _file(executable)
    return ['--ro-bind', str(target), '/opt/claude'], ['/opt/claude', '--version']


def probe(agent, timeout=20):
    if agent not in ('codex', 'claude'):
        raise OfflineAgentError('INVALID_AGENT')
    if not 5 <= timeout <= 60:
        raise OfflineAgentError('INVALID_TIMEOUT')
    try:
        mounts, command = _codex() if agent == 'codex' else _claude()
        args = sandbox.base_command() + mounts + command
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                                env=sandbox.safe_agent_env(), check=False)
    except subprocess.TimeoutExpired as exc:
        raise OfflineAgentError('OFFLINE_CLI_TIMEOUT') from exc
    except (OSError, sandbox.SandboxError) as exc:
        raise OfflineAgentError('OFFLINE_CLI_LAUNCH_FAILED') from exc
    if result.returncode != 0:
        # Never echo stdout/stderr; they can contain host-specific information.
        raise OfflineAgentError(f'OFFLINE_CLI_FAILED_{agent.upper()}_EXIT_{result.returncode}')
    version = (result.stdout or result.stderr).strip().splitlines()
    if not version or len(version[0]) > 160 or not re.search(r'\d+\.\d+', version[0]):
        raise OfflineAgentError('OFFLINE_CLI_VERSION_INVALID')
    return {'agent': agent, 'status': 'OFFLINE_CLI_OK', 'version': version[0],
            'auth_mounted': False, 'network': 'unshared', 'model_called': False}


def probe_all():
    return {'status': 'OFFLINE_AGENTS_OK', 'agents': [probe('codex'), probe('claude')],
            'real_execution_enabled': False}
