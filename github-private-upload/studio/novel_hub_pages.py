"""Category pages of the reading studio: hub cards, work list, AI meeting room and settings."""
import json
import time

from . import novel_jobs, novel_orders
from .engine import MAX_NOVEL_DAILY_LIMIT
from .agent_status import REASONS, light
from .novel_order_pages import AGENT_LABEL, STATES, stage_bar, team_label
from .workspace_ui import e, fmt_time, scene

ACTIVE = ('RUNNING', 'PAUSED', 'READY')
ROLES = {'codex': '집필 담당', 'claude': '집필 담당'}


def hub_cards(orders, novels, usage, agents, links=None):
    """One card per category, so the home shows where everything stands at a glance."""
    used, limit = usage
    running = [order for order in orders if order['state'] == 'RUNNING']
    waiting = [order for order in orders if order['state'] in ('PAUSED', 'READY')]
    busy = [AGENT_LABEL.get(agent, agent) for agent, job in agents.items() if job and job['state'] == 'RUNNING']
    work_line = (f'집필 중 {len(running)}건' if running else '지금 쓰는 작품 없음') + (f' · 멈춤·대기 {len(waiting)}건' if waiting else '')
    cards = (('/my-work', 'work', '작업실', work_line, '진행 상황 보기'),
             ('/novels', 'library', '내 서재', f'책 {len(novels)}권 · 회차 {sum(n["episodes"] for n in novels)}화', '책장 열기'),
             ('/ai-room', 'team', 'AI 회의실', _room_line(busy, links), '회의실 들어가기'),
             ('/studio-settings', 'settings', '오늘 남은 호출', f'{max(0, limit - used)}회 · 오늘 {used}/{limit}회 사용', '설정 바꾸기'))
    out = '<div class="hub-cards">'
    for href, key, title, line, action in cards:
        out += (f'<a class="hub-card hub-{key}" href="{href}"><small>{e(title)}</small><strong>{e(line)}</strong>'
                f'<span>{e(action)} →</span></a>')
    return out + '</div>'


def _room_line(busy, links):
    if busy:
        return ', '.join(busy) + ' 작업 중'
    if links is None:
        return '모두 대기 중'
    down = [AGENT_LABEL[agent] for agent, link in links.items() if link != 'ok']
    return '모두 연결됨 · 대기 중' if not down else ', '.join(down) + ' 연결 안 됨'


def _progress(order):
    share = round(order['saved'] * 100 / order['count']) if order['count'] else 0
    return f'<span class="shelf-progress" title="{order["saved"]}/{order["count"]}화"><i style="width:{share}%"></i></span>'


def _order_row(order):
    action = {'RUNNING': '진행 보기', 'PAUSED': '확인하고 이어서 쓰기', 'READY': '동의하고 시작하기',
              'DONE': '읽기 · 이어서 더 쓰기', 'ENDED': '읽기'}[order['state']]
    stopping = order['state'] == 'RUNNING' and order['error'] == 'ORDER_USER_STOP'
    label = '중단 처리 중' if stopping else STATES[order['state']]
    note = ''
    if order['error']:
        from .novel_order_pages import ERRORS
        note = f'<small class="row-note">{e(ERRORS.get(order["error"], "집필을 완료하지 못했습니다."))}</small>'
    return (f'<a class="work-row state-{order["state"].lower()}" href="/novel-order?id={e(order["id"])}">'
            f'<span class="novel-cover small">{e(order["title"][:1])}</span>'
            f'<span class="work-main"><strong>{e(order["title"])}</strong>'
            f'<small>{e(team_label(order))} · {order["saved"]} / {order["count"]}화 · '
            f'{e(fmt_time(order["created_at"]))} 요청</small>{_progress(order)}{note}</span>'
            f'<span class="tone tone-{"wait" if order["state"] == "RUNNING" else "act" if order["state"] in ACTIVE else "done"}">'
            f'{label}</span><span class="work-go">{action} →</span></a>')


def work_page(orders, form=None, *, revisions=(), active_revisions=None, latest_requests=None):
    groups = (('지금 쓰는 중', [o for o in orders if o['state'] == 'RUNNING'], '지금 집필 중인 작품이 없습니다.'),
              ('멈춤 · 시작 대기', [o for o in orders if o['state'] in ('PAUSED', 'READY')],
               '멈추거나 시작을 기다리는 작품이 없습니다.'),
              ('최근 완성', [o for o in orders if o['state'] == 'DONE'][:1], '아직 완성한 제작이 없습니다.'))
    s = ('<section id="my-work"><div class="page-head"><div><div class="eyebrow">Work in progress</div><h2>작업실</h2>'
         '<p class="hint">제작 요청의 진행 상황입니다. 쓰는 중인 화면은 2초마다 새로 고쳐집니다.</p></div>'
         '<div class="head-actions"><a class="button" href="/#create-novel-order">＋ 새 소설 쓰기</a></div></div>')
    if latest_requests:
        s += '<h3 class="sub">AI별 최근 요청</h3>'
        for agent, (generation, revision) in latest_requests.items():
            label = e(AGENT_LABEL.get(agent, agent))
            s += f'<h4>{label}</h4>'
            if generation:
                oid, title, saved, total, state = generation
                percent = round(100 * saved / total) if total else 0
                s += (f'<details><summary class="work-row"><span class="novel-cover small">{e(title[:1])}</span>'
                      f'<span class="work-main"><strong>{e(title)} · 최근 생성 요청</strong>'
                      f'<small>{label} · {saved}/{total}화</small>'
                      f'<span class="shelf-progress"><i style="width:{percent}%"></i></span></span>'
                      f'<span class="work-go">{e(STATES.get(state, state))} · 상세 보기 →</span></summary>'
                      f'<p><a href="/novel-order?id={e(oid)}">제작 요청 열기 →</a></p>')
                if form and state in ('READY', 'PAUSED'):
                    fields = f'<input type="hidden" name="order_id" value="{e(oid)}">'
                    s += ('<details><summary>최근 생성 요청 취소</summary>'
                          '<p>이 제작 요청을 목록에서 제거합니다. 저장한 회차는 보존됩니다.</p>'
                          + form('novel-order-delete', fields, '최근 생성 요청 취소 확인') + '</details>')
                s += '</details>'
            else:
                s += '<p class="hint">최근 생성 요청 없음</p>'
            if revision:
                s += revision_group(agent, revision[0][1], revision, form, active_revisions or {},
                                    heading='최근 수정 요청')
            else:
                s += '<p class="hint">최근 수정 요청 없음</p>'
    for title, rows, empty in groups:
        s += f'<h3 class="sub">{title} <span class="muted">{len(rows)}</span></h3>'
        if rows:
            s += '<div class="work-list">'
            for order in rows:
                s += _order_row(order)
                if order['state'] == 'PAUSED' and order['error'] == 'ORDER_USER_STOP':
                    s += (f'<div class="head-actions"><a class="button" href="/novel-order?id={e(order["id"])}#order-resume" '
                          f'aria-label="{e(order["title"])} 제작 재시작">재시작</a></div>')
            s += '</div>'
        else:
            s += f'<p class="hint">{empty}</p>'
        if form:
            for order in rows:
                if order['state'] == 'RUNNING' and order['error'] != 'ORDER_USER_STOP':
                    fields = f'<input type="hidden" name="order_id" value="{e(order["id"])}">'
                    s += form('novel-order-stop', fields, f'{order["title"]} · 제작 중단 요청')
                elif order['state'] == 'RUNNING':
                    s += '<p class="hint">이미 시작된 AI 호출을 마무리하고 있습니다. 중단이 완료되면 작업 삭제 버튼이 표시됩니다.</p>'
                elif order['state'] in ('PAUSED', 'READY'):
                    fields = f'<input type="hidden" name="order_id" value="{e(order["id"])}">'
                    s += (f'<details><summary>{e(order["title"])} · 작업 삭제</summary>'
                          '<p class="hint">제작 요청을 목록에서 제거합니다. 내 서재에 저장된 원고는 보존됩니다.</p>'
                          + form('novel-order-delete', fields, '작업 삭제 확인') + '</details>')
    s += '<h3 class="sub" id="revision-work">회차 AI 수정</h3>'
    s += '<p><a href="/work-history#revision-history">이전 수정 결과는 작업 이력에서 보기 →</a></p>'
    groups = {}
    for row in revisions:
        groups.setdefault((row[3], row[1]), []).append(row)
    if not groups:
        s += '<p class="hint">등록된 회차 수정 작업이 없습니다.</p>'
    for (agent, title), rows in groups.items():
        s += revision_group(agent, title, rows, form, active_revisions or {})
    return s + '</section>'


def revision_group(agent, title, rows, form, active, *, heading="회차 수정"):
    label = e(AGENT_LABEL.get(agent, agent))
    queued = [row for row in rows if row[4] == 'QUEUED']
    running = [row for row in rows if row[4] == 'RUNNING']
    completed = [row for row in rows if row[4] == 'SUCCEEDED']
    failed = [row for row in rows if row[4] == 'FAILED']
    percent = round(len(completed) * 100 / len(rows))
    status = f'{running[0][2]}화 수정 중' if running else '승인 대기' if queued else '확인 필요' if failed else '완료'
    numbers = sorted({row[2] for row in rows})
    scope = f'{numbers[0]}화' if len(numbers) == 1 else f'{numbers[0]}–{numbers[-1]}화'
    s = (f'<details class="revision-group"><summary class="work-row">'
         f'<span class="novel-cover small">{e(title[:1])}</span>'
         f'<span class="work-main"><strong>{e(title)} · {e(heading)}</strong>'
         f'<small>{label} · {scope} · 완료 {len(completed)}건 · 대기 {len(queued)}건 · 실패 {len(failed)}건</small>'
         f'<span class="shelf-progress"><i style="width:{percent}%"></i></span></span>'
         f'<span class="work-go">{e(status)} · 상세 보기 →</span></summary>')
    if form and agent in active and running:
        if active[agent]:
            s += f'<p class="hint">{label} 중단 요청됨 · 현재 회차가 끝나면 멈춥니다.</p>'
        else:
            fields = f'<input type="hidden" name="agent" value="{e(agent)}">'
            s += form('novel-revisions-stop', fields, f'{label} 수정 중지 · 현재 회차 후')
    if form and queued:
        batch = []
        selected = set()
        for row in queued:
            if row[2] not in selected:
                batch.append(row)
                selected.add(row[2])
            if len(batch) == 30:
                break
        targets = ', '.join(f'{row[2]}화' for row in batch)
        fields = ''.join(f'<input type="hidden" name="revision_job" value="{e(row[0])}">' for row in batch)
        consent = ('<label><input type="checkbox" name="consent" value="yes" required> '
                   f'표시된 {len(batch)}건의 AI 호출에 동의합니다.</label>')
        cancel = ('<label><input type="checkbox" name="cancel_confirm" value="yes" required> '
                  f'표시된 대기 요청 {len(batch)}건을 취소합니다.</label>')
        s += (f'<p>다음 실행 대상 · {targets}</p>'
              + form('novel-revisions-run', fields + consent, '동의하고 수정 실행')
              + form('novel-revisions-cancel', fields + cancel, '이 대기 요청 묶음 취소'))
    latest_completed = max(completed, key=lambda row: (row[6], row[0]), default=None)
    s += '<ul>'
    labels = {'QUEUED': '실행 승인 대기', 'RUNNING': '수정 중', 'SUCCEEDED': '결과 보기', 'FAILED': '확인 필요'}
    shown = running + queued + failed + ([latest_completed] if latest_completed else [])
    for jid, _, number, _, state, *_ in shown:
        s += f'<li><a href="/novel-job?id={e(jid)}">{number}화 · {labels[state]}</a>'
        if state == 'QUEUED' and form:
            fields = (f'<input type="hidden" name="revision_job" value="{e(jid)}">'
                      '<input type="hidden" name="cancel_confirm" value="yes">')
            s += form('novel-revisions-cancel', fields, f'{number}화 이 요청만 취소')
        s += '</li>'
    return s + '</ul></details>'


def conversation(episodes, selected, messages, form, request_id):
    s = ('<section id="room-conversation"><h2>AI와 대화</h2>'
         '<p class="hint">작품과 회차를 고르고 수정 의견이나 질문을 적으세요. 답변은 제안으로 기록됩니다. '
         '각 답변은 승인 후 AI를 한 번 호출합니다.</p>')
    if not episodes:
        return s + '<p>내 서재에 회차를 추가하면 대화를 시작할 수 있습니다.</p></section>'
    options = ''.join(f'<option value="{e(eid)}"{" selected" if eid == selected else ""}>'
                      f'{e(title)} · {number}화</option>' for eid, title, number in episodes)
    s += ('<form method="get" action="/ai-room"><label>대화할 작품·회차 <select name="episode">'
          + options + '</select></label><button type="submit">대화 열기</button></form>')
    if selected:
        s += f'<p><a href="/ai-room?episode={e(selected)}#room-conversation">대화 새로고침</a></p>'
    for job_id, agent, prompt, state, result in reversed(messages):
        message = json.loads(prompt.split('\n', 1)[0])
        s += (f'<article class="settings-card"><h3>나 → {e(AGENT_LABEL[agent])}</h3>'
              f'<pre class="manuscript">{e(message)}</pre>')
        if state == 'QUEUED':
            fields = f'<input type="hidden" name="job_id" value="{e(job_id)}">'
            s += '<p>승인 대기 · 호출 1회</p>'
            s += form('room-chat-run', fields + '<input type="hidden" name="confirmation" value="LIVE">', '승인하고 답변 받기')
            s += form('novel-job-cancel', fields, '취소')
        elif state == 'SUCCEEDED':
            s += f'<h4>{e(AGENT_LABEL[agent])} 답변</h4><pre class="manuscript">{e(result or "")}</pre>'
        else:
            s += f'<p>{e(JOB_STATE.get(state, state))}</p>'
        s += '</article>'
    fields = (f'<input type="hidden" name="episode_id" value="{e(selected)}">'
              f'<input type="hidden" name="request_id" value="{e(request_id)}">'
              '<label>받는 AI <select name="agent"><option value="codex">Codex</option>'
              '<option value="claude">Claude</option></select></label>'
              f'<label>메시지 <textarea name="message" maxlength="{novel_jobs.ROOM_MESSAGE_MAX}" required></textarea></label>')
    return s + form('room-chat', fields, '메시지 등록') + '</section>'


def _seat(key, name, role, active, lamp=None):
    dot = f'<i class="lamp lamp-{lamp[0]}" title="{e(lamp[1])}"></i>' if lamp else ''
    return (f'<div class="seat seat-{key}{" speaking" if active else ""}"><span class="seat-avatar">{e(name[:1])}{dot}</span>'
            f'<strong>{e(name)}</strong><small>{e(role)}</small></div>')


ROOM_TABS = (('', '단체 회의실'), ('claude', 'Claude 팀 회의실'), ('codex', 'Codex 팀 회의실'))
JOB_STATE = {'QUEUED': '대기', 'RUNNING': '작업 중', 'SUCCEEDED': '방금 끝냄', 'FAILED': '실패', 'CANCELLED': '취소'}


def room_tabs(current):
    on = ' class="on" aria-current="page"'
    links = ''.join(f'<a href="/ai-room{"?team=" + key if key else ""}"{on if key == current else ""}>{e(label)}</a>'
                    for key, label in ROOM_TABS)
    return f'<nav class="room-tabs" aria-label="회의실 선택">{links}</nav>'


def _minutes(log):
    s = ('<aside class="minutes"><h3>회의록</h3><p class="legend"><span class="kind-order">지시</span> '
         '<span class="kind-report">보고</span> <span class="kind-alert">알림</span></p>')
    if not log:
        s += '<p class="hint">아직 기록이 없습니다.</p>'
    for item in log:
        s += (f'<article class="kind-{item["kind"]}"><p><strong>{e(item["from"])} → {e(item["to"])}</strong> '
              f'<time>{e(fmt_time(item["at"]))}</time></p><p>{e(item["text"])}</p></article>')
    return s + '</aside>'


def team_room(team, order, roles, jobs, link, log, share=None, *, enabled=None, plan=None):
    """One AI's team room: the team lead (its CLI connection) and a desk per role it plays.

    roles: Role tuples seated here; jobs: role id -> latest job of this AI in that role.
    Only roles backed by a runnable task have a desk.
    """
    from .novel_departments import DEPT_NAME, READY_ROLES
    name = AGENT_LABEL[team]
    running = [rid for rid, job in jobs.items() if job['state'] == 'RUNNING']
    lamp, lamp_label = light(link, bool(running))
    roles = [role for role in roles if role.id in READY_ROLES]
    ready = [role for role in roles if enabled is None or role.id in enabled]
    s = ('<section id="team-room"><div class="page-head"><div><div class="eyebrow">Team room</div>'
         f'<h2>{name} 팀 회의실</h2><p class="hint">{name}가 맡는 역할별 자리입니다. 모든 역할은 같은 {name} 연결 하나로 '
         '한 번에 한 작업씩 차례대로 일하며, 내가 동의한 제작에서만 호출됩니다.</p></div></div>' + room_tabs(team))
    book = (f'<strong>{e(order["title"])}</strong>' + stage_bar(order)) if order else '<strong>진행 중인 작품 없음</strong>'
    book_label = '지금 만드는 책' if order and order['state'] == 'RUNNING' else '최근 제작 요청'
    s += (f'<div class="team-bar"><div class="team-book"><small>{book_label}</small>{book}</div>'
          f'<div class="team-counts"><span>역할 자리 {len(roles) + 1}개 (팀장 1 · 역할 {len(roles)})</span>'
          f'<span>사용 설정된 실행 역할 {len(ready)}개</span>'
          f'<span>작업 중 {len(running)}</span>'
          + (f'<span title="켜 둔 역할을 모두 매 화 사용한다고 가정한 배치 추정, 실측 아님">배치 추정 {share["percent"][team]}%</span>'
             if share else '')
          + f'<span class="link-chip link-{lamp}"><i class="lamp lamp-{lamp}"></i>{e(lamp_label)}</span></div></div>')
    s += ('<p class="hint">팀장은 같은 AI 연결의 안내 자리라 별도 호출이 없습니다. 사용 설정된 실행 역할은 설정에서 켜져 있고 '
          '실행 기능이 있는 역할입니다. 배치 추정은 역할별 예상 부하를 합산한 값이며 실제 구독 사용량은 아닙니다.</p>')
    route = ''
    if order:
        writer = AGENT_LABEL[order['agent']]
        if order.get('mode') == 'dept' and plan:
            route = '부서 방식 · ' + ' → '.join(f'{rid} {AGENT_LABEL[plan["agents"][rid]]}' for rid in plan['roles'])
        elif order.get('mode') == 'team':
            polisher = AGENT_LABEL[novel_orders.POLISHER[order['agent']]]
            route = f'AI 팀 · C1 집필 {writer} → C2 다듬기 {polisher} · 회차당 2회'
        elif order.get('mode') != 'dept':
            route = f'혼자 쓰기 · C1 집필 {writer} · 회차당 1회'
    s += ('<p class="hint">혼자 쓰기에서 Codex를 고르면 Codex만, Claude를 고르면 Claude만 본문을 씁니다. '
          'AI 팀은 다른 AI가 다듬고, 부서 방식은 주문에 저장한 역할 순서를 따릅니다.</p>')
    if route:
        s += f'<p class="hint"><strong>제작 요청의 실제 배치</strong> · {e(route)}</p>'
    why = (f'<p class="lamp-why">{e(REASONS[link].format(name=name))}</p>' if lamp == 'down' and link in REASONS else '')
    s += (f'<div class="team-layout"><div><section class="team-lead agent {team} link-{lamp}">'
          + scene(team, 'RUNNING' if running else None, uid=f'{team}-lead') +
          f'<div class="team-lead-info"><div class="agent-head">'
          f'<div class="agent-id"><span class="avatar">{team[0].upper()}</span><div><strong>{name} 팀장</strong>'
          f'<small>{name} CLI 연결 · 진행자의 지시를 역할별로 나눠 맡음</small></div></div>'
          f'<span class="link-chip"><i class="lamp lamp-{lamp}"></i>{e(lamp_label)}</span></div>'
          f'<div class="agent-bottom">{why}'
          + (f'<p class="status-line">지금 맡은 역할: {", ".join(rid + " " + _role_name(roles, rid) for rid in running)}</p>'
             if running else '<p class="status-line">대기 중 · 새 지시를 기다립니다</p>')
          + '<p class="hint">팀원 수만큼 동시에 일하지 않습니다. 회차마다 필요한 역할만 차례대로 부릅니다.</p></div></div></section>')
    s += '<div class="role-grid">'
    for role in roles:
        job = jobs.get(role.id)
        state = job['state'] if job else None
        if enabled is not None and role.id not in enabled and not job:
            chip, mode, line = '꺼짐', 'idle', '부서 배치 설정에서 꺼진 역할입니다.'
        elif job:
            chip, mode = JOB_STATE.get(state, state), {'RUNNING': 'running', 'FAILED': 'failed'}.get(state, 'idle')
            line = f'《{job["novel"][:18]}》 {job["number"]}화 · {job["task"]}'
            if state == 'RUNNING' and job.get('started'):
                minutes, seconds = divmod(max(0, int(time.time() - job['started'])), 60)
                line += f' · {minutes}분 {seconds}초째'
        else:
            chip, mode, line = '대기', 'idle', '아직 맡은 일이 없습니다'
        extra = ' <em>이번 작업 임시 배치</em>' if role.agent != team and role.id not in ('C1', 'C2') else ''
        s += (f'<section class="role-card {team} r-{mode}"><div class="role-head"><span class="dept dept-{role.dept}">'
              f'{role.dept} · {e(DEPT_NAME[role.dept])}</span><span class="role-chip">{e(chip)}</span></div>'
              f'<h4>{role.id} {e(role.name)}{extra}</h4><p class="role-duty">{e(role.duty)}</p>'
              + scene(team, state, uid=f'{team}-{role.id}')
              + f'<p class="status-line">{e(line)}</p>'
              + (f'<p class="role-note">{e(role.note)}</p>' if role.note else '') + '</section>')
    s += '</div></div>' + _minutes(log) + '</div></section>'
    return s


def _role_name(roles, rid):
    return next((role.name for role in roles if role.id == rid), '')


def ai_room(order, agents, log, links=None):
    """The team at work: a meeting table, each AI's desk and the minutes of who asked whom to do what."""
    working = {agent for agent, job in agents.items() if job and job['state'] == 'RUNNING'}
    roles = dict(ROLES)
    if order:               # who does what in the current order: writer, and in team mode the polisher
        roles = {agent: '대기' for agent in ROLES}
        roles[order['agent']] = '집필 담당'
        if order.get('mode') == 'team':
            roles[novel_orders.POLISHER[order['agent']]] = '다듬기 담당'
    latest_actor = log[0]['from'] if log else ''
    links = links or {}
    lamps = {agent: light(links.get(agent, 'ok'), agent in working) for agent in ('codex', 'claude')}
    s = ('<section id="ai-room"><div class="page-head"><div><div class="eyebrow">AI meeting room</div><h2>AI 회의실</h2>'
         '<p class="hint">내가 요청하면 진행자가 일을 나누고, AI가 원고를 써서 보고합니다. 실제 작업 기록으로 그린 화면입니다.</p>'
         '<p class="lamp-legend" aria-label="상태 표시 안내"><span><i class="lamp lamp-ok"></i>연결됨</span><span><i class="lamp lamp-example-busy"></i>작업 중</span>'
         '<span><i class="lamp lamp-down"></i>연결 안 됨</span></p></div></div>' + room_tabs(''))
    table =(f'<strong>{e(order["title"])}</strong>' + stage_bar(order) if order
             else '<strong>회의 안건 없음</strong><small>새 소설을 요청하면 회의가 시작됩니다.</small>')
    s += ('<div class="meeting"><div class="meeting-table">' + table + '</div>'
          + _seat('me', '나', '요청·동의', latest_actor == '나')
          + _seat('lead', '진행자', '일정·저장 담당', latest_actor == '진행자' or bool(order and order['state'] == 'RUNNING'))
          + _seat('codex', 'Codex', roles['codex'], 'codex' in working, lamps['codex'])
          + _seat('claude', 'Claude', roles['claude'], 'claude' in working, lamps['claude']) + '</div>')
    s += '<div class="room-grid"><div class="agent-grid">'
    states = {'QUEUED': '대기', 'RUNNING': '작업 중', 'SUCCEEDED': '방금 끝냄', 'FAILED': '실패', 'CANCELLED': '취소'}
    for agent in ('codex', 'claude'):
        job = agents.get(agent)
        state = job['state'] if job else None
        if job and state == 'RUNNING' and job.get('started'):
            minutes, seconds = divmod(max(0, int(time.time() - job['started'])), 60)
            line = f'《{job["novel"][:20]}》 {job["number"]}화 {job["task"]} · {minutes}분 {seconds}초째'
        elif job:
            line = f'최근: 《{job["novel"][:20]}》 {job["number"]}화 {job["task"]}'
        else:
            line = '아직 맡은 일이 없습니다'
        lamp, lamp_label = lamps[agent]
        link = links.get(agent, 'ok')
        why = (f'<p class="lamp-why">{e(REASONS[link].format(name=AGENT_LABEL[agent]))}</p>'
               if lamp == 'down' and link in REASONS else '')
        doing = '' if state == 'RUNNING' else ' · ' + states.get(state, '쉬는 중')
        s += (f'<section class="agent {agent} link-{lamp} s-{"running" if state == "RUNNING" else "idle"}"><div class="agent-head">'
              f'<div class="agent-id"><span class="avatar">{agent[0].upper()}</span><div><strong>{AGENT_LABEL[agent]}</strong>'
              f'<small>{e(roles[agent] + doing)}</small></div></div><span class="link-chip">'
              f'<i class="lamp lamp-{lamp}"></i>{e(lamp_label)}</span></div>'
              + scene(agent, state) + f'<div class="agent-bottom"><p class="status-line">{e(line)}</p>{why}</div></section>')
    return s + '</div>' + _minutes(log) + '</div></section>'


def minutes(conn, limit=24):
    """Rebuild the meeting minutes from stored records: consents, job starts and job results."""
    log = []
    for at, title, start, end in conn.execute("""SELECT a.created_at, n.title, a.start_number, a.end_number
            FROM novel_order_approvals a JOIN novel_orders o ON o.id=a.order_id JOIN novels n ON n.id=o.novel_id
            ORDER BY a.created_at DESC LIMIT ?""", (limit,)):
        scope = f'{start}화' if start == end else f'{start}~{end}화'
        log.append({'at': at, 'from': '나', 'to': '진행자', 'kind': 'order', 'text': f'《{title}》 {scope} 집필에 동의했습니다.'})
    rows = conn.execute("""SELECT r.started_at, j.updated_at, j.state, j.agent, n.task, e.number, v.title, j.id
            FROM novel_job_runs r JOIN engine_jobs j ON j.id=r.job_id JOIN novel_jobs n ON n.job_id=j.id
            JOIN novel_episodes e ON e.id=n.episode_id JOIN novels v ON v.id=e.novel_id
            ORDER BY r.started_at DESC LIMIT ?""", (limit,)).fetchall()
    from .novel_jobs import task_label
    for started, finished, state, agent, task, number, title, job_id in rows:
        name, work = AGENT_LABEL.get(agent, agent), task_label(task)
        log.append({'at': started, 'from': '진행자', 'to': name, 'kind': 'order',
                    'text': f'《{title}》 {number}화 · {work} 작업을 맡겼습니다.'})
        if state == 'SUCCEEDED':
            chars = conn.execute("""SELECT chars FROM novel_versions WHERE note LIKE ? ORDER BY created_at DESC LIMIT 1""",
                                 (f'%{job_id}%',)).fetchone()
            saved = f' {chars[0]:,}자를 저장했습니다.' if chars else ''
            log.append({'at': finished, 'from': name, 'to': '진행자', 'kind': 'report',
                        'text': f'《{title}》 {number}화 · {work} 작업을 마쳤습니다.{saved}'})
        elif state in ('FAILED', 'CANCELLED'):
            log.append({'at': finished, 'from': name, 'to': '진행자', 'kind': 'alert',
                        'text': f'《{title}》 {number}화 · {work} 작업을 끝내지 못했습니다. 자동 재시도는 하지 않습니다.'})
    log.sort(key=lambda item: item['at'] or 0, reverse=True)
    return log[:limit]


def share_bar(share):
    """Estimated per-episode usage split between the two subscriptions."""
    claude, codex = share['percent']['claude'], share['percent']['codex']
    return (f'<div class="share-bar" role="img" aria-label="예상 사용 비중 Claude {claude}%, Codex {codex}%">'
            f'<i class="share-claude" style="width:{claude}%"><span>Claude {claude}%</span></i>'
            f'<i class="share-codex" style="width:{codex}%"><span>Codex {codex}%</span></i></div>')


def roles_section(roles, form):
    """Role table: which AI plays each role, which roles are on, and the parallel cap (stage 2 settings)."""
    from .novel_departments import (DEPARTMENTS, MAX_PARALLEL, PARALLEL_SAFE, REQUIRED_ROLES, ROLE_LOAD, ROLES,
                                    load_share)
    from .novel_pipeline import CARD_ROLES, flow
    agents, enabled = roles['agents'], roles['enabled']
    share = load_share(agents, enabled)
    card_roles = {role for role, _ in flow(enabled)}           # the cards stage 3 would actually create
    by_cards = load_share(agents, card_roles)
    without_c2 = load_share(agents, card_roles - {'C2'}) if 'C2' in card_roles else None
    rows = ''
    for dept, dept_name in DEPARTMENTS:
        rows += f'<tr class="dept-row"><th colspan="4"><span class="dept dept-{dept}">{dept} · {e(dept_name)}</span></th></tr>'
        for role in (r for r in ROLES if r.dept == dept):
            pick = ''.join(f'<option value="{key}"{" selected" if agents[role.id] == key else ""}>{label}</option>'
                           for key, label in (('claude', 'Claude'), ('codex', 'Codex')))
            on = ('<span class="muted">필수</span>' if role.id in REQUIRED_ROLES else
                  f'<label class="inline"><input type="checkbox" name="on_{role.id}" value="yes"'
                  f'{" checked" if role.id in enabled else ""}> 사용</label>')
            load, when = ROLE_LOAD[role.id]
            rows += (f'<tr><td><strong>{role.id} {e(role.name)}</strong><small>{e(role.duty)}</small></td>'
                     f'<td class="load"><b>{load:g}</b><small>{e(when)}'
                     f'{" · 3단계 회차 카드" if role.id in CARD_ROLES else " · 아직 카드 없음"}</small></td>'
                     f'<td><select name="agent_{role.id}" aria-label="{role.id} 담당 AI">{pick}</select></td><td>{on}</td></tr>')
    caps = ''.join(f'<option value="{n}"{" selected" if roles["parallel"] == n else ""}>{n}개</option>'
                   for n in range(1, MAX_PARALLEL + 1))
    fields = (f'<div class="table-wrap"><table class="role-table"><thead><tr><th>역할</th><th>예상 부하</th><th>담당 AI</th>'
              f'<th>사용</th></tr></thead><tbody>{rows}</tbody></table></div>'
              f'<label for="pipeline-parallel">동시 실행 상한</label><select id="pipeline-parallel" name="parallel">{caps}</select>'
              f'<p class="hint">동시에 실행할 수 있는 것은 같은 원고를 읽는 검수 두 개({", ".join(sorted(PARALLEL_SAFE))})뿐입니다. '
              '동시에 돌려도 토큰은 줄지 않고, 같은 양을 더 빨리 씁니다. <strong>지금은 기존 실행 잠금에 맞춰 한 번에 하나씩만 실행</strong>하며, '
              '이 값은 모든 실행 경로가 같은 선점 규칙을 쓰게 된 뒤 병렬 실행을 켤 때 적용됩니다.</p>')
    return ('<div class="settings-card wide" id="studio-roles"><h3>부서·역할 배치</h3>'
            '<p class="hint">한 화를 만들 때 역할별로 쓰는 양을 추정해, 두 구독의 사용량이 비슷해지도록 묶은 기본값입니다. '
            '만드는 AI와 확인하는 AI는 서로 다르게 두었습니다. 예상 부하는 본문 한 화(약 6,500자) 집필을 10으로 둔 '
            '<strong>측정 전 가정</strong>입니다. 특히 통합 수정(C2)은 원고를 다시 쓰면 본문에 가까워질 수 있고, '
            '연속성 감사(E2)는 몇 화마다 돌리면 더 낮아집니다.</p>'
            '<p><strong>배치 추정</strong> · 켜 둔 역할을 모두 매 화 사용한다고 가정 (아직 카드가 없는 A1·A2·B1·E1·E2 포함)</p>'
            + share_bar(share) +
            f'<p><strong>3단계 회차 카드 기준</strong> · 실제로 만들 카드({"·".join(r for r in CARD_ROLES if r in card_roles)})를 모두 실행할 때</p>'
            + share_bar(by_cards)
            + (f'<p class="hint">통합 수정(C2)을 건너뛰는 회차라면 Claude {without_c2["percent"]["claude"]}% · '
               f'Codex {without_c2["percent"]["codex"]}%로 바뀝니다.</p>' if without_c2 else '') +
            '<p class="hint">두 막대 모두 추정이며 구독의 실제 사용 비중이 아닙니다. 다음 주문의 정확한 호출 횟수는 3단계 주문 화면에서 '
            '켜 둔 카드 기준으로 따로 계산해 보여 주고, 역할별 실제 사용 시간은 기록해 가중치를 고칩니다. '
            '문장 검수(D1)를 Codex에 둔 것은 교차 검토와 사용량 균형 때문이며, 한국어 문장 품질은 같은 원고로 직접 비교해 보고 정하세요.</p>'
            '<p class="hint">이 배치는 3단계 부서 파이프라인에서 쓰입니다. 지금의 제작 주문(혼자 쓰기·AI 팀)은 주문에서 고른 AI가 '
            '집필하고, 팀 회의실도 그 주문 기준으로 자리를 보여 줍니다.</p>'
            + form('studio-roles', fields, '배치 저장')
            + form('studio-roles', '<input type="hidden" name="reset" value="yes">', '균형 기본값으로 되돌리기')
            + '</div>')


def settings_page(usage, live_enabled, form, roles=None):
    used, limit = usage
    live = ('<span class="tone tone-done">허용됨</span> 이 서버는 실제 AI 호출을 할 수 있습니다.' if live_enabled else
            '<span class="tone tone-alert">꺼짐</span> 실제 AI 호출이 꺼진 상태로 열렸습니다. 서버를 실호출 허용으로 다시 열어야 집필할 수 있습니다.')
    fields = (f'<label for="studio-daily-limit">하루 AI 호출 한도 (0~{MAX_NOVEL_DAILY_LIMIT})</label>'
              f'<input id="studio-daily-limit" name="daily_limit" type="number" min="0" max="{MAX_NOVEL_DAILY_LIMIT}" value="{limit}" required>')
    return ('<section id="studio-settings"><div class="page-head"><div><div class="eyebrow">Settings</div><h2>설정</h2>'
            '<p class="hint">AI 호출은 내가 동의한 제작에서만, 하루 한도 안에서만 일어납니다.</p></div></div>'
            f'<div class="settings-grid"><div class="settings-card"><h3>오늘 사용량</h3><p class="big">{used} / {limit}회</p>'
            f'<p>남은 호출 <strong>{max(0, limit - used)}회</strong>'
            + (' · 오늘 이미 쓴 횟수도 한도에 들어갑니다. 더 쓰려면 한도를 사용한 횟수보다 크게 정하세요.'
               if used and used >= limit else '') + '</p>'
            '<p class="hint">한국 시간 자정에 다시 0부터 셉니다. 혼자 쓰기는 회차당 1회, AI 팀은 회차당 2회 호출합니다.</p>'
            + form('studio-limit', fields, '한도 저장') +
            '</div><div class="settings-card"><h3>실제 AI 호출</h3>'
            f'<p>{live}</p><p class="hint">제작을 시작할 때마다 호출 횟수·시간을 확인하고 한 번 동의합니다. '
            '자동 재시도, 자동 요약·검토는 하지 않습니다.</p></div>'
            + (roles_section(roles, form) if roles else '') + '</div></section>')
