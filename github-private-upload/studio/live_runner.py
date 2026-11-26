"""Explicit opt-in, host-side read-only model probe. NOT a credential broker.

Never point this at untrusted workspaces. This module does not mount credentials
into Bubblewrap; host CLI authentication remains accessible to the host CLI.
"""
from __future__ import annotations
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from .engine import EngineError

# A dashboard started from Windows (the .cmd launcher, `wsl --exec`) gets a non-login PATH without
# ~/.local/bin, where the Claude CLI installs itself. Look there too, after the normal PATH.
USER_BIN = '~/.local/bin'


def find_cli(agent, cli_paths=None):
    return ((cli_paths or {}).get(agent) or shutil.which(agent)
            or shutil.which(agent, path=os.path.expanduser(USER_BIN)))


def clean_env():
    """Do not inherit API-key variables or arbitrary shell hooks."""
    env = {k: v for k, v in os.environ.items() if k in ('HOME','USER','LOGNAME','PATH','LANG','LC_ALL','TERM','XDG_CONFIG_HOME')}
    env['CI'] = '1'
    return env


class LiveRunner:
    def __init__(self, *, enabled=False, cli_paths=None, stdin_prompt=False):
        self.enabled = enabled
        self.cli_paths = cli_paths or {}
        self.stdin_prompt = stdin_prompt

    def execute(self, agent: str, kind: str, prompt: str, timeout: int) -> str:
        if not self.enabled:
            raise EngineError('LIVE_EXECUTION_NOT_APPROVED')
        if agent not in ('codex','claude') or kind not in ('implementation','review','test'):
            raise EngineError('INVALID_AGENT_OR_KIND')
        if not 10 <= timeout <= 600:
            raise EngineError('INVALID_TIMEOUT')
        exe = find_cli(agent, self.cli_paths)
        if not exe:
            raise EngineError('CLI_NOT_INSTALLED')
        env = clean_env()
        with tempfile.TemporaryDirectory(prefix='ai-studio-live-') as cwd:
            if agent == 'codex':
                # Codex sandbox is read-only; no approval escalation.
                cmd = [exe,'exec','--sandbox','read-only','--skip-git-repo-check','--',prompt]
            else:
                # Claude Code: no tools; noninteractive print mode.
                cmd = [exe,'--print','--tools','', '--',prompt]
            input_options = {'stdin': subprocess.DEVNULL}
            if self.stdin_prompt:
                self._check_stdin(exe, agent, cwd, env)
                if agent == 'codex':
                    cmd = [exe, '-a', 'never', 'exec', '--sandbox', 'read-only',
                           '--skip-git-repo-check', '--', '-']
                else:
                    cmd = [exe, '--print', '--tools', '', '--input-format', 'text']
                input_options = {'input': prompt.encode('utf-8'), 'text': False}
            else:
                input_options['text'] = True
            try:
                proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True,
                                      timeout=timeout, check=False, **input_options)
            except subprocess.TimeoutExpired:
                raise EngineError('MODEL_TIMEOUT') from None
            except OSError:
                raise EngineError('MODEL_START_FAILED') from None
            if proc.returncode:
                # stderr may contain secrets; never log it.
                raise EngineError('MODEL_EXIT_NONZERO')
            try:
                output = (proc.stdout.decode('utf-8') if self.stdin_prompt else proc.stdout).strip()
            except UnicodeDecodeError:
                raise EngineError('INVALID_AGENT_OUTPUT') from None
            if not output or len(output.encode('utf-8')) > 100000:
                raise EngineError('INVALID_AGENT_OUTPUT')
            return output

    @staticmethod
    def _check_stdin(exe, agent, cwd, env):
        command = [exe, 'exec', '--help'] if agent == 'codex' else [exe, '--help']
        try:
            result = subprocess.run(command, cwd=cwd, env=env, capture_output=True,
                                    encoding='utf-8', errors='replace', timeout=10,
                                    stdin=subprocess.DEVNULL, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise EngineError('STDIN_NOT_CONFIRMED') from None
        help_text = result.stdout.lower()
        marker = 'read from stdin' if agent == 'codex' else '--input-format'
        if result.returncode or marker not in help_text:
            raise EngineError('STDIN_NOT_CONFIRMED')
