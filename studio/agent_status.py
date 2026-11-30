"""Whether each AI CLI can actually be called from this server, for the status lights in the AI room.

The check never calls a model: it looks the CLI up the same way the runner does and runs only the CLI's
own login-status command, keeping the exit code and discarding the output (it may contain account details).
Results are cached so the 2-second refresh of a running page does not start a process every time.
"""
import subprocess
import threading
import time

from .live_runner import clean_env, find_cli

LOGIN_CHECK = {'codex': ('login', 'status'), 'claude': ('auth', 'status')}
TTL_OK, TTL_FAIL = 300, 30
_cache = {}
_lock = threading.Lock()

REASONS = {
    'off': '대시보드가 실제 AI 호출이 꺼진 상태로 열렸습니다.',
    'missing': '이 서버에서 {name} 프로그램을 찾지 못했습니다.',
    'login': '{name} 로그인을 확인하지 못했습니다. 터미널에서 로그인 상태를 확인하세요.',
}


def _probe(agent):
    exe = find_cli(agent)
    if not exe:
        return 'missing'
    try:
        result = subprocess.run([exe, *LOGIN_CHECK[agent]], env=clean_env(), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return 'login'
    return 'ok' if result.returncode == 0 else 'login'


def check(agent, live_enabled, *, now=None):
    """'ok' | 'off' | 'missing' | 'login' for one agent ('codex' or 'claude')."""
    if not live_enabled:
        return 'off'
    now = time.time() if now is None else now
    with _lock:
        hit = _cache.get(agent)
        if hit and hit[1] > now:
            return hit[0]
    state = _probe(agent)
    with _lock:
        _cache[agent] = (state, now + (TTL_OK if state == 'ok' else TTL_FAIL))
    return state


def light(link, running):
    """(css class, label) of the status light: working beats connected; anything not connected is red."""
    if running:
        return 'busy', '작업 중'
    if link == 'ok':
        return 'ok', '연결됨'
    return 'down', '연결 안 됨'
