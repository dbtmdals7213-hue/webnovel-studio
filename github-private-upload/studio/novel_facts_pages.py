"""'작품 기억 기록' page of one episode: facts with certainty and source, human approval, optional AI proposals."""
from . import novel_facts
from .novel_order_pages import AGENT_LABEL, consent_box
from .novel_pages import _hidden
from .workspace_ui import e

STATE_TONE = {'proposed': 'act', 'approved': 'done', 'rejected': 'alert', 'retired': 'wait'}


def facts_page(info, ep, facts, form, *, latest_version, usage, live_enabled, agent, job=None, warning='',
               message=''):
    eid = e(ep['id'])
    s = (f'<section id="episode-facts"><p class="crumbs"><a href="/novels">내 서재</a> / '
         f'<a href="/novel?id={e(info["id"])}">{e(info["title"])}</a> / <a href="/episode?id={eid}">{ep["number"]}화</a> / 작품 기억</p>'
         '<div class="page-head"><div><div class="eyebrow">Story memory</div>'
         f'<h2>{ep["number"]}화 작품 기억 기록</h2>'
         '<p class="hint">사건·인물 상태·복선 같은 기록을 확정성과 근거 문장과 함께 남깁니다. '
         '<strong>승인한 기록만</strong> 다음 화를 쓸 때 AI에게 넘어갑니다. AI가 만든 후보는 자동으로 승인되지 않습니다.</p></div></div>')
    if message:
        s += f'<p class="msg" role="status">{e(message)}</p>'
    if warning:
        s += f'<p class="msg warn" role="alert">{e(warning)}</p>'
    if not latest_version:
        return s + '<p class="hint">이 회차에 저장된 원고가 없습니다. 원고를 저장한 뒤 기록할 수 있습니다.</p></section>'
    s += '<h3>기록</h3>'
    if not facts:
        s += '<p class="hint">아직 기록이 없습니다.</p>'
    else:
        s += '<ul class="fact-list">'
        for fact in facts:
            actions = ''
            changed = fact['source_version'] != latest_version
            if fact['state'] in ('proposed', 'rejected') or (fact['state'] == 'approved' and changed):
                actions += form('fact-decide', _hidden('fact_id', fact['id']) + _hidden('decision', 'approve'),
                                '최신 원고 기준으로 다시 승인' if fact['state'] == 'approved' else '승인')
            if fact['state'] == 'proposed':
                actions += form('fact-decide', _hidden('fact_id', fact['id']) + _hidden('decision', 'reject'), '거절')
            if fact['state'] == 'approved':
                actions += form('fact-decide', _hidden('fact_id', fact['id']) + _hidden('decision', 'retire'), '보관(넘기지 않기)')
            stale = (' · 기록 뒤 원고가 바뀜' if fact['source_version'] != latest_version and fact['state'] != 'retired' else '')
            if changed and fact['state'] == 'approved':
                stale += ' · 다음 화에 전달하지 않음'
            s += (f'<li class="fact fact-{fact["state"]}"><div class="fact-head">'
                  f'<span class="tone tone-{STATE_TONE[fact["state"]]}">{novel_facts.STATES[fact["state"]]}</span>'
                  f'<span class="fact-cert cert-{fact["certainty"]}">{novel_facts.CERTAINTY[fact["certainty"]]}</span>'
                  f'<span class="fact-kind">{novel_facts.KINDS[fact["kind"]]}</span>'
                  f'<small>{"AI 후보" if fact["origin"] == "ai" else "직접 기록"} · v{fact["source_version"]} 기준{e(stale)}</small></div>'
                  f'<p class="fact-text">{e(fact["text"])}</p>'
                  + (f'<blockquote class="fact-quote">{e(fact["quote"])}</blockquote>' if fact['quote'] else '')
                  + f'<div class="fact-actions">{actions}</div></li>')
        s += '</ul>'
    kinds = ''.join(f'<option value="{k}">{v}</option>' for k, v in novel_facts.KINDS.items())
    certs = ''.join(f'<option value="{k}">{v}</option>' for k, v in novel_facts.CERTAINTY.items())
    fields = (_hidden('episode_id', ep['id'])
              + f'<div class="field-row"><label>종류 <select name="kind">{kinds}</select></label>'
              + f'<label>확정성 <select name="certainty">{certs}</select></label></div>'
              + f'<label class="block">기록 ({novel_facts.MAX_TEXT}자 이내) <textarea name="text" rows="2" maxlength="{novel_facts.MAX_TEXT}" required></textarea></label>'
              + f'<label class="block">근거 문장 (원고에 있는 문장 그대로, 확정이면 필수) <input name="quote" maxlength="{novel_facts.MAX_QUOTE}"></label>')
    s += ('<details class="job-box"><summary>직접 기록 추가</summary>'
          '<p class="hint">추가한 기록도 ‘승인 대기’로 시작합니다. 확인한 뒤 승인하면 다음 화에 넘어갑니다.</p>'
          + form('fact-add', fields, '기록 추가') + '</details>')
    s += '<details class="job-box"' + (' open' if job and job['state'] == 'RUNNING' else '') + '><summary>AI로 기록 후보 만들기 (선택 · 호출 1회)</summary>'
    if job and job['state'] == 'RUNNING':
        s += '<p role="status">AI가 기록 후보를 만드는 중입니다. 이 화면은 2초마다 새로 고쳐집니다.</p>'
    else:
        if job and job['state'] == 'DONE':
            s += f'<p class="hint">최근 AI 후보 {job["saved"]}개를 ‘승인 대기’로 저장했습니다.</p>'
        elif job and job['state'] == 'STALE':
            s += '<p class="hint">AI가 읽은 뒤 원고가 바뀌어 최근 후보는 저장하지 않았습니다.</p>'
        elif job and job['state'] == 'FAILED':
            s += f'<p class="hint">최근 후보 만들기를 끝내지 못했습니다({e(job["error"] or "")}). 자동 재시도는 하지 않습니다.</p>'
        s += (f'<p class="hint">기록 관리자({e(AGENT_LABEL.get(agent, agent))})가 원고를 읽고 후보를 제안합니다. '
              '근거 문장이 원고에 없으면 ‘미확인 추정’으로 낮춰 저장하고, 무엇도 자동 승인하지 않습니다.</p>'
              + form('fact-ai', _hidden('episode_id', ep['id'])
                     + consent_box(AGENT_LABEL.get(agent, agent), '<strong>1회</strong>', usage, live_enabled=live_enabled),
                     '동의하고 후보 만들기'))
    return s + '</details></section>'
