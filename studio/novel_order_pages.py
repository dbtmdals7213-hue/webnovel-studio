"""Order entry and status for the private reading studio."""
import time
from uuid import uuid4

from . import novel_orders
from .novel_pages import _hidden
from .workspace_ui import e

STATES = {'READY': '승인 대기', 'RUNNING': '집필 중', 'PAUSED': '일시 중지', 'DONE': '완료', 'ENDED': '제작 종료'}
ERRORS = {
    'ORDER_USER_STOP': '요청에 따라 후속 AI 호출을 멈췄습니다.',
    'NOVEL_DAILY_LIMIT': '오늘 호출 한도에 도달했습니다.',
    'MODEL_TIMEOUT': '이번 화가 제한 시간 안에 완료되지 않았습니다.',
    'SERVER_INTERRUPTED': '서버가 중단됐습니다. 저장된 화부터 이어갈 수 있습니다.',
    'ORDER_MANUSCRIPT_CONFLICT': '회차에 수동 변경이 있어 덮어쓰지 않고 멈췄습니다.',
    'ORDER_POLISH_SHORT': '다듬은 원고가 초안보다 너무 짧아 저장하지 않고 멈췄습니다. 초안은 그대로 있습니다.',
    'ORDER_POLISH_TOO_LONG': '초안이 너무 길어 다듬기 입력에 넣을 수 없어 멈췄습니다. 초안은 그대로 있습니다.',
    'ORDER_JOB_BUSY': '이 회차의 실행이 끝나지 않았습니다.',
    'DEPT_INPUT_CHANGED': '작업하는 사이 원고나 작품 계획이 바뀌어 그 결과를 쓰지 않고 멈췄습니다. 이어서 쓰면 바뀐 내용으로 다시 합니다.',
    'DEPT_INPUT_TOO_LONG': '원고와 검수 의견이 너무 길어 한 번에 넘길 수 없어 멈췄습니다.',
    'DEPT_BLOCKED': '앞 작업이 끝나지 않아 다음 작업을 시작할 수 없습니다.',
    'DEPT_PLAN_MISSING': '이 주문의 부서 배치 기록을 찾지 못했습니다.',
    'SAVE_FAILED': '결과를 저장하지 못해 멈췄습니다. 이어서 쓰면 받아 둔 결과로 다시 저장합니다.',
    'DEPT_CONSENT_USED': '이번에 동의한 호출 수를 모두 써서 멈췄습니다. 오래된 검수를 다시 하느라 호출이 늘었을 수 있습니다. 이어서 쓰려면 다시 동의해 주세요.',
    'CLI_NOT_INSTALLED': '선택한 AI CLI를 찾지 못했습니다.',
    'STDIN_NOT_CONFIRMED': '선택한 AI CLI의 표준입력 지원을 확인하지 못했습니다.',
}


AGENT_LABEL = {'codex': 'Codex', 'claude': 'Claude'}


MODE_NAME = {'solo': '혼자 쓰기', 'team': 'AI 팀', 'dept': '부서 방식'}
MODE_CHOICES = (('solo', '혼자 쓰기', '고른 AI가 회차를 씁니다. 회차당 호출 1회.'),
                ('team', 'AI 팀', '고른 AI가 초안을 쓰고, 다른 AI가 사건은 그대로 두고 문장을 다듬습니다. '
                                 '회차당 호출 2회, 초안은 버전 기록에 남습니다.'))


def plan_chain(plan):
    """'B2 Codex → C1 Claude → D1 Codex → …' for a department plan."""
    return ' → '.join(f'{role} {AGENT_LABEL[plan["agents"][role]]}' for role in plan['roles'])


def team_label(order, plan=None):
    writer = AGENT_LABEL.get(order['agent'], order['agent'])
    if order.get('mode') == 'dept':
        return '부서 방식' + (f' ({plan_chain(plan)})' if plan else '')
    if order.get('mode') == 'team':
        return f'AI 팀 ({writer} 집필 → {AGENT_LABEL[novel_orders.POLISHER[order["agent"]]]} 다듬기)'
    return writer


def stage_bar(order):
    """요청 → 동의 → 집필 (n/m) → 완성, with the current stage highlighted."""
    state, saved, count = order['state'], order['saved'], order['count']
    writing = f'집필 {saved}/{count}화'
    current = {'READY': 1, 'RUNNING': 2, 'PAUSED': 2, 'DONE': 4, 'ENDED': 4}[state]
    labels = ('요청 접수', '동의', writing, '완성' if state != 'ENDED' else '제작 종료')
    out = '<ol class="stage-bar" aria-label="제작 단계">'
    for index, label in enumerate(labels):
        mark = 'done' if index < current else 'now' if index == current else ''
        if index == current and state == 'PAUSED':
            mark, label = 'paused', label + ' · 멈춤'
        out += f'<li class="{mark}">{e(label)}</li>'
    return out + '</ol>'


def usage_text(usage):
    """Remaining calls first, then what was used and the daily limit, so 0/0 never reads as a mystery."""
    used, limit = usage
    return f'{max(0, limit - used)}회 (오늘 {used}회 사용 · 하루 한도 {limit}회)'


def start_blocker(usage, live_enabled):
    """Why a start would be refused right now, shown before the person presses the button."""
    if live_enabled is False:
        return ('지금은 시작할 수 없습니다. 대시보드가 실제 AI 호출이 꺼진 상태로 열려 있습니다. '
                '<a href="/studio-settings">설정에서 상태 보기 →</a>')
    if usage and usage[0] >= usage[1]:
        return ('지금은 시작할 수 없습니다. 오늘 남은 호출이 없습니다. '
                '<a href="/studio-settings">설정에서 하루 한도 바꾸기 →</a>')
    return ''


def call_calc(modes, usage):
    """Exact call count for the picked episode count and mode, switched by CSS :has() (the CSP allows no script).

    modes is ((mode, calls_per_episode), ...). Browsers without :has() keep the plain rule text.
    """
    remaining = None if usage is None else max(0, usage[1] - usage[0])
    spans, rules = [], []
    for mode, per in modes:
        for n in range(1, novel_orders.MAX_EPISODES + 1):
            calls = n * per
            note = ''
            if remaining is not None and calls > remaining:
                fit = remaining // per
                note = (f' · 오늘 남은 {remaining}회로는 {fit}화까지 완성하고 멈춥니다' if fit else
                        f' · 오늘 남은 {remaining}회로는 1화 초안까지만 쓰고 멈춥니다' if remaining else
                        ' · 오늘 남은 호출이 없습니다')
            cls = f'calc-{mode}-{n}'
            spans.append(f'<span class="calc {cls}"><strong>{calls}회</strong> ({n}화 × {per}회){note}</span>')
            picked = f'form:has(select[name=count] option[value="{n}"]:checked)'
            if len(modes) > 1:
                picked += f':has(input[name=mode][value={mode}]:checked)'
            rules.append(f'{picked} .{cls}')
    fallback = ' 또는 '.join(f'회차 수 × {per}회' + (f'({MODE_NAME[mode]})' if len(modes) > 1 else '')
                            for mode, per in modes)
    return ('<style>.calc{display:none}@supports selector(:has(a)){.calc-fallback{display:none}'
            + ','.join(rules) + '{display:inline}}</style>'
            f'<span class="calc-fallback">{fallback}</span>' + ''.join(spans))


def consent_box(agent, calls, usage, *, live_enabled=None):
    """Everything the person agrees to, shown once next to the single start button."""
    left = '' if usage is None else f'<li>오늘 남은 호출: <strong>{usage_text(usage)}</strong></li>'
    blocker = start_blocker(usage, live_enabled)
    return ('<fieldset class="consent"><legend>시작 전 확인</legend>'
            + (f'<p class="msg warn" role="alert">{blocker}</p>' if blocker else '')
            + '<ul class="consent-facts">'
            f'<li>이번 AI 호출: {calls} (자동 재시도 없음)</li>'
            f'<li>걸리는 시간: 작업당 보통 2~4분, 최대 {novel_orders.EPISODE_TIMEOUT // 60}분</li>{left}'
            '<li>실패하거나 오늘 횟수를 다 쓰면 그 자리에서 멈추고, 저장된 원고는 그대로 남습니다.</li></ul>'
            '<label class="consent-check"><input type="checkbox" name="consent" value="yes" required> '
            f'위 내용을 확인했고 {e(agent)}로 집필을 시작하는 데 동의합니다.</label></fieldset>')


def entry(form, orders=(), *, values=None, warning='', usage=None, live_enabled=None, dept=None):
    """dept: the role plan the department mode would fix now (from the role table), or None."""
    values = values or {}
    choices = MODE_CHOICES + ((('dept', '부서 방식', f'설정의 역할 배치표대로 {plan_chain(dept)}가 차례로 일합니다. '
                                f'회차당 최대 호출 {dept["per_episode"]}회. 이 배치는 동의할 때 이 주문에 고정됩니다. '
                                '본문은 배치표의 본문 작가가 씁니다.'),) if dept else ())
    s = ('<section id="create-novel-order"><div class="page-head"><div><h2>새 소설 쓰기</h2>'
         '<p class="hint">작품을 먼저 저장하고 설정집을 준비하세요. 첫 화 집필은 제작 화면에서 동의한 뒤 시작합니다.</p></div></div>')
    if warning:
        s += f'<p class="msg warn" role="alert">{e(warning)}</p>'
    counts = ''.join(f'<option value="{n}"{" selected" if n == values.get("count", 1) else ""}>{n}화</option>'
                     for n in range(1, novel_orders.MAX_EPISODES + 1))
    agents = ''.join(f'<option value="{key}"{" selected" if key == values.get("agent", "codex") else ""}>{name}</option>'
                     for key, name in (('codex', 'Codex'), ('claude', 'Claude')))
    fields = (_hidden('request_id', values.get('request_id') or uuid4().hex) + _hidden('prepare', 'yes')
              + '<label class="block">어떤 소설을 읽고 싶나요? '
              + f'<textarea class="ctx-input" name="request" rows="4" maxlength="{novel_orders.MAX_REQUEST}" '
                'aria-describedby="novel-request-hint" placeholder="예: 던전 붕괴로 동료를 잃은 구조대원이 첫 출근 날로 돌아왔어요. 첫 화는 훗날 자신을 버릴 팀장과 단둘이 구조 요청을 받는 장면으로 시작해 주세요. 둘이 서로의 목숨을 맡기기까지의 과정을 보고 싶어요." required>\n'
              + e(values.get('request', '')) + '</textarea></label>'
              + '<p class="hint" id="novel-request-hint">꼭 보고 싶은 장면 하나로 시작해 보세요. 누가 무엇을 원하고 무엇이 가로막는지, 읽을 때 어떤 기분이 들면 좋을지 덧붙여 주세요.</p>'
              + '<label class="block">세계관 초안 (선택) '
              + f'<textarea class="ctx-input" name="world" rows="6" maxlength="{novel_orders.novel_bible.MAX_BODY}" '
                'aria-describedby="novel-world-hint" placeholder="예: 던전 안에서 무전은 딱 한 번만 통한다. 주인공은 지난 생의 구조 기록을 기억하지만, 누군가를 구할 때마다 그 뒤에 일어날 사건이 달라진다.">\n'
              + e(values.get('world', '')) + '</textarea></label>'
              + '<p class="hint" id="novel-world-hint">여러 회차에 걸쳐 지키고 싶은 약속을 적어 주세요. 능력의 한계나 두 인물이 서로 부르는 호칭처럼 구체적이면 좋아요. 이 내용은 설정집에 저장되며 나중에 보탤 수 있어요.</p>'
              + '<div class="field-row"><label>작품 제목 (선택) '
              + f'<input name="title" maxlength="120" placeholder="비워 두면 AI가 제목을 지어요" value="{e(values.get("title", ""))}"></label>'
              + f'<label>장르 (선택) <input name="genre" maxlength="40" placeholder="예: 현대 판타지 · 회귀 · 헌터물" value="{e(values.get("genre", ""))}"></label></div>'
              + f'<label>예상 완결 회차 (선택) <input name="expected_final" type="number" min="1" max="9999" placeholder="예: 200" aria-describedby="novel-length-hint" value="{e(values.get("expected_final", ""))}"></label>'
              + '<p class="hint" id="novel-length-hint">200화쯤 완결할 이야기의 첫 10화를 읽고 싶다면 여기에 200을 입력하고, 아래에서 10화를 선택하세요.</p>'
              + f'<div class="field-row"><label>이번에 제작할 회차 수 <select name="count">{counts}</select></label>'
              + f'<label class="agent-pick">집필할 AI <select name="agent">{agents}</select></label></div>'
              + '<fieldset class="mode-pick"><legend>작업 방식</legend>'
              + ''.join(f'<label class="mode-option"><input type="radio" name="mode" value="{key}"'
                        f'{" checked" if key == values.get("mode", "solo") else ""}><span><strong>{title}</strong>'
                        f'<small>{detail}</small></span></label>'
                        for key, title, detail in choices) + '</fieldset>')
    s += form('novel-order', fields, '작품 저장하고 설정집 열기')
    return s + '</section>'


def status(order, info, episodes, usage, *, live_enabled, session, form, warning='', started_at=None,
           continuation=None, step='draft', per=None, plan=None, cards=(), reports=()):
    oid = order['id']
    used, limit = usage
    remaining = order['count'] - order['saved']
    per = per or novel_orders.calls_per_episode(order.get('mode'))
    s = (f'<section><p class="crumbs"><a href="/my-work">작업실</a> / <a href="/novel?id={e(info["id"])}">{e(info["title"])}</a></p>'
         f'<h2>{e(info["title"])} <span class="tone tone-act">{STATES[order["state"]]}</span></h2>'
         + stage_bar(order) +
         f'<p>저장된 원고 <strong>{order["saved"]} / {order["count"]}화</strong> · {e(team_label(order, plan))} · 오늘 남은 호출 {usage_text(usage)}</p>'
         f'<details><summary>제작 요청</summary><pre class="manuscript">\n{e(order["request"])}</pre></details>')
    if warning:
        s += f'<p class="msg warn" role="alert">{e(warning)}</p>'
    if order['error'] and not (order['state'] == 'RUNNING' and order['error'] == 'ORDER_USER_STOP'):
        s += f'<p class="msg warn">{e(ERRORS.get(order["error"], "집필 작업을 완료하지 못했습니다."))} 이미 저장한 원고는 남아 있습니다.</p>'
    if order['state'] == 'RUNNING':
        if order['error'] == 'ORDER_USER_STOP':
            s += '<p role="status">중단 요청됨 · 현재 호출 결과를 처리하고 멈춥니다.</p>'
        else:
            s += form('novel-order-stop', _hidden('order_id', oid), '제작 중단 요청')
            s += '<p class="hint">이미 시작한 호출은 결과를 처리하고, 다음 호출부터 중단합니다.</p>'
        number = order['saved'] + 1
        if started_at is None:
            s += f'<p role="status">{number}화를 준비하거나 저장하고 있습니다.</p>'
        else:
            elapsed = max(0, int(time.time() - started_at))
            minutes, seconds = divmod(elapsed, 60)
            duration = f'{minutes}분 {seconds}초' if minutes else f'{seconds}초'
            if step.startswith('dept:') and plan:
                role = step[5:]
                from .novel_dept import ROLE_NAME
                doing = f'{AGENT_LABEL[plan["agents"][role]]}가 {role} {ROLE_NAME[role]}로 일하는 중'
            else:
                doing = (f'{AGENT_LABEL[novel_orders.POLISHER[order["agent"]]]}가 다듬는 중' if step == 'polish'
                         else f'{AGENT_LABEL.get(order["agent"], order["agent"])}가 집필 중')
            s += (f'<p role="status">{number}화 · {doing} · 경과 {duration}</p>'
                  f'<p class="hint">작업당 최대 {novel_orders.EPISODE_TIMEOUT // 60}분. 완료된 회차부터 아래에 나타납니다.</p>')
    if cards:
        s += dept_cards(cards, plan)
    choice = order['state'] == 'PAUSED' and order['error'] in novel_orders.CHOICE_ERRORS
    if choice:
        number = order['saved'] + 1
        episode = next((ep for ep in episodes if ep['number'] == number), None)
        fields = _hidden('order_id', oid) + _hidden('start', number)
        polish = order['error'] != 'ORDER_MANUSCRIPT_CONFLICT'
        s += (f'<p>{number}화 다듬기를 마치지 못했습니다. 초안을 그대로 이 회차로 쓰거나, 아래에서 다시 다듬게 할 수 있습니다.</p>'
              if polish else f'<p>{number}화에 수동 변경이 있습니다. 원고를 확인한 후 계속할지 정하세요.</p>')
        if episode:
            s += f'<p><a href="/episode?id={e(episode["id"])}">{number}화 원고 확인 →</a></p>'
            if episode['version']:
                s += form('novel-order-resolve', fields + _hidden('decision', 'keep')
                          + _hidden('version', episode['version']),
                          f'{number}화 초안을 그대로 사용' if polish else f'저장된 {number}화 원고 사용')
        s += form('novel-order-resolve', fields + _hidden('decision', 'end'), '저장된 원고를 남기고 제작 종료')
    if order['state'] in ('READY', 'PAUSED') and (not choice or order['error'] == 'ORDER_POLISH_SHORT'):
        first = order['saved'] + 1
        last = order['count']
        scope = f'{first}화' if first == last else f'{first}~{last}화'
        s += (f'<p id="order-resume">승인할 범위: {scope} · 최대 {remaining * per}회 호출 · 작업당 최대 {novel_orders.EPISODE_TIMEOUT // 60}분. '
              '실패하거나 일일 한도를 소진하면 멈춥니다.</p>')
        possible = max(0, limit - used) // per
        if 0 < possible < remaining:
            s += f'<p class="hint">오늘 남은 한도로는 {first + possible - 1}화까지 집필을 시도할 수 있습니다.</p>'
        if not live_enabled:
            s += '<p class="hint">현재 서버는 실호출이 꺼져 있습니다. 사용을 허용한 뒤 서버를 다시 열면 이 요청을 이어갈 수 있습니다.</p>'
        elif used >= limit:
            s += ('<p class="hint">오늘 사용할 수 있는 호출 횟수가 없습니다. '
                  '<a href="/studio-settings">설정에서 일일 호출 한도 바꾸기 →</a></p>')
        else:
            fields = (_hidden('order_id', oid) + _hidden('nonce', uuid4().hex) + _hidden('start', first)
                      + consent_box(team_label(order, plan), f'최대 {remaining * per}회', usage))
            s += form('novel-order-run', fields, '동의하고 쓰기 시작' if order['state'] == 'READY' else '동의하고 이어서 쓰기')
    saved = [episode for episode in episodes if episode['version']]
    if saved:
        s += '<h3>저장된 회차</h3><ul>'
        for episode in saved:
            subtitle = f'{e(episode["title"])} · ' if episode["title"] else ''
            s += (f'<li><a href="/novel-read?id={e(episode["id"])}">{episode["number"]}화 · '
                  f'{subtitle}{episode["chars"]:,}자 읽기</a></li>')
        s += '</ul>'
    if reports:
        s += dept_reports(reports, plan)
    if continuation and (order['state'] in ('DONE', 'ENDED') or
                         (order['state'] == 'PAUSED' and order['mode'] == 'dept')):
        s += continue_order(order, continuation, form, usage, live_enabled, per, plan)
    return s + '</section>'


CARD_STATE = {'PENDING': '대기', 'READY': '준비됨', 'RUNNING': '작업 중', 'WAITING_APPROVAL': '승인 대기',
              'SUCCEEDED': '완료', 'FAILED': '실패', 'PAUSED': '멈춤', 'CANCELLED': '취소'}


def dept_cards(cards, plan):
    """The department cards of the current episode: role, AI, state; outdated or unapprovable ones marked."""
    from .novel_dept import ROLE_NAME
    rows = ''
    for card in cards:
        agent = AGENT_LABEL.get((plan or {}).get('agents', {}).get(card['role']), '')
        note = (' · 이전 원고 기준' if card['outdated'] else '') + (' · 원고가 바뀌어 승인 불가' if card['approval_blocked'] else '')
        note += ' · 원고가 바뀌어 결과를 쓰지 않음' if card['error'] == 'INPUT_CHANGED' and card['state'] in ('RUNNING', 'CANCELLED') else ''
        rows += (f'<li class="card-{card["state"].lower()}"><strong>{card["role"]} {e(ROLE_NAME.get(card["role"], ""))}</strong> '
                 f'{e(agent)} · {CARD_STATE.get(card["state"], card["state"])}{e(note)}</li>')
    return f'<h3>{cards[0]["number"]}화 부서 작업</h3><ul class="dept-cards">{rows}</ul>'


REPORT_TITLE = {'B2': '회차 설계안', 'D1': '문장 검수', 'D2': '서사 검수'}


def dept_reports(reports, plan):
    """Outlines and reviews per episode, so a person can read what the department said.
    The current report of each card is shown; earlier ones (from a redo) are folded as history."""
    from .novel_dept import ROLE_NAME
    by_episode = {}
    for row in reports:
        by_episode.setdefault(row['number'], {}).setdefault(row['role'], []).append(row)
    s = '<h3>부서 보고서</h3><p class="hint">설계안과 검수 의견을 회차별로 볼 수 있습니다. 통합 수정이 실행되면 검수 의견을 참고합니다.</p>'
    last = max(by_episode) if by_episode else None
    for number in sorted(by_episode):
        s += f'<details class="dept-report"{" open" if number == last else ""}><summary>{number}화 설계안·검수 보고서</summary>'
        for role in ('B2', 'D1', 'D2'):
            rows = by_episode[number].get(role)
            if not rows:
                continue
            current = next((r for r in rows if r['current']), None)
            older = [r for r in rows if r is not current]
            agent = AGENT_LABEL.get((plan or {}).get('agents', {}).get(role), '')
            note = ''
            if current and current['outdated']:
                note = ' · 이전 원고 기준'
            elif not current:
                note = ' · 이전 작업에서 만든 보고서'
            s += (f'<section class="report-role"><h4>{role} {e(REPORT_TITLE[role])} '
                  f'<small>{e(ROLE_NAME.get(role, ""))} · {e(agent)}{e(note)}</small></h4>')
            if current:
                s += f'<pre class="report">{e(current["content"])}</pre>'
            if older:
                s += (f'<details class="report-history"><summary>이전 보고서 {len(older)}개</summary>'
                      + ''.join(f'<pre class="report old">{e(r["content"])}</pre>' for r in older) + '</details>')
            s += '</section>'
        s += '</details>'
    return s


def continue_order(order, continuation, form, usage, live_enabled=None, per=None, plan=None):
    """Offer more episodes from a finished order; a newer order of the same novel takes over."""
    latest = continuation['latest']
    if latest and latest['id'] != order['id']:
        return (f'<p class="hint">이 작품에는 더 최근의 제작 요청이 있습니다. '
                f'<a href="/novel-order?id={e(latest["id"])}">최신 제작 요청 보기 →</a></p>')
    start = continuation['start']
    remaining = max(1, min(novel_orders.MAX_EPISODES, order.get('count', start) - start + 1))
    default = remaining if order['state'] == 'PAUSED' else 1
    counts = ''.join(f'<option value="{n}"{" selected" if n == default else ""}>{n}화</option>'
                     for n in range(1, novel_orders.MAX_EPISODES + 1))
    agents = ''.join(f'<option value="{key}"{" selected" if key == order["agent"] else ""}>{name}</option>'
                     for key, name in (('codex', 'Codex'), ('claude', 'Claude')))
    per = per or novel_orders.calls_per_episode(order['mode'])
    mode_note = ('<p class="hint">이 작품은 AI 팀 방식으로 이어집니다. 고른 AI가 초안을 쓰고 '
                 '다른 AI가 문장을 다듬습니다.</p>' if order['mode'] == 'team' else
                 f'<p class="hint">이 작품은 처음 동의한 부서 배치({e(plan_chain(plan))})로 이어집니다. '
                 '이번 묶음에서는 기존 배치를 유지하거나 AI를 바꿀 수 있습니다.</p>' if order['mode'] == 'dept' and plan else '')
    source = (_hidden('order_id', order['id']) if order['id'] else _hidden('novel_id', order['novel_id']))
    dept_choice = ''
    if order['mode'] == 'dept':
        paused = order['state'] == 'PAUSED'
        keep = '' if paused else '<option value="">기존 부서 배치 유지</option>'
        dept_choice = ('<label>이번 묶음의 AI <select name="dept_agent">' + keep
                       + '<option value="codex">모든 부서 Codex</option>'
                         '<option value="claude">모든 부서 Claude</option></select></label>')
        if paused:
            mode_note += '<p class="hint">새 배치로 이어 쓰면 기존 요청을 종료하고 저장된 원고부터 이어집니다.</p>'
    fields = (source + _hidden('request_id', uuid4().hex) + dept_choice
              + f'<label>몇 화 더 만들까요? <select name="count">{counts}</select></label>'
              + (_hidden('agent', order['agent']) if order['mode'] == 'dept'
                 else f'<label>집필할 AI <select name="agent">{agents}</select></label>')
              + consent_box('부서 배치의 AI' if order['mode'] == 'dept' else '선택한 AI', call_calc(((order['mode'], per),), usage), usage, live_enabled=live_enabled))
    return (f'<h3 id="extend">이어서 더 만들기</h3>'
            f'<p class="hint">{start}화부터 이어서 씁니다. 처음 요청한 이야기와 작품 계획을 이어받습니다.</p>'
            + mode_note
            + form('novel-order-extend', fields, '동의하고 이어서 쓰기'))


def reader(info, episode, content, episodes, version=None):
    by_number = {row['number']: row for row in episodes}
    links = []
    for number, label in ((episode['number'] - 1, '이전 화'), (episode['number'] + 1, '다음 화')):
        adjacent = by_number.get(number)
        if adjacent and adjacent['version']:
            style = 'button secondary' if number < episode['number'] else 'button'
            links.append(f'<a class="{style}" href="/novel-read?id={e(adjacent["id"])}">{label}</a>')
        elif adjacent:
            links.append(f'<span class="hint">{number}화 원고가 아직 없습니다. '
                         f'<a href="/episode?id={e(adjacent["id"])}">{number}화 편집</a></span>')
    subtitle = f' · {e(episode["title"])}' if episode["title"] else ''
    paragraphs = '\n'.join(f'<span>{e(line)}</span>' for line in content.split('\n'))
    return (f'<section class="reading-page" data-reading-novel="{e(info["id"])}" data-reading-episode="{e(episode["id"])}" '
            f'data-reading-version="{e(version if version is not None else "")}" data-reading-number="{episode["number"]}">'
            f'<p class="crumbs"><a href="/novel?id={e(info["id"])}">{e(info["title"])}</a> '
            f'· <a href="/episode?id={e(episode["id"])}">원고 편집</a></p>'
            f'<h2>{e(info["title"])} {episode["number"]}화{subtitle}</h2>'
            '<div class="reading-font" hidden role="group" aria-label="본문 글자 크기">'
            '<button type="button" data-font-step="-1" aria-label="글자 작게">−</button> '
            '<output aria-live="polite">18px</output> '
            '<button type="button" data-font-step="1" aria-label="글자 크게">＋</button> '
            '<button type="button" data-font-reset>기본 크기</button></div>'
            f'<div class="reading-text">{paragraphs}</div>'
            + '<nav aria-label="이전 또는 다음 회차">' + ' '.join(links)
            + f' <a class="button secondary" href="/novel?id={e(info["id"])}#extend">이어서 작업하기</a>'
            + '</nav></section>')
