"""'연재 기억' page: accumulated synopsis (human-written, approved) and the thread ledger (C1)."""
import json
from uuid import uuid4

from . import novel_context, novel_continuity
from .novel_bible_pages import _status
from .engine import MAX_NOVEL_DAILY_LIMIT
from .novel_pages import _hidden
from .workspace_ui import e, fmt_time


def _textarea(name, value, rows):
    return f'<textarea name="{name}" rows="{rows}" class="bible-input">\n{e(value)}</textarea>'


def memory_page(info, refresh, synopses, board, episodes, form, *, warning='', draft=None,
                jobs=(), thread_jobs=(), usage=(0, 0), return_job=''):
    nid = e(info['id'])
    s = (f'<section id="memory"><p class="crumbs"><a href="/novels">웹소설 작품</a> / <a href="/novel?id={nid}">{e(info["title"])}</a> / 연재 기억</p>'
         '<div class="page-head"><div><div class="eyebrow">Long-term continuity</div><h2>연재 기억</h2>'
         '<p class="hint">긴 연재에서 앞 내용을 잃지 않도록 누적 줄거리와 미회수 복선을 관리합니다. '
         '사람이 승인한 누적 줄거리만 다음 화 AI 집필 입력에 들어갑니다.</p></div></div>')
    if warning:
        s += f'<p class="msg warn" role="alert">{e(warning)}</p>'
    used, limit = usage
    limit_fields = _hidden('novel_id', info['id'])
    if return_job:
        limit_fields += _hidden('return_job', return_job)
    s += (f'<details class="job-box" id="novel-call-limit"{" open" if limit == 0 or return_job else ""}>'
          f'<summary>웹소설 호출 한도 · 오늘 {used} / {limit}회 (한국 시간)</summary>'
          '<p class="hint">모든 웹소설 작품에 공통으로 적용합니다. 작업마다 실행 승인이 필요합니다.</p>'
          + form('novel-limit', limit_fields +
                 f'<label for="memory-daily-limit">일일 호출 한도 (0~{MAX_NOVEL_DAILY_LIMIT})</label>'
                 f'<input type="number" id="memory-daily-limit" min="0" max="{MAX_NOVEL_DAILY_LIMIT}" name="daily_limit" '
                 f'value="{limit}" required>', '한도 저장') + '</details>')

    # ---- accumulated synopsis
    base, start, reach, gap = refresh['base'], refresh['start'], refresh['reach'], refresh['gap']
    if refresh['due']:
        s += f'<p class="hint">승인된 요약이 {refresh["count"]}화 쌓였습니다. 필요하면 누적 줄거리를 갱신하세요.</p>'
    s += '<h3 class="sub">누적 줄거리</h3><section class="job-box" id="manual-synopsis">'
    s += (f'<p>현재 기준: <strong>1~{base["through"]}화</strong> <span class="tone tone-done">유효 · 승인</span></p>' if base
          else '<p>아직 유효한 승인 누적 줄거리가 없습니다. 1화부터 만들 수 있습니다.</p>')
    if gap:
        s += (f'<p class="hint warn-text">{gap[0]}화: {e(gap[1])} — 이 화의 요약을 승인해야 그 뒤로 누적할 수 있습니다. '
              + (f'<a href="/episode-summary?id={e(_episode_id(episodes, gap[0]))}">{gap[0]}화 요약으로 →</a>' if _episode_id(episodes, gap[0]) else '')
              + '</p>')
    if reach > start:
        chosen = (draft or {}).get('through') or reach
        options = ''.join(f'<option value="{n}"{" selected" if n == chosen else ""}>1~{n}화</option>'
                          for n in range(start + 1, reach + 1))
        content = (draft or {}).get('content', base['content'] if base else '')
        fields = (_hidden('novel_id', info['id']) + _hidden('parent_id', base['id'] if base else '') +
                  f'<label class="block">범위 (승인 요약이 연속으로 있는 회차까지) <select name="through">{options}</select></label>'
                  '<label class="block">누적 줄거리 (최대 4,000자) ' + _textarea('content', content, 10) + '</label>'
                  f'<p class="hint">{start + 1}~{reach}화의 승인 요약을 근거로 기록합니다'
                  + (f' (1~{start}화는 기존 누적 줄거리의 근거를 그대로 이어받음)' if start else '') + '. 저장 후 승인해야 입력에 쓰입니다.</p>')
        s += form('synopsis-save', fields, '누적 줄거리 초안 저장')
        s += '<h4>AI로 누적 줄거리 갱신</h4>'
        s += form('synopsis-job-preview', _hidden('novel_id', info['id']) +
                  f'<label>갱신할 마지막 회차 <select name="through">{options}</select></label>',
                  '갱신 입력 미리보기')
    elif not gap:
        s += '<p class="hint">새로 누적할 회차가 없습니다.</p>'
    s += '</section>'
    if jobs:
        s += '<h3 class="sub">누적 줄거리 AI 작업</h3><ul>'
        for job_id, state, error, encoded, agent in jobs:
            through = json.loads(encoded)['through']
            s += (f'<li><a href="/novel-job?id={e(job_id)}">1~{through}화 · {e(agent)} · '
                  f'{_status({"state": state, "error": error})}</a></li>')
        s += '</ul>'
    for syn in synopses:
        if syn['current'] and syn['valid']:
            badge = '<span class="tone tone-done">현재 승인</span>'
        elif not syn['valid']:
            reason = ', '.join(f'{n}화' for n in syn['changed']) or '범위 불일치'
            badge = f'<span class="tone tone-alert">이전 버전 기준 (근거 변경: {e(reason)})</span>'
        elif syn['was_approved']:
            badge = '<span class="tone tone-idle">이전 승인</span>'
        else:
            badge = '<span class="tone tone-act">초안</span>'
        s += (f'<article class="summary-card{" approved" if syn["current"] and syn["valid"] else ""}"><div class="summary-head">'
              f'<strong>1~{syn["through"]}화</strong> {badge} <span class="tag">{"AI 초안" if syn["origin"] == "ai" else "직접 작성"}</span>'
              f'<small>{e(fmt_time(syn["created_at"]))}</small></div><pre class="manuscript">\n{e(syn["content"])}</pre>')
        if syn['valid'] and not syn['current']:
            s += form('synopsis-approve', _hidden('novel_id', info['id']) + _hidden('synopsis_id', syn['id']), '이 누적 줄거리 승인')
        s += '</article>'

    # ---- thread ledger
    s += '<h3 class="sub">미회수 복선</h3>'
    if thread_jobs:
        s += '<h4>AI 복선 점검 작업</h4><ul>'
        for job_id, state, error, encoded, agent in thread_jobs:
            snapshot = json.loads(encoded)
            s += (f'<li><a href="/novel-job?id={e(job_id)}">{e(snapshot["title"])} · {e(agent)} · '
                  f'{_status({"state": state, "error": error})}</a></li>')
        s += '</ul>'
    if not board:
        s += f'<p class="hint">설정집의 "복선" 항목이 없습니다. <a href="/bible?id={nid}">설정집</a>에서 추가하세요.</p>'
    ep_options = ''.join(f'<option value="{e(eid)}">{number}화 {e(title)}</option>' for eid, number, title, has_text in episodes if has_text)
    for t in board:
        state = novel_continuity.THREAD_STATES[t['state']]
        tone = {'open': 'act', 'resolved': 'done', 'dropped': 'idle'}[t['state']]
        where = f'{t["mark"]["number"]}화 v{t["mark"]["source_version"]}' if t['mark'] else '기록 없음'
        s += (f'<article class="summary-card"><div class="summary-head"><strong>{e(t["item"]["title"])}</strong> '
              f'<span class="tone tone-{tone}">{state}</span>'
              + (' <span class="tone tone-alert">확인 필요 (근거 원고 또는 설정 버전 변경)</span>' if t['needs_check'] else '') +
              f'<small>{e(where)}</small></div><p class="hint">{e(t["text"][:200])}</p>')
        if ep_options:
            states = ''.join(f'<option value="{k}">{v}</option>' for k, v in novel_continuity.THREAD_STATES.items())
            fields = (_hidden('novel_id', info['id']) + _hidden('item_id', t['item']['id']) +
                      f'<div class="field-row"><label class="block">상태 <select name="state">{states}</select></label>'
                      f'<label class="block">회차 <select name="episode_id">{ep_options}</select></label>'
                      '<label class="block grow">메모 (선택, 300자 · 입력에 우선 사용) <input name="note" maxlength="300"></label></div>')
            s += '<div class="thread-form">' + form('thread-mark', fields, '상태 기록') + '</div>'
            review = (_hidden('novel_id', info['id']) + _hidden('item_id', t['item']['id'])
                      + f'<label>점검할 회차 <select name="episode_id">{ep_options}</select></label>')
            s += form('thread-job-preview', review, 'AI 복선 점검 미리보기')
        if t['history']:
            s += '<details><summary>표시 이력</summary><ul>' + ''.join(
                f'<li>{novel_continuity.THREAD_STATES[m["state"]]} · {m["number"]}화 v{m["source_version"]} · {e(fmt_time(m["created_at"]))}'
                + (f' · {e(m["note"])}' if m['note'] else '') + '</li>' for m in t['history']) + '</ul></details>'
        s += '</article>'
    return s + '</section>'


def _episode_id(episodes, number):
    return next((eid for eid, n, _, _ in episodes if n == number), '')


def synopsis_preview_page(info, preview, form):
    nid = info['id']
    through = preview['snapshot']['through']
    s = (f'<section><p class="crumbs"><a href="/novel-memory?id={e(nid)}">연재 기억</a></p>'
         f'<h2>누적 줄거리 갱신 입력 미리보기</h2><p>결과 범위 1~{through}화 · '
         f'새로 포함하는 승인 요약 {preview["start"]}~{through}화</p>'
         f'<p>완성 입력 <strong>{preview["total"]:,} / {preview["limit"]:,}바이트</strong></p><ul>')
    for key, size in preview['sizes'].items():
        s += f'<li>{novel_context.LABELS[key]} {size:,}바이트</li>'
    s += '</ul>'
    for key in preview['warnings']:
        s += f'<p class="hint warn-text">{novel_context.LABELS[key]} 권장 예산을 넘었습니다.</p>'
    fields = _hidden('novel_id', nid) + _hidden('through', through)
    if preview['total'] <= preview['limit']:
        fields += (_hidden('preview_hash', preview['digest']) + _hidden('request_id', uuid4().hex)
                   + '<label>AI <select name="agent"><option value="codex">Codex</option>'
                     '<option value="claude">Claude</option></select></label>'
                   + '<label>최대 작업 시간(초) <input type="number" name="timeout" min="10" max="600" value="180" required></label>')
        s += form('synopsis-job-queue', fields, '미리 본 입력으로 작업 만들기')
    else:
        s += '<p class="msg warn">입력 한도를 초과했습니다. 범위를 나눠 갱신하세요.</p>'
        suggested = preview.get('suggested_through')
        if suggested:
            s += form('synopsis-job-preview', _hidden('novel_id', nid) + _hidden('through', suggested),
                      f'{suggested}화까지 다시 미리보기')
        else:
            s += '<p class="hint">현재 누적 줄거리와 첫 추가 회차만으로도 한도를 넘습니다. 승인된 근거의 분량을 검토하세요.</p>'
    return s + f'<details open><summary>완성된 입력 전문</summary><pre class="manuscript">\n{e(preview["text"])}</pre></details></section>'


def thread_preview_page(preview, form):
    snap = preview['snapshot']
    s = (f'<section><p class="crumbs"><a href="/novel-memory?id={e(snap["novel_id"])}">연재 기억</a></p>'
         f'<h2>복선 점검 입력 미리보기</h2><p>{e(snap["title"])} · 설정 v{snap["item_revision"]} · '
         f'{preview["episode_number"]}화 원고 v{snap["source_version"]}</p>'
         f'<p>완성 입력 <strong>{preview["total"]:,} / {preview["limit"]:,}바이트</strong></p>')
    if preview['total'] <= preview['limit']:
        fields = ''.join(_hidden(key, snap[key]) for key in ('novel_id', 'item_id', 'episode_id'))
        fields += (_hidden('preview_hash', preview['digest']) + _hidden('request_id', uuid4().hex)
                   + '<label>AI <select name="agent"><option value="codex">Codex</option>'
                     '<option value="claude">Claude</option></select></label>'
                   + '<label>최대 작업 시간(초) <input type="number" name="timeout" min="10" max="600" value="180" required></label>')
        s += form('thread-job-queue', fields, '미리 본 입력으로 작업 만들기')
    else:
        s += '<p class="msg warn">입력 한도를 초과했습니다. 원고가 더 짧은 회차를 선택하거나 상태를 직접 기록하세요.</p>'
    return s + f'<details open><summary>완성된 입력 전문</summary><pre class="manuscript">\n{e(preview["text"])}</pre></details></section>'
