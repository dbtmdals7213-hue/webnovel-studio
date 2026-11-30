"""Fail-closed Codex/Claude adapter; model execution awaits credential isolation."""
from pathlib import Path
import subprocess  # retained for regression test patch target
from . import core

class AgentRunError(ValueError):
    pass

def check_task(conn, task_id, agent, kind):
    if agent not in ('codex', 'claude') or kind not in ('implementation', 'review', 'test'):
        raise AgentRunError('INVALID_AGENT_OR_KIND')
    row = conn.execute('SELECT p.mode,t.state FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?', (task_id,)).fetchone()
    if not row:
        raise AgentRunError('TASK_NOT_FOUND')
    mode, state = row
    if state not in ('RUNNING', 'REVIEW'):
        raise AgentRunError('TASK_NOT_ACTIVE')
    if mode in ('codex', 'claude') and mode != agent:
        raise AgentRunError('AGENT_NOT_IN_MODE')
    return mode

def checked_workspace(path):
    raw = Path(path).expanduser()
    if not raw.is_absolute() or raw.is_symlink() or not raw.is_dir():
        raise AgentRunError('WORKSPACE_MUST_BE_EXISTING_ABSOLUTE_DIRECTORY')
    resolved = raw.resolve(strict=True)
    if resolved == Path('/') or resolved == Path.home().resolve():
        raise AgentRunError('WORKSPACE_TOO_BROAD')
    if resolved != raw:
        raise AgentRunError('WORKSPACE_PATH_MUST_BE_CANONICAL')
    return resolved

def read_prompt(path):
    p = Path(path).expanduser()
    if p.is_symlink() or not p.is_file() or p.stat().st_size > 32000:
        raise AgentRunError('INVALID_PROMPT_FILE')
    value = p.read_text(encoding='utf-8')
    if not value.strip():
        raise AgentRunError('EMPTY_PROMPT')
    return value

def build_command(agent, workspace, output_file):
    if agent == 'codex':
        return ['codex', 'exec', '--sandbox', 'read-only', '--ephemeral', '--ignore-user-config', '-C', str(workspace), '-o', str(output_file), '-']
    if agent == 'claude':
        return ['claude', '--print', '--output-format', 'json', '--permission-mode', 'dontAsk', '--restricted', '--disable-slash-commands', '--tools', '', '-']
    raise AgentRunError('INVALID_AGENT')

def run(conn, task_id, agent, kind, workspace, prompt_file, execute=False, timeout=120):
    check_task(conn, task_id, agent, kind)
    workspace = checked_workspace(workspace)
    prompt = read_prompt(prompt_file)
    if not 10 <= timeout <= 600:
        raise AgentRunError('INVALID_TIMEOUT')
    if not execute:
        return {'status':'DRY_RUN','task_id':task_id,'agent':agent,'kind':kind,'workspace':str(workspace),'timeout_seconds':timeout,'note':'No AI process started; no submission saved.'}
    # A safe credential broker and network policy are not implemented.
    # Never silently fall back to same-user, unsandboxed model execution.
    raise AgentRunError('EXECUTION_LOCKED_AUTH_BROKER_NOT_IMPLEMENTED')
