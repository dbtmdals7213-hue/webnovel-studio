"""Server-rendered web-novel pages. Presentation only: every change goes through dashboard POST + novel.py."""
from urllib.parse import quote
from . import novel
from .workspace_ui import e, fmt_time

MESSAGES = {
    'limit': '웹소설 일일 호출 한도를 저장했습니다.',
    'roles': '부서·역할 배치를 저장했습니다.',
    'fact-add': '기록을 추가했습니다. 확인한 뒤 승인하면 다음 화에 넘어갑니다.',
    'fact-decide': '기록 상태를 바꿨습니다.',
    'fact-ai': 'AI 기록 후보 만들기를 시작했습니다.',
    'novel': '작품을 만들었습니다. 첫 회차를 추가해 보세요.',
    'episode': '회차를 추가했습니다.',
    'renamed': '제목을 바꿨습니다.',
    'start-failed': '요청은 저장했지만 바로 시작하지 못했습니다. 아래 상태를 확인하고 동의 후 다시 시작하세요.',
    'saved': '원고를 새 버전으로 저장했습니다.',
    'same': '변경된 내용이 없어 새 버전을 만들지 않았습니다.',
    'restored': '선택한 버전을 새 버전으로 복원했습니다. 이전 기록은 그대로 남아 있습니다.',
    'confirmed': '이 버전을 회차 원고로 확정했습니다. 다음은 요약을 만들고 승인하세요.',
    'confirm-same': '이미 확정된 버전입니다.',
    'summary': '요약 초안을 저장했습니다. 내용을 확인한 뒤 승인하면 다음 화 입력에 들어갑니다.',
    'approved': '요약을 승인했습니다. 다음 화의 AI 집필 입력에 자동으로 들어갑니다.',
    'approve-same': '이미 승인된 요약입니다.',
    'unarchived': '설정을 새 버전으로 복구했습니다. 이전 이력은 그대로 있습니다. 회차의 AI 입력 미리보기에서 다시 선택하세요.',
    'unarchive-same': '이미 사용 중인 설정입니다.',
    'synopsis': '누적 줄거리 초안을 저장했습니다. 내용을 확인한 뒤 승인하세요.',
    'synopsis-approved': '누적 줄거리를 승인했습니다. 다음 화 집필 입력에 들어갑니다.',
    'synopsis-same': '이미 승인된 누적 줄거리입니다.',
    'thread': '복선 상태를 기록했습니다.',
    'thread-same': '현재 상태와 같아 새로 기록하지 않았습니다.',
}

def _hidden(name, value):
    return f'<input type="hidden" name="{e(name)}" value="{e(value)}">'

def _progress(chars, target):
    pct = min(100, round(chars * 100 / target)) if target else 0
    return f'<div class="meter" title="{chars:,} / {target:,}자"><span style="width:{pct}%"></span></div>'

def _no_space(text):
    return sum(1 for ch in text if not ch.isspace())

def novels_page(items, form):
    s = ('<section id="novels"><div class="page-head"><div><div class="eyebrow">My library</div><h2>내 서재</h2>'
         '<p class="hint">만든 소설이 책장처럼 모입니다. 책을 열면 회차를 읽고, 다 읽으면 이어서 더 쓸 수 있습니다. '
         '원고는 덮어쓰지 않고 항상 새 버전으로 저장됩니다.</p></div>'
         '<div class="head-actions"><a class="button" href="/#create-novel-order">＋ 새 소설 쓰기</a></div></div>')
    if not items:
        s += ('<div class="empty"><strong>서재가 비어 있습니다</strong><p>홈에서 읽고 싶은 이야기를 한 문장으로 적으면 '
              '첫 책이 여기에 꽂힙니다.</p><a class="button" href="/#create-novel-order">새 소설 쓰기</a></div>')
    else:
        s += '<div class="novel-grid">'
        for item in items:
            planned = item.get('expected_final')
            share = min(100, round(item['episodes'] * 100 / planned)) if planned else None
            plan = (f'<span class="shelf-progress" title="예상 {planned}화 중 {item["episodes"]}화">'
                    f'<i style="width:{share}%"></i></span><small>{item["episodes"]} / 예상 {planned}화</small>'
                    if planned else f'<small>{item["episodes"]}화 · 완결 회차 미정</small>')
            s += (f'<div data-reading-book="{e(item["id"])}"><a class="novel-card" href="/novel?id={e(item["id"])}"><div class="novel-cover">{e(item["title"][:1])}</div>'
                  f'<div class="novel-info"><strong>{e(item["title"])}</strong>'
                  f'<small>{e(item["genre"] or "장르 미정")} · {item["total_chars"]:,}자</small>{plan}'
                  + (f'<p>{e(item["logline"][:90])}</p>' if item['logline'] else '') +
                  f'<time>최근 수정 {e(fmt_time(item["updated_at"]))}</time></div></a></div>')
        s += '</div>'
    fields = ('<input name="title" maxlength="120" placeholder="작품 제목 (예: 나혼자만 만렙)" required>'
              '<input name="genre" maxlength="40" placeholder="장르 (예: 현대 판타지)">'
              '<input name="logline" maxlength="500" placeholder="한 줄 소개 (선택)">')
    s += ('<details class="more-settings"><summary>AI 없이 직접 쓸 작품 만들기</summary>'
          '<div class="novel-create">' + form('novel-create', fields, '＋ 빈 작품 만들기') + '</div></details>')
    return s + '</section>'

def _rename(form, action, key, ident, current, label):
    required = ' required' if action == 'novel-rename' else ''
    fields = (_hidden(key, ident) + f'<label>{label} <input name="title" maxlength="{novel.MAX_TITLE}" '
              f'value="{e(current)}"{required}></label>')
    return f'<details class="rename"><summary>제목 바꾸기</summary>{form(action, fields, "제목 저장")}</details>'


def novel_page(info, episodes, next_no, form, order=None, *, continuation="", page=1):
    total = sum(ep['chars'] for ep in episodes)
    if continuation:
        order_link = '<a class="button" href="#extend">이어서 작업하기</a> '
    elif order is None:
        order_link = ''
    elif order['state'] in ('DONE', 'ENDED'):
        order_link = f'<a class="button" href="/novel-order?id={e(order["id"])}#extend">이어서 더 만들기</a> '
    else:
        order_link = f'<a class="button" id="extend" href="/novel-order?id={e(order["id"])}">이어서 작업하기 · 제작 진행 보기</a> '
    s = (f'<section id="novel"><p class="crumbs"><a href="/novels">웹소설 작품</a> / {e(info["title"])}</p>'
         f'<div class="page-head"><div><div class="eyebrow">{e(info["genre"] or "작품")}</div><h2>{e(info["title"])}</h2>'
         + (f'<p class="hint">{e(info["logline"])}</p>' if info['logline'] else '') +
         f'</div><div class="head-actions">{order_link}'
         + ('<a class="button secondary" href="#batch-revision">선택 회차 AI 수정</a> ' if any(ep['version'] for ep in episodes) else '')
         + f'<a class="button secondary" href="/bible?id={e(info["id"])}">설정집</a> '
         f'<a class="button secondary" href="/novel-memory?id={e(info["id"])}">연재 기억</a> '
         f'<a class="button secondary" href="/novel-export?id={e(info["id"])}">전체 내보내기 (.md)</a></div></div>'
         + _rename(form, 'novel-rename', 'novel_id', info['id'], info['title'], '작품 제목') +
         f'<div class="count-chips"><span><small>회차</small><strong>{len(episodes)}</strong></span>'
         f'<span><small>총 글자 수</small><strong>{total:,}</strong></span>'
         f'<span><small>회차 목표</small><strong>{info["target_chars"]:,}</strong></span></div>')
    plan_field = (_hidden('novel_id', info['id']) + '<label>예상 완결 회차 (선택) '
                  f'<input name="expected_final" type="number" min="1" max="9999" value="{info.get("expected_final") or ""}"></label>')
    s += form('novel-plan', plan_field, '연재 계획 저장')
    saved = [ep for ep in episodes if ep['version']]
    if saved:
        from uuid import uuid4
        choices = ''.join(f'<label><input type="checkbox" name="episode_id" value="{e(ep["id"])}"> '
                          f'{ep["number"]}화 {e(ep["title"])}</label><br>' for ep in saved)
        revision_fields = (
            _hidden('novel_id', info['id']) + _hidden('request_id', uuid4().hex)
            + '<fieldset><legend>수정할 회차 (최대 30개)</legend>'
              '<div class="field-row"><label>시작 화 <input type="number" name="range_start" min="1" max="9999" placeholder="예: 31"></label>'
              '<label>끝 화 <input type="number" name="range_end" min="1" max="9999" placeholder="예: 60"></label></div>'
              '<p class="hint">범위를 입력하면 그 안의 원고를 한 번에 선택합니다. 체크한 회차도 함께 포함됩니다.</p>'
            + f'<details><summary>회차 직접 선택</summary><div style="max-height:15rem;overflow:auto">{choices}</div></details></fieldset>'
            + '<label><input type="checkbox" name="use_bible" value="yes" checked> 최신 설정집 참고</label>'
            + '<label>공통 수정 방향 <textarea name="direction" rows="4" maxlength="2000"></textarea></label>'
            + '<label>수정할 AI <select name="agent"><option value="codex">Codex</option>'
              '<option value="claude">Claude</option></select></label>'
            + '<label><input type="checkbox" name="consent" value="yes"> 선택한 회차당 AI 호출 1회에 동의하고 바로 실행합니다.</label>')
        s += ('<details id="batch-revision"><summary>선택 회차 AI 수정</summary>'
              '<p class="hint">수정 작업을 등록한 뒤 회차별로 실행과 결과를 확인할 수 있습니다.</p>'
              + form('novel-batch-revise', revision_fields, '선택 회차 수정 요청 등록 · 동의 시 실행') + '</details>')
    s += continuation + '<h3 class="sub" id="episode-list">회차 목록</h3>'
    page_count = max(1, (len(episodes) + 29) // 30)
    page = min(max(1, page), page_count)
    if not episodes:
        fields = (_hidden('novel_id', info['id']) + _hidden('expected_number', next_no)
                  + _hidden('entry', 'write'))
        s += form('episode-create', fields, 'AI로 첫 화 쓰기')
    else:
        s += '<div class="episode-list">'
        for ep in episodes[(page-1)*30:page*30]:
            progress = ep.get('progress') or {}
            destination = 'novel-read' if ep['version'] else 'episode'
            label = progress.get('label', '읽기' if ep['version'] else 'AI로 원고 쓰기')
            tone = progress.get('tone', 'idle')
            s += (f'<a class="episode-row" href="/{destination}?id={e(ep["id"])}">'
                  f'<span class="ep-no">{ep["number"]}화</span><span class="ep-title">{e(ep["title"])}</span>'
                  f'<span class="ep-chars">{ep["chars"]:,}자{" · v" + str(ep["version"]) if ep["version"] else ""}'
                  f'{_progress(ep["chars"], info["target_chars"])}</span>'
                  f'<span class="tone tone-{e(tone)}">{e(label)}</span><time>{e(fmt_time(ep["updated_at"]))}</time></a>')
        s += '</div>'
        if page_count > 1:
            nav = ''.join(
                f'<a class="button secondary" href="/novel?id={e(info["id"])}&amp;page={n}#episode-list"'
                f'{" aria-current=page" if n == page else ""}>{(n-1)*30+1}–{min(n*30,len(episodes))}</a> '
                for n in range(1, page_count+1))
            s += '<nav aria-label="회차 목록 페이지">' + nav + '</nav>'
        fields = (_hidden('novel_id', info['id']) + _hidden('expected_number', next_no)
                  + f'<span class="ep-next">{next_no}화</span><input name="title" maxlength="120" placeholder="부제 (선택)" aria-label="회차 부제 (선택)">')
        s += '<div class="episode-create">' + form('episode-create', fields, '회차 추가') + '</div>'
    delete_fields = (_hidden('novel_id', info['id'])
                     + '<label>확인할 작품 제목 <input name="confirmation" maxlength="120" required></label>')
    s += ('<details class="rename"><summary>작품 삭제</summary>'
          '<p>이 작품의 회차, 원고 이력, 설정, 요약, AI 결과를 영구 삭제합니다.</p>'
          + form('novel-delete', delete_fields, '작품 영구 삭제') + '</details>')
    return s + '</section>'

FLOW_STEPS = ('원고 쓰기', '회차 확정', '다음 화로')


def flow_steps(progress):
    """Write → confirm → approve summary → next episode, with the current step highlighted."""
    out = '<ol class="flow-steps">'
    for i, label in enumerate(FLOW_STEPS):
        state = 'done' if i < progress['step'] or progress['step'] == 3 else 'current' if i == progress['step'] else ''
        out += f'<li class="{state}"><span>{i + 1}</span>{label}</li>'
    if progress['step'] < 3:
        out += f'<li class="next-hint"><a href="{e(progress["href"])}">지금 할 일: {e(progress["label"])} →</a></li>'
    else:
        out += '<li class="next-hint">이 회차는 완료됐습니다. 다음 화를 이어 쓰세요.</li>'
    return out + '</ol>'


_ACTIVITY_ICON = {'save': '✎', 'confirm': '✓', 'approve': '★', 'job': 'AI', 'synopsis': '≡', 'thread': '⌁'}


def activity_section(activity):
    """Recent web-novel activity: saves, confirmations, summary approvals, finished AI jobs."""
    s = ('<section id="novel-activity"><div class="focus-head"><div><div class="eyebrow">Recent activity</div>'
         '<h2>최근 활동</h2></div></div>')
    if not activity:
        return s + '<p class="hint">아직 활동이 없습니다. 원고를 저장하거나 회차를 확정하면 여기에 쌓입니다.</p></section>'
    s += '<ol class="activity-list">'
    for item in activity:
        s += (f'<li><a class="activity-row" href="{e(item["href"])}">'
              f'<span class="activity-icon tone-{e(item["tone"])}" aria-hidden="true">{_ACTIVITY_ICON.get(item["kind"], "•")}</span>'
              f'<span class="activity-main"><strong>{e(item["label"])}</strong>'
              + (f'<small>{e(item["novel"])} · {e(item["detail"])}</small></span>' if item['kind'] == 'synopsis' else
                 f'<small>{e(item["novel"])} · {item["number"]}화 {e(item["episode"])} · {e(item["detail"])}</small></span>') +
              f'<time>{e(fmt_time(item["at"]))}</time><span class="activity-go">열기 →</span></a></li>')
    return s + '</ol></section>'


def home(items, usage, agents, activity=()):
    """Web-novel home: the next action for each novel, recent activity and the AI desks."""
    used, limit = usage
    pending = sum(1 for item in items if item['next']['step'] < 3)
    s = ('<div class="welcome"><div><div class="eyebrow">Web novel studio</div><h1>오늘의 연재 작업실</h1>'
         '<p class="muted">작품마다 다음에 할 일을 모았습니다. 원고는 덮어쓰지 않고, AI는 승인한 작업만 실행합니다.</p></div>'
         '<a class="button" href="/novels">＋ 새 작품</a></div>')
    s += (f'<div class="metrics"><div class="metric"><small>작품</small><strong>{len(items)}</strong></div>'
          f'<div class="metric{" act" if pending else ""}"><small>할 일이 있는 작품</small><strong>{pending}</strong></div>'
          f'<div class="metric"><small>오늘 AI 호출 (한국 시간)</small><strong>{used}<span class="muted" style="font-size:14px"> / {limit}</span></strong></div></div>')
    s += '<section id="novel-home"><div class="focus-head"><div><div class="eyebrow">Next up</div><h2>다음에 할 일</h2></div><a href="/novels">작품 목록 →</a></div>'
    if not items:
        s += ('<div class="empty"><strong>첫 작품을 만들어 보세요</strong><p>제목만 정하면 회차를 쓰고, 확정하고, 요약을 넘기며 연재를 이어갈 수 있습니다.</p>'
              '<a class="button" href="/novels">작품 만들기</a></div>')
    for item in items:
        nxt = item['next']
        where = f'{nxt["number"]}화 {e(nxt["title"])}' if nxt['title'] else f'{nxt["number"]}화'
        s += (f'<div class="home-row"><span class="novel-cover small">{e(item["title"][:1])}</span>'
              f'<span class="home-title"><strong>{e(item["title"])}</strong><small>{e(item["genre"] or "장르 미정")} · {item["episodes"]}화 · {item["total_chars"]:,}자</small></span>'
              f'<span class="home-where">{where}</span>'
              f'<a class="home-task tone tone-{nxt["tone"]}" href="{e(nxt["href"])}">{e(nxt["label"])}</a></div>')
    s += '</section>'
    s += activity_section(activity)
    from .workspace_ui import scene, AGENT_NAME, SCENE_STATE
    states = {'QUEUED': '승인 대기', 'RUNNING': '작업 중', 'SUCCEEDED': '완료', 'FAILED': '실패', 'CANCELLED': '취소'}
    s += ('<div class="room"><div class="room-head"><div><div class="eyebrow">AI team room</div><h2>AI 팀 작업실</h2>'
          '<p class="muted">웹소설 AI 작업의 최근 상태입니다. CLI 연결 상태와는 별개입니다.</p></div></div><div class="agent-grid">')
    for agent, caption in (('claude', '집필·퇴고 기본 담당'), ('codex', '검토·요약·설정 정리 기본 담당')):
        job = agents.get(agent)
        status = states.get(job['state'], job['state']) if job else '등록된 작업 없음'
        mode = SCENE_STATE.get(job['state'], 'idle') if job else 'idle'
        line = (f'{job["novel"][:24]} · {job["number"]}화 · {job["task"]}' if job else '다음 작업을 기다리고 있어요')
        link = f'<a href="/novel-job?id={e(job["id"])}">작업 보기 →</a>' if job else '<a href="/novels">작품으로 →</a>'
        s += (f'<section class="agent {agent} s-{mode}"><div class="agent-head"><div class="agent-id"><span class="avatar">{agent[0].upper()}</span>'
              f'<div><strong>{AGENT_NAME[agent]}</strong><small>{caption}</small></div></div><span class="state-chip">{e(status)}</span></div>'
              + scene(agent, job['state'] if job else None) +
              f'<div class="agent-bottom"><p class="status-line">{e(line)}</p>{link}</div></section>')
    return s + '</div></div>'


def _series_panel(ep, latest, series, form):
    """Confirmation + approved-summary status for one episode (step 4)."""
    confirmed, summary = series.get('confirmed'), series.get('summary')
    s = '<div class="series-box"><h3>연재 진행</h3>'
    if confirmed:
        s += (f'<p><span class="tone tone-done">v{confirmed["version"]} 확정</span> '
              f'<small>{e(fmt_time(confirmed["confirmed_at"]))}</small></p>')
        if latest > confirmed['version']:
            s += f'<p class="hint warn-text">확정 후 v{latest}까지 수정했습니다. 최신 원고를 쓰려면 다시 확정하세요.</p>'
    else:
        s += '<p><span class="tone tone-idle">미확정</span></p>'
    if latest and (not confirmed or confirmed['version'] != latest):
        s += form('episode-confirm', _hidden('episode_id', ep['id']) + _hidden('version', latest), f'v{latest}을 회차 원고로 확정')
    s += '<details><summary>회차 요약 (선택)</summary>'
    if summary:
        s += ('<p class="series-summary"><strong>승인된 요약</strong> '
              + (f'<span class="tone tone-alert">이전 버전 기준 v{summary["source_version"]}</span>' if summary['stale']
                 else f'<span class="tone tone-done">v{summary["source_version"]} 기준</span>') +
              f'<br><small>{e(summary["content"][:90])}{"…" if len(summary["content"]) > 90 else ""}</small></p>')
    else:
        s += '<p class="hint">필요할 때 요약을 만들고 상세 AI 도구에서 활용할 수 있습니다.</p>'
    return s + f'<a href="/episode-summary?id={e(ep["id"])}">요약 관리 →</a></details></div>'


def summary_page(info, ep, summaries, versions, reference, form, *, warning='', draft='', draft_version=None):
    """Summary drafts (AI or human) for one episode; a human approves exactly one."""
    eid = e(ep['id'])
    s = (f'<section id="summary"><p class="crumbs"><a href="/novels">웹소설 작품</a> / <a href="/novel?id={e(info["id"])}">{e(info["title"])}</a> / '
         f'<a href="/episode?id={eid}">{ep["number"]}화 {e(ep["title"])}</a> / 요약</p>'
         '<div class="page-head"><div><div class="eyebrow">Episode summary</div><h2>회차 요약</h2>'
         '<p class="hint">사람이 승인한 요약만 다음 화의 AI 집필 입력에 들어갑니다. 요약은 만든 원고 버전을 기억하고, '
         '요약은 확정본을 기준으로 비교합니다. 확정본이 없으면 최신 원고를 기준으로 비교합니다.</p></div>'
         + (f'<div class="head-actions"><a class="button secondary" href="/novel-context?id={eid}&amp;task=summary&amp;version={reference}">AI로 요약 초안 만들기</a></div>' if reference else '')
         + '</div>')
    if warning:
        s += f'<p class="msg warn" role="alert">{e(warning)}</p>'
    if not reference:
        return s + '<div class="empty"><strong>저장된 원고가 없습니다</strong><p>원고를 먼저 저장하세요.</p></div></section>'
    s += f'<p class="hint">현재 기준 원고: <strong>v{reference}</strong> (확정본이 있으면 확정본, 없으면 최신 저장본)</p>'
    options = ''.join(f'<option value="{v["version"]}"{" selected" if v["version"] == (draft_version or reference) else ""}>v{v["version"]} · {v["chars"]:,}자</option>'
                      for v in versions)
    fields = (_hidden('episode_id', ep['id']) +
              f'<label class="block">요약한 원고 버전 <select name="source_version">{options}</select></label>'
              f'<label class="block">요약 내용 (최대 3,000자) <textarea name="content" rows="6" class="ctx-input" required>\n{e(draft)}</textarea></label>')
    s += '<details class="job-box"' + (' open' if draft or not summaries else '') + '><summary>직접 요약 쓰기</summary>' + form('summary-save', fields, '요약 초안 저장') + '</details>'
    if not summaries:
        s += '<p class="hint">아직 요약 초안이 없습니다.</p>'
    for item in summaries:
        badges = (f'<span class="tag">{"AI 초안" if item["origin"] == "ai" else "직접 작성"}</span> '
                  + (f'<span class="tone tone-alert">이전 버전 기준 v{item["source_version"]}</span>' if item['stale']
                     else f'<span class="tone tone-idle">v{item["source_version"]} 기준</span>')
                  + (' <span class="tone tone-done">승인됨</span>' if item['approved'] else ''))
        s += (f'<article class="summary-card{" approved" if item["approved"] else ""}"><div class="summary-head">{badges}'
              f'<small>{e(fmt_time(item["created_at"]))}</small></div><pre class="manuscript">\n{e(item["content"])}</pre>')
        if not item['approved']:
            s += form('summary-approve', _hidden('episode_id', ep['id']) + _hidden('summary_id', item['id']), '이 요약 승인')
        s += '</article>'
    return s + '</section>'


def episode_page(info, ep, current, versions, form, *, viewing=None, draft=None, warning='', series=None):
    """Editor for the latest version; `viewing` shows an older version read-only; `draft` keeps unsaved text after a conflict."""
    latest = current['version'] if current else 0
    s = (f'<section id="episode"><p class="crumbs"><a href="/novels">웹소설 작품</a> / <a href="/novel?id={e(info["id"])}">{e(info["title"])}</a> / {ep["number"]}화</p>'
         f'<div class="page-head"><div><div class="eyebrow">{ep["number"]}화 · {e(novel.STATUS.get(ep["status"], ep["status"]))}</div><h2>{e(ep["title"] or str(ep["number"]) + "화")}</h2></div>'
         f'<div class="head-actions"><a class="button" href="/novel-write?id={e(ep["id"])}">AI로 이 화 쓰기</a> '
         f'<a class="button secondary" href="/novel-context?id={e(ep["id"])}">상세 AI 도구</a> '
         f'<a class="button secondary" href="/episode-facts?id={e(ep["id"])}">작품 기억 기록</a>'
         + (f'<a class="button secondary" href="/episode-export?id={e(ep["id"])}">이 회차 내보내기 (.md)</a>' if current else '') +
         '</div></div>'
         + _rename(form, 'episode-rename', 'episode_id', ep['id'], ep['title'], f'{ep["number"]}화 부제 (선택)'))
    if warning:
        s += f'<div class="msg warn" role="alert">{e(warning)}</div>'
    if current:
        s += (f'<p><a class="button" href="/novel-context?id={e(ep["id"])}&amp;task=revise&amp;version={latest}">'
              'AI에 수정 요청</a> · 결과를 확인한 뒤 새 버전으로 저장할 수 있습니다.</p>')
    s += ('<details><summary>회차 삭제</summary>'
          '<p class="hint">마지막 회차를 목록에서 제거합니다. 저장된 원고는 내부에 보관됩니다.</p>'
          + form('episode-delete', _hidden('episode_id', ep['id'])
                 + '<label>확인 <input name="confirmation" placeholder="DELETE" required></label>', '회차 삭제 확인')
          + '</details>')
    progress = (series or {}).get('progress')
    if progress:
        s += flow_steps(progress)
    s += '<div class="editor-layout"><div class="editor-main">'
    if viewing and viewing['version'] != latest:
        s += (f'<div class="old-banner"><strong>v{viewing["version"]} 보기 (읽기 전용)</strong>'
              f'<span>{viewing["chars"]:,}자 · {e(fmt_time(viewing["created_at"]))}</span>'
              f'<a href="/episode?id={e(ep["id"])}">최신 원고 편집으로 →</a></div>'
              f'<pre class="manuscript">{e(viewing["content"])}</pre>'
              + form('episode-restore', _hidden('episode_id', ep['id']) + _hidden('version', viewing['version']) + _hidden('base_version', latest),
                     f'v{viewing["version"]}을 새 버전으로 복원'))
    else:
        text = draft if draft is not None else (current['content'] if current else '')
        stats = (f'{len(text):,}자 (공백 제외 {_no_space(text):,}자) · 목표 {info["target_chars"]:,}자'
                 + (f' · 현재 v{latest}' if latest else ' · 아직 저장된 원고 없음'))
        fields = (_hidden('episode_id', ep['id']) + _hidden('base_version', latest) +
                  f'<label class="editor-label" for="manuscript">원고 <span class="muted">{stats}</span></label>'
                  f'<textarea id="manuscript" name="content" class="manuscript-input" maxlength="{novel.MAX_MANUSCRIPT}" rows="26" required>\n{e(text)}</textarea>'  # HTML drops one leading newline; keep the text's own
                  '<div class="editor-foot"><input name="note" maxlength="200" placeholder="버전 메모 (선택, 예: 전투 장면 보강)">'
                  '<small class="hint">글자 수는 저장 후 갱신됩니다. 내용이 바뀌면 새 버전이 생기며 이전 버전은 남습니다. 최대 25,000자이며 전송 한도는 256KB입니다. 이모지가 많으면 전송 한도에 먼저 도달할 수 있습니다.</small></div>')
        s += form('episode-save', fields, '새 버전으로 저장')
    s += '</div><aside class="version-panel">'
    if series is not None:
        s += _series_panel(ep, latest, series, form)
    s += '<h3>버전 기록</h3>'
    if not versions:
        s += '<p class="hint">아직 저장된 버전이 없습니다.</p>'
    confirmed_no = (series or {}).get('confirmed', {}) or {}
    for v in versions:
        is_latest = v['version'] == latest
        is_viewing = viewing is not None and v['version'] == viewing['version']
        label = novel.SOURCES.get(v['source'], v['source'])
        badge = '확정' if v['version'] == confirmed_no.get('version') else ('최신' if is_latest else label)
        s += (f'<a class="version-row{" current" if is_latest else ""}{" viewing" if is_viewing else ""}" href="/episode?id={e(ep["id"])}' + ('' if is_latest else f'&amp;v={v["version"]}') + '">'
              f'<strong>v{v["version"]}</strong><span class="tone tone-{"done" if is_latest or badge == "확정" else "idle"}">{e(badge)}</span>'
              f'<small>{v["chars"]:,}자 · {e(fmt_time(v["created_at"]))}</small>'
              + (f'<small class="note">{e(v["note"])}</small>' if v['note'] else '') + '</a>')
    return s + '</aside></div></section>'

def download_name(filename):
    """RFC 5987 Content-Disposition value with an ASCII fallback."""
    safe = ''.join(ch if ch.isalnum() or ch in '._-' else '_' for ch in filename if ord(ch) < 128) or 'novel.md'
    return f"attachment; filename=\"{safe}\"; filename*=UTF-8''{quote(filename)}"
