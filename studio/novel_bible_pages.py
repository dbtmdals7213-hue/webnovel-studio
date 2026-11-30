"""Story bible and input preview screens (presentation only)."""
import time
from uuid import uuid4

from . import novel, novel_bible, novel_context, novel_continuity, novel_jobs, novel_series, novel_orders
from .engine import MAX_NOVEL_DAILY_LIMIT
from .novel_pages import _hidden
from .workspace_ui import e, fmt_time, scene


def _textarea(name, value, rows, cls=''):
    # HTML drops one leading newline after <textarea>; the extra LF keeps the text's own.
    return f'<textarea name="{name}" rows="{rows}" class="{cls}">\n{e(value)}</textarea>'


def _crumbs(info, *tail):
    links = [f'<a href="/novels">웹소설 작품</a>', f'<a href="/novel?id={e(info["id"])}">{e(info["title"])}</a>']
    return '<p class="crumbs">' + ' / '.join(links + list(tail)) + '</p>'


def bible(info, items, form, *, versions=(), draft=None, warning=''):
    nid = e(info['id'])
    current = versions[0] if versions else {}
    item = draft or current
    item_id = item.get('id') or uuid4().hex
    s = ('<section id="bible">' + _crumbs(info, '설정집') +
         '<div class="page-head"><div><div class="eyebrow">Story bible</div><h2>설정집</h2>'
         '<p class="hint">인물·세계관·설정·복선·확정 사실을 정리합니다. 수정하면 이전 내용은 이력으로 남고, '
         '삭제 대신 보관함으로 옮깁니다.</p></div>'
         f'<div class="head-actions"><a class="button secondary" href="/bible?id={nid}">＋ 새 항목</a></div></div>')
    if warning:
        s += f'<p class="msg warn" role="alert">{e(warning)}</p>'
    s += '<div class="bible-layout"><nav class="bible-list" aria-label="설정 항목">'
    for archived, heading in ((False, '사용 중'), (True, '보관함')):
        entries = [x for x in items if bool(x['archived']) == archived]
        s += f'<h3>{heading} <span class="muted">{len(entries)}</span></h3>'
        if not entries:
            s += '<p class="hint">' + ('아직 항목이 없습니다.' if not archived else '보관한 항목이 없습니다.') + '</p>'
        for entry in entries:
            active = ' active' if entry['id'] == item_id else ''
            s += (f'<a class="bible-item{active}{" archived" if archived else ""}" href="/bible?id={nid}&amp;item={e(entry["id"])}">'
                  f'<span class="tag tag-{e(entry["category"])}">{e(novel_bible.CATEGORIES[entry["category"]])}</span>'
                  f'<span class="bible-title">{e(entry["title"])}</span><small>v{entry["revision"]}</small></a>')
    s += '</nav><div class="bible-main">'
    if draft and current.get('archived'):
        s += ('<p class="hint">이 항목은 보관되어 수정할 수 없습니다. 입력한 내용은 아래에 남아 있습니다.</p>'
              '<label class="block">저장하지 못한 내용 ' + _textarea('unsaved', draft['content'], 8, 'bible-input') + '</label>')
    hidden = (_hidden('novel_id', nid) + _hidden('item_id', item_id)
              + _hidden('revision', item.get('revision', 0)))
    if current.get('archived') and not draft:
        s += f'<h3 class="editor-title">{e(current["title"])} <span class="muted">보관됨</span></h3><p class="hint">보관된 항목은 수정하거나 AI 입력에 넣을 수 없습니다. 아래 이력에서 내용을 확인할 수 있습니다.</p>'
    if current.get('archived'):
        restore_fields = (_hidden('novel_id', nid) + _hidden('item_id', item_id)
                          + _hidden('revision', current['revision']))
        s += ('<div class="job-box unarchive-box">' + form('bible-unarchive', restore_fields, f'보관 해제 (v{current["revision"] + 1}로 복구)') +
              '<p class="hint">마지막 내용을 새 버전으로 되살립니다. 이전 이력은 지워지지 않습니다. '
              '복구 후 회차의 AI 입력 미리보기에서 다시 선택해야 AI 입력에 들어갑니다.</p></div>')
    if not current.get('archived'):
        heading = f'{e(current["title"])} 편집 <span class="muted">v{current["revision"]}</span>' if current else '새 설정 항목'
        s += f'<h3 class="editor-title">{heading}</h3>'
        options = ''.join(
            f'<option value="{key}"{" selected" if item.get("category") == key else ""}>{label}</option>'
            for key, label in novel_bible.CATEGORIES.items())
        fields = (hidden + '<div class="field-row">'
                  f'<label class="block">분류 <select name="category">{options}</select></label>'
                  f'<label class="block grow">이름 <input name="title" required maxlength="{novel.MAX_TITLE}" '
                  f'value="{e(item.get("title", ""))}" placeholder="예: 서진우 / 레벨 제한 / 3화 왼팔 부상"></label></div>'
                  '<label class="block">설정 내용 ' + _textarea('content', item.get('content', ''), 12, 'bible-input') + '</label>'
                  '<p class="hint">최대 7,000자, 전송 한도 64KB. 같은 내용으로 다시 저장하면 새 이력이 생기지 않습니다.</p>')
        s += form('bible-save', fields, '설정 저장')
        if current:
            if draft and draft['revision'] != current['revision']:
                s += (f'<p><a href="/bible?id={nid}&amp;item={e(item_id)}">'
                      '최신 버전 편집을 열기 전에 입력한 내용을 복사하세요.</a></p>')
            archive_fields = (_hidden('novel_id', nid) + _hidden('item_id', item_id)
                              + _hidden('revision', current['revision']))
            s += '<div class="archive-form">' + form('bible-archive', archive_fields, '보관함으로 이동') + '</div>'
    if versions:
        s += '<h3 class="sub">수정 이력</h3>'
        for index, version in enumerate(versions):
            older = versions[index + 1] if index + 1 < len(versions) else None
            status = ' · 보관' if version['archived'] else (' · 보관 해제' if older and older['archived'] else '')
            s += (f'<details><summary>v{version["revision"]}{status} · '
                  f'{e(version["title"])} · {e(fmt_time(version["updated_at"]))}</summary><pre class="manuscript">\n'
                  f'{e(version["content"])}</pre></details>')
    return s + '</div></div></section>'


def _continuity_box(info, plan, candidates, chosen, opts):
    """C1: which accumulated synopsis and which open threads a draft would use, with every exclusion explained."""
    if plan is None:
        return ''
    opts = opts or {'use_synopsis': True, 'include_stale': False}
    memory = f'<a href="/novel-memory?id={e(info["id"])}">연재 기억</a>'
    s = _hidden('continuity_form', '1') + '<div class="handover continuity-box"><strong>장기 연속성 (집필 작업에 적용)</strong>'
    used, stale = plan['synopsis'], plan['stale']
    if used and not used.get('stale'):
        s += (f'<label class="check"><input type="checkbox" name="use_synopsis" value="1"{" checked" if opts["use_synopsis"] else ""}> '
              f'누적 줄거리 1~{used["through"]}화 사용 <span class="tone tone-done">사람 승인</span></label>')
        if plan['fallback']:
            s += '<p class="hint">최신 누적 줄거리가 이전 버전 기준이라, 문제없는 이전 누적 줄거리로 대체했습니다.</p>'
    elif used:
        s += (f'<label class="check"><input type="checkbox" name="use_synopsis" value="1"{" checked" if opts["use_synopsis"] else ""}> '
              f'누적 줄거리 1~{used["through"]}화 사용 <span class="tone tone-alert">이전 버전 기준 (이번만 포함)</span></label>')
    else:
        s += _hidden('use_synopsis', '1') + f'<p class="hint">적용할 승인 누적 줄거리가 없습니다. {memory}에서 만들 수 있습니다.</p>'
    if stale:
        changed = ', '.join(f'{n}화' for n in stale['changed']) or '범위 불일치'
        s += (f'<p class="hint warn-text">누적 줄거리 1~{stale["through"]}화는 근거가 바뀌어 기본 제외했습니다 (근거 변경: {changed}).</p>'
              f'<label class="check"><input type="checkbox" name="include_stale_synopsis" value="1"{" checked" if opts["include_stale"] else ""}> '
              '이번 작업에만 이전 버전 기준 누적 줄거리 포함</label>')
    if plan['omitted']:
        first, last = plan['omitted'][0], plan['omitted'][-1]
        s += f'<p class="hint">{first}~{last}화 요약은 최근 3화 제한으로 넣지 않습니다. 누적 줄거리를 갱신하면 반영됩니다.</p>'
    if candidates:
        left_out = [t for t in candidates if t['item']['id'] not in chosen]
        s += '<div class="thread-pick"><strong>미회수 복선</strong>'
        for t in candidates:
            where = f'{t["mark"]["number"]}화' if t['mark'] else '등장 화 미기록'
            badge = (' <span class="tone tone-act">복선 표시 확인 필요</span>' if t['needs_check'] else '')
            s += (f'<label class="check"><input type="checkbox" name="thread" value="{e(t["item"]["id"])}"'
                  f'{" checked" if t["item"]["id"] in chosen else ""}> {e(t["item"]["title"])} <small class="muted">{where} · '
                  f'{"메모" if t["mark"] and t["mark"]["note"] else "전체 내용"}</small>{badge}</label>')
        if left_out:
            s += f'<p class="hint">선택하지 않은 복선 {len(left_out)}개: {e(", ".join(t["item"]["title"] for t in left_out))}</p>'
        s += '</div>'
    return s + '<p class="hint">선택을 바꾸면 다시 미리 본 뒤 작업을 만드세요.</p></div>'


def _budget(result):
    """Stacked bar of where the input bytes go, against the model input limit."""
    limit = result['limit']
    bar = ''
    for key, count in result['sizes'].items():
        if count:
            bar += f'<span class="seg seg-{key}" style="width:{min(100, count * 100 / limit):.2f}%" title="{novel_context.LABELS[key]} {count:,}바이트"></span>'
    return f'<div class="budget{" over" if result["remaining"] < 0 else ""}">{bar}</div>'


def context(info, ep, items, selected, versions, form, *, task='draft', version='', instruction='',
            scene='', result=None, warning='', jobs=(), usage=(0, 0), handover=(), has_previous=False,
            plan=None, thread_candidates=(), thread_chosen=frozenset(), opts=None):
    s = ('<section id="context">' + _crumbs(info, f'<a href="/episode?id={e(ep["id"])}">{ep["number"]}화 {e(ep["title"])}</a>', 'AI 입력 미리보기') +
         '<div class="page-head"><div><div class="eyebrow">Input preview</div><h2>AI 입력 미리보기</h2>'
         '<p class="hint">AI에게 보낼 입력을 미리 만들어 크기를 확인합니다. 이 화면은 AI를 호출하지 않습니다.</p></div>'
         f'<div class="head-actions"><a class="button secondary" href="/bible?id={e(info["id"])}">설정집</a></div></div>')
    if warning:
        s += f'<p class="msg warn" role="alert">{e(warning)}</p>'
    fields = _hidden('episode_id', ep['id']) + '<div class="ctx-grid"><div class="ctx-main"><div class="field-row">'
    fields += '<label class="block">작업 <select name="task">'
    for key, label in novel_context.TASKS.items():
        fields += f'<option value="{key}"{" selected" if key == task else ""}>{label}</option>'
    fields += '</select></label><label class="block">대상 원고 (검토·퇴고·요약) <select name="version"><option value="">선택</option>'
    for entry in versions:
        number = str(entry['version'])
        fields += f'<option value="{number}"{" selected" if number == version else ""}>v{number} · {entry["chars"]:,}자</option>'
    fields += '</select></label></div>'
    fields += '<label class="block">이번 화 구상 또는 작업 지시 ' + _textarea('instruction', instruction, 6, 'ctx-input') + '</label>'
    fields += '<label class="block">직전 회차 마지막 장면 (집필용, 선택) ' + _textarea('scene', scene, 5, 'ctx-input') + '</label>'
    if has_previous:
        fields += ('<div><button type="submit" name="mode" value="scene" class="secondary small-btn">직전 화 끝부분 불러오기</button> '
                   '<small class="hint">확정본(없으면 최신본)의 마지막 약 1,500자를 위 칸에 채웁니다. 저장된 원고는 바뀌지 않습니다.</small></div>')
    fields += _continuity_box(info, plan, thread_candidates, thread_chosen, opts)
    if handover:
        fields += ('<div class="handover"><strong>집필 작업에 자동으로 들어가는 이전 회차 요약</strong>'
                   '<small class="hint"> 사람이 승인한 요약만 들어갑니다.</small><ul>')
        for item in handover:
            link = f'<a href="/episode-summary?id={e(item["episode_id"])}">{item["number"]}화 {e(item["title"])}</a>'
            if item['content'] is None:
                state = '<span class="tone tone-alert">승인된 요약 없음 · 들어가지 않음</span>'
            elif item['stale']:
                state = f'<span class="tone tone-act">이전 버전 기준 v{item["source_version"]} (현재 기준 v{item["reference"]}) · 들어가지 않음</span>'
            else:
                state = f'<span class="tone tone-done">포함 · v{item["source_version"]} 기준</span>'
            fields += f'<li>{link} {state}</li>'
        fields += '</ul></div>'
    fields += f'<p class="hint">전송 한도는 64KB입니다. 원고·이전 회차 자료는 합계 최대 {novel_context.MAX_HISTORY_BYTES:,}바이트, 설정집은 최대 {novel_orders.MAX_BIBLE_BYTES:,}바이트, 소설 전체 입력은 최대 {novel_context.MAX_PROMPT_BYTES:,}바이트입니다.</p></div>'
    fields += '<fieldset class="ctx-settings"><legend>관련 설정</legend>'
    active = [item for item in items if not item['archived']]
    if not active:
        fields += f'<p class="hint">설정이 없습니다. <a href="/bible?id={e(info["id"])}">설정집</a>에서 추가하세요.</p>'
    for item in active:
        checked = ' checked' if item['id'] in selected else ''
        fields += (f'<label class="check"><input type="checkbox" name="item" value="{e(item["id"])}"{checked}> '
                   f'<span class="tag tag-{e(item["category"])}">{e(novel_bible.CATEGORIES[item["category"]])}</span> {e(item["title"])}</label>')
    fields += ('<button type="submit" name="mode" value="save" class="secondary">이 회차의 선택 저장</button></fieldset></div>')
    if result is not None and result['remaining'] >= 0 and task in novel_jobs.DEFAULT_TIMEOUTS:
        chosen = novel_jobs.DEFAULT_AGENTS[task]
        agents = ''.join(f'<option value="{agent}"{" selected" if agent == chosen else ""}>{label}</option>'
                         for agent, label in (('claude', 'Claude'), ('codex', 'Codex')))
        fields += (_hidden('preview_hash', novel_jobs.fingerprint(result['text']))
                   + _hidden('request_id', uuid4().hex)
                   + f'<label>AI <select name="agent">{agents}</select></label>'
                   + f'<label>최대 작업 시간(초) <input type="number" min="10" max="600" name="timeout" '
                     f'value="{novel_jobs.DEFAULT_TIMEOUTS[task]}"></label>'
                   + '<button type="submit" name="mode" value="queue">미리 본 입력으로 작업 만들기</button>')
    # The standard form button submits without a mode, which means preview.
    s += form('novel-context', fields, '입력 미리보기')
    if result is not None:
        remaining = result['remaining']
        s += (f'<div class="ctx-result"><h3 class="sub">입력 크기 {result["total"]:,} / {result["limit"]:,}바이트</h3>'
              + _budget(result) + '<ul class="budget-legend">')
        for key, count in result['sizes'].items():
            s += f'<li><span class="dot seg-{key}"></span>{novel_context.LABELS[key]} {count:,}바이트</li>'
        s += f'<li>남은 여유 {max(0, remaining):,}바이트</li></ul>'
        for key in result.get('warnings', ()):
            from .novel_continuity import BUDGETS
            s += (f'<p class="hint warn-text">{novel_context.LABELS[key]} 블록이 권장 크기 {BUDGETS[key]:,}바이트를 넘었습니다 '
                  f'({result["sizes"][key]:,}바이트). 경고일 뿐이며, 전체 {result["limit"]:,}바이트 이하면 작업을 만들 수 있습니다.</p>')
        if remaining < 0:
            s += (f'<p class="msg warn" role="alert">{-remaining:,}바이트 초과. '
                  '선택한 설정을 줄이거나 지시문을 다듬어 보세요. 그래도 초과하면 작업을 나누세요. '
                  '대상 원고는 전문을 표시합니다.</p>')
        if result['settings']:
            s += '<h4>포함한 설정</h4><ul>'
            for title, revision, size in result['settings']:
                s += f'<li>{e(title)} · v{revision} · {size:,}바이트</li>'
            s += '</ul>'
        s += f'<details open><summary>완성된 입력 전문</summary><pre class="manuscript">\n{e(result["text"])}</pre></details></div>'
    used, limit = usage
    s += (f'<div class="ctx-jobs"><h3 class="sub">이 회차의 AI 작업</h3>'
          f'<p class="hint">오늘 호출 시도 {used} / {limit}회 (한국 시간). 한도가 0이면 실행할 수 없습니다.</p>')
    s += '<div class="limit-form">' + form('novel-limit', _hidden('episode_id', ep['id']) +
              f'<label class="block">웹소설 일일 호출 한도 (0~{MAX_NOVEL_DAILY_LIMIT}) <input type="number" min="0" max="{MAX_NOVEL_DAILY_LIMIT}" '
              f'name="daily_limit" value="{limit}" required></label>', '한도 저장') + '</div>'
    if not jobs:
        s += '<p class="hint">아직 만든 작업이 없습니다. 위에서 입력을 미리 본 뒤 작업을 만드세요.</p>'
    latest = versions[0]['version'] if versions else 0
    for job in jobs:
        stale = ' <span class="tone tone-act">이전 버전 기준</span>' if job['version'] and job['version'] != latest else ''
        s += (f'<a class="version-row" href="/novel-job?id={e(job["id"])}"><strong>{novel_jobs.task_label(job["task"])}'
              + (f' · v{job["version"]}' if job['version'] else '') +
              f'{stale}</strong><span class="tone tone-{_TONE.get(job["state"], "idle")}">{_status(job)}</span>'
              f'<small><span class="agent-tag {e(job["agent"])}">{e(job["agent"])}</span> · 최대 {job["timeout"]}초 · #{e(job["id"][:8])}</small></a>')
    return s + '</div></section>'


def _status(job):
    if job['error'] == 'SERVER_INTERRUPTED':
        return '서버 중단'
    if job['error'] == 'MODEL_TIMEOUT':
        return '시간 초과'
    if job['error'] in ('CLI_NOT_INSTALLED', 'STDIN_NOT_CONFIRMED'):
        return 'CLI 표준입력 확인 필요'
    return {'QUEUED': '승인 대기', 'RUNNING': '실행 중', 'SUCCEEDED': '완료',
            'FAILED': '실패', 'CANCELLED': '취소'}[job['state']]


_TONE = {'QUEUED': 'act', 'RUNNING': 'wait', 'SUCCEEDED': 'done', 'FAILED': 'alert', 'CANCELLED': 'idle'}


def quick_draft_page(info, ep, jobs, form, *, direction='', result=None, warning=''):
    eid = e(ep['id'])
    s = ('<section>' + _crumbs(info, f'<a href="/episode?id={eid}">{ep["number"]}화 {e(ep["title"])}</a>', 'AI 집필')
         + '<h2>AI로 이 화 쓰기</h2>'
         + f'<p><strong>{e(info["title"])}</strong> · {e(info["genre"] or "장르 미정")}</p>')
    if info['logline']:
        s += f'<p>{e(info["logline"])}</p>'
    if warning:
        s += f'<p class="msg warn" role="alert">{e(warning)}</p>'
    if jobs:
        s += '<h3>이 회차의 집필 작업</h3><ul>'
        for job in jobs:
            s += f'<li><a href="/novel-job?id={e(job["id"])}">{e(job["agent"])} · {_status(job)}</a></li>'
        s += '</ul>'
    fields = (_hidden('episode_id', ep['id'])
              + '<label class="block">이번 화에서 원하는 내용 (선택) '
              + f'<textarea name="direction" rows="5" class="ctx-input" maxlength="{novel_context.MAX_QUICK_DIRECTION}">\n'
              f'{e(direction)}</textarea></label>')
    s += form('novel-write', fields, '집필 입력 미리보기')
    if result:
        s += f'<h3>집필 입력 · {result["total"]:,} / {result["limit"]:,}바이트</h3>'
        s += f'<pre class="manuscript">\n{e(result["text"])}</pre>'
        if result['total'] <= result['limit']:
            queue_fields = (_hidden('episode_id', ep['id']) + _hidden('direction', direction)
                            + _hidden('preview_hash', novel_jobs.fingerprint(result['text']))
                            + _hidden('request_id', uuid4().hex)
                            + '<label>AI <select name="agent"><option value="claude">Claude</option>'
                              '<option value="codex">Codex</option></select></label>')
            s += form('novel-write-queue', queue_fields, '미리 본 입력으로 집필 작업 만들기')
        else:
            s += f'<p class="msg warn">{result["limit"]:,}바이트를 넘었습니다. 이번 화 내용을 줄여 다시 미리 보세요.</p>'
    s += f'<p><a href="/novel-context?id={eid}">상세 AI 도구 · 연재 자료 선택, 검토, 퇴고, 요약</a></p>'
    return s + '</section>'


def job_page(job, form, usage, live_ready, *, info=None, ep=None, latest=0, sources_current=True):
    task = novel_jobs.task_label(job['task'])
    used, limit = usage
    agent = {'claude': 'Claude', 'codex': 'Codex'}.get(job['agent'], job['agent'])
    preview = f'<a href="/novel-context?id={e(job["episode_id"])}">AI 입력 미리보기</a>'
    limit_link = preview
    if info:
        limit_link = (f'<a href="/novel-memory?id={e(info["id"])}&amp;return_job={e(job["id"])}'
                      '#novel-call-limit">연재 기억의 웹소설 호출 한도</a>')
    crumbs = (_crumbs(info, f'<a href="/episode?id={e(ep["id"])}">{ep["number"]}화 {e(ep["title"])}</a>', preview, task)
              if info and ep else f'<p class="crumbs">{preview}</p>')
    if job['task'] == 'synopsis':
        memory = f'/novel-memory?id={e(job["synopsis_snapshot"]["novel_id"])}'
        memory_link = f'<a href="{memory}">연재 기억</a>'
        crumbs = _crumbs(info, memory_link, task) if info else f'<p class="crumbs">{memory_link}</p>'
    s = ('<section id="novel-job">' + crumbs +
         f'<div class="page-head"><div><div class="eyebrow">AI job · {e(job["id"][:8])}</div>'
         f'<h2>{task} 작업 <span class="tone tone-{_TONE.get(job["state"], "idle")}">{_status(job)}</span></h2>'
         f'<p class="hint"><span class="agent-tag {e(job["agent"])}">{e(agent)}</span> · 최대 {job["timeout"]}초 · '
         f'오늘 호출 시도 {used} / {limit}회 (한국 시간)</p></div></div>')
    if job['version'] and latest and job['version'] != latest:
        s += (f'<p class="msg warn" role="status">이 작업은 원고 v{job["version"]}을 대상으로 했습니다. '
              f'지금 최신 원고는 v{latest}입니다 (이전 버전 기준).</p>')
    if job['task'] == 'synopsis':
        s += f'<p class="hint">출처가 고정된 범위: 1~{job["synopsis_snapshot"]["through"]}화</p>'
    if job['task'] == 'thread-review':
        snap = job['thread_snapshot']
        s += (f'<p class="hint">점검 대상: {e(snap["title"])} · 설정 v{snap["item_revision"]} · '
              f'원고 v{snap["source_version"]}</p>')
        if not sources_current and job['state'] == 'SUCCEEDED':
            s += '<p class="msg warn">점검 당시의 근거가 바뀌었습니다. 이 제안으로 복선 상태를 기록할 수 없습니다.</p>'
    if job['state'] == 'QUEUED' and job['task'].startswith(('order-', 'dept-')):
        s += '<p class="hint">제작 요청에서 이 회차의 집필을 관리합니다.</p>'
    elif job['state'] == 'QUEUED':
        s += '<div class="job-box">'
        if not sources_current:
            memory = f'/novel-memory?id={e(info["id"])}' if info else None
            s += '<p class="msg warn">작업을 만든 뒤 근거가 바뀌어 실행할 수 없습니다. '
            s += (f'<a href="{memory}">연재 기억에서 다시 미리 보기 →</a>' if memory else '다시 미리 보세요.') + '</p>'
        elif live_ready and used < limit:
            s += form('novel-job-run', _hidden('job_id', job['id']) +
                      '<label class="block">이 작업 1회 실행을 승인하려면 LIVE를 입력하세요. '
                      '<input name="confirmation" maxlength="4" class="confirm-input" required></label>', '승인 후 실행')
            s += '<p class="hint">승인하면 이 화면에서 실행 상태와 결과를 확인할 수 있습니다.</p>'
        elif not live_ready:
            s += '<p>실행하려면 <a href="/?view=queue">AI 작업 대기열에서 LIVE 세션 켜기 →</a></p>'
        else:
            reason = '일일 호출 한도가 0회로 설정되어 있습니다.' if limit == 0 else '오늘 호출 한도에 도달했습니다.'
            s += f'<p>{reason} {limit_link}에서 일일 한도를 조정할 수 있습니다.</p>'
        s += '<div class="cancel-form">' + form('novel-job-cancel', _hidden('job_id', job['id']), '이 작업 취소') + '</div></div>'
    elif job['state'] == 'RUNNING':
        elapsed = max(0, int(time.time() - (job.get('started_at') or time.time())))
        s += ('<div class="writing-live s-running">' + scene(job['agent'], 'RUNNING') +
              '<div><div class="writing-wave" aria-hidden="true"><i></i><i></i><i></i><i></i></div>'
              f'<h3>{e(agent)} · {task} 작업 실행 중</h3><p>경과 {elapsed:,}초</p>'
              '<p class="hint">이 화면은 2초마다 갱신됩니다. 다른 화면에 갔다가 다시 열어도 작업 상태를 볼 수 있습니다.</p></div></div>')
    elif job['error'] == 'SERVER_INTERRUPTED':
        s += '<p class="msg warn">서버 중단으로 작업 결과를 확인할 수 없습니다. 호출 시도는 기록에 남았습니다.</p>'
    if job['result'] is not None:
        s += f'<h3 class="sub">AI 결과 <span class="muted">{len(job["result"]):,}자</span></h3>'
        if job['state'] == 'SUCCEEDED' and job['task'] in novel_jobs.ADOPTABLE:
            label = f'이 결과를 새 원고 버전으로 저장 (v{latest + 1})' if latest else '이 결과를 첫 원고 버전으로 저장'
            s += ('<div class="job-box">' + form('novel-job-adopt', _hidden('job_id', job['id']) + _hidden('base_version', latest), label) +
                  '<p class="hint">기존 버전은 그대로 남고, 원고 편집 화면의 버전 기록에 "AI 생성"으로 표시됩니다.</p></div>')
        elif job['state'] == 'SUCCEEDED' and job['task'] == 'summary':
            if len(novel.normalize(job['result']).strip()) > novel_series.MAX_SUMMARY:
                summary_href = f'/episode-summary?id={e(job["episode_id"])}'
                s += (f'<p class="msg warn">결과가 요약 저장 한도인 {novel_series.MAX_SUMMARY:,}자를 초과했습니다. '
                      f'<a href="{summary_href}">회차 요약</a>에서 {novel_series.MAX_SUMMARY:,}자 이하로 줄여 저장하세요.</p>')
            else:
                s += ('<div class="job-box">' + form('novel-job-summary', _hidden('job_id', job['id']), '요약 초안으로 저장') +
                      f'<p class="hint">원고 v{job["version"]} 기준 요약 초안으로 저장합니다. 승인은 요약 화면에서 따로 합니다.</p></div>')
        elif job['state'] == 'SUCCEEDED' and job['task'] == 'synopsis':
            chars = len(novel.normalize(job['result']).strip())
            if chars > novel_continuity.MAX_SYNOPSIS:
                href = f'/novel-memory?id={e(job["synopsis_snapshot"]["novel_id"])}#manual-synopsis'
                s += (f'<p class="msg warn">결과가 {chars:,}자로 저장 한도({novel_continuity.MAX_SYNOPSIS:,}자)를 초과했습니다. '
                      f'아래 결과를 참고해 <a href="{href}">누적 줄거리 직접 작성</a>에서 줄여 저장하세요.</p>')
            else:
                s += ('<div class="job-box">' + form('novel-job-synopsis', _hidden('job_id', job['id']),
                                                       '누적 줄거리 초안으로 저장') +
                      '<p class="hint">갱신에 사용한 출처를 그대로 보존합니다. 승인은 연재 기억 화면에서 합니다.</p></div>')
        elif job['state'] == 'SUCCEEDED' and job['task'] == 'thread-review' and sources_current:
            options = ''.join(f'<option value="{key}">{label}</option>'
                              for key, label in novel_continuity.THREAD_STATES.items())
            fields = (_hidden('job_id', job['id']) +
                      f'<label>기록할 상태 <select name="state" required><option value="">선택</option>{options}</select></label>'
                      '<label>사람이 확인한 근거 메모 <input name="note" maxlength="300"></label>')
            s += ('<div class="job-box"><p>아래 AI 제안을 읽고 상태와 근거를 직접 입력하세요.</p>'
                  + form('novel-job-thread-mark', fields, '확인한 복선 상태 기록') + '</div>')
        elif job['task'] == 'review':
            s += '<p class="hint">검토 의견은 원고에 저장하지 않습니다. 원고 편집 화면에서 직접 반영하세요.</p>'
        s += f'<pre class="manuscript">\n{e(job["result"])}</pre>'
    s += (f'<details{" open" if job["state"] == "QUEUED" else ""}><summary>전송할 입력 전문</summary><pre class="manuscript">\n'
          f'{e(job["prompt"])}</pre></details>')
    return s + '</section>'
