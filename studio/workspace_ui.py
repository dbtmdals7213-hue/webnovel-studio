"""Server-rendered workspace presentation; no execution or approval logic.

Everything here is static HTML/CSS/inline SVG (the dashboard CSP forbids scripts and
external resources). Illustrations reflect job state recorded in the DB, not whether a
CLI is connected.
"""
import html
import re
from urllib.parse import parse_qs, urlsplit

def e(value):
    return html.escape(str(value), quote=True)

CSS = '''
:root{color-scheme:dark;--bg:#0b0e15;--bg2:#10141d;--panel:#141924;--panel2:#191f2c;--sunk:#0f131b;--line:#222939;--line2:#2e3649;
--text:#e9edf7;--soft:#c3cadb;--muted:#8a94ab;--accent:#a596ff;--accent-ink:#17122e;--codex:#5fd4b0;--claude:#f0a678;--ok:#6fdcb2;--warn:#ffcf7a;--danger:#ff7a8e;
--radius:16px;--shadow:0 1px 0 rgba(255,255,255,.035) inset,0 18px 40px -28px rgba(0,0,0,.9)}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(1200px 600px at 70% -10%,#1a1b33 0%,transparent 60%),var(--bg);color:var(--text);font:14px/1.6 "Segoe UI","Malgun Gothic","Apple SD Gothic Neo",system-ui,sans-serif;-webkit-font-smoothing:antialiased;min-height:100vh}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
h1,h2,h3,p{margin:0 0 12px}h1{font-size:26px;font-weight:700;letter-spacing:-.6px}h2{font-size:17px;font-weight:650;letter-spacing:-.2px}h3{font-size:15px;font-weight:600}
.muted,.hint,small{color:var(--muted)}.hint{font-size:12.5px}
.eyebrow{font-size:10px;letter-spacing:1.8px;text-transform:uppercase;color:var(--muted);font-weight:700;margin-bottom:4px}
button,input,select,textarea{font:inherit}
button,.button{border:0;border-radius:10px;background:linear-gradient(135deg,#bcafff,#9483ff);color:var(--accent-ink);padding:9px 16px;font-weight:700;font-size:13px;cursor:pointer;display:inline-block;box-shadow:0 6px 18px -8px rgba(148,131,255,.7);transition:filter .15s,transform .15s}
button:hover,.button:hover{filter:brightness(1.08);text-decoration:none;transform:translateY(-1px)}
.secondary,.button.secondary{background:var(--panel2);color:var(--soft);border:1px solid var(--line2);box-shadow:none}
input,select,textarea{max-width:100%;min-height:40px;padding:8px 12px;background:var(--sunk);border:1px solid var(--line2);color:var(--text);border-radius:10px}
input:focus,select:focus,textarea:focus{border-color:#6d5fd1}
input:focus-visible,select:focus-visible,button:focus-visible,a:focus-visible,summary:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
input::placeholder{color:#6f7891}label{display:inline-flex;gap:8px;align-items:center}
form{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:12px 0}input[name=goal],input[name=prompt]{flex:1 1 280px}

/* frame */
.app{display:grid;grid-template-columns:224px minmax(0,1fr);min-height:100vh}
.sidebar{border-right:1px solid var(--line);padding:26px 16px;position:sticky;top:0;height:100vh;display:flex;flex-direction:column;background:rgba(12,15,22,.7);backdrop-filter:blur(8px)}
.brand{display:flex;align-items:center;gap:10px;font-size:15px;font-weight:800;color:#fff;letter-spacing:.6px}.brand:hover{text-decoration:none}
.brand i{font-style:normal;display:grid;place-items:center;width:32px;height:32px;border-radius:10px;background:linear-gradient(135deg,#c2b6ff,#7d6cf2);color:#140f2b;font-size:15px;box-shadow:0 6px 16px -6px rgba(125,108,242,.8)}
.brand-sub{display:block;margin:8px 0 0 42px;font-size:11.5px}
.sidebar nav{margin-top:30px;display:grid;gap:3px}
.sidebar nav a{display:flex;align-items:center;gap:11px;color:#9aa4bb;padding:9px 11px;border-radius:10px;font-size:13.5px;transition:background .15s,color .15s}
.sidebar nav a svg{width:18px;height:18px;flex:none;opacity:.8}
.sidebar nav a:hover{background:#171c28;color:var(--text);text-decoration:none}
.sidebar nav a.active{color:#fff;background:linear-gradient(90deg,#2b2650,#1b1e30);box-shadow:inset 2px 0 var(--accent)}
.sidebar nav a.active svg{opacity:1;color:var(--accent)}
.sidebar .nav-label{font-size:10px;letter-spacing:1.6px;color:#5f6880;margin:18px 11px 6px;font-weight:700}
.sidebar .foot{margin-top:auto;padding:14px 11px 0;border-top:1px solid var(--line);font-size:11.5px;color:var(--muted);line-height:1.7}
.workspace{min-width:0}
.topbar{height:60px;display:flex;align-items:center;justify-content:space-between;gap:16px;padding:0 28px;border-bottom:1px solid var(--line);background:rgba(11,14,21,.6);backdrop-filter:blur(8px);position:sticky;top:0;z-index:5}
.crumb{font-size:13px;color:var(--muted)}.crumb strong{color:var(--text);font-weight:600}
.badge{font-size:11px;background:#1d3a33;color:#86e9c9;padding:4px 10px;border-radius:20px;white-space:nowrap;font-weight:600}
.badge.paused{background:#25223a;color:#d0c5ff}
.live{display:inline-flex;align-items:center;gap:7px}.live:before{content:"";width:7px;height:7px;border-radius:50%;background:#6f7891}.live.on:before{background:var(--ok);box-shadow:0 0 0 3px rgba(111,220,178,.18)}
.layout{display:grid;grid-template-columns:minmax(0,1fr) 260px;gap:24px;padding:26px 28px 40px;max-width:1680px;margin:auto}
main{min-width:0}

/* surfaces */
details[id]{scroll-margin-top:80px}
.reading-page{max-width:960px;margin:0 auto 16px}.reading-text{max-width:72ch;margin:28px auto;white-space:pre-wrap;overflow-wrap:anywhere;font:18px/1.95 "Malgun Gothic",system-ui,sans-serif}.reading-page nav{display:flex;justify-content:space-between;gap:12px}
.panel,section{border:1px solid var(--line);background:linear-gradient(180deg,var(--panel2),var(--panel));border-radius:var(--radius);padding:20px 22px;margin:0 0 16px;min-width:0;overflow-wrap:anywhere;box-shadow:var(--shadow);scroll-margin-top:80px}
section section{background:var(--sunk);box-shadow:none;margin-top:14px}
.msg{background:#152b26;border:1px solid #2b5a4c;color:#bff3df;padding:12px 18px;border-radius:12px;margin-bottom:18px}
details{border:1px solid var(--line);border-radius:12px;padding:10px 14px;margin:10px 0;background:var(--sunk)}
summary{cursor:pointer;color:var(--soft);font-weight:600;font-size:13px}details[open]>summary{margin-bottom:12px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:360px;overflow:auto;background:#0a0d13;border:1px solid var(--line);padding:14px;border-radius:10px;font:12px/1.6 Consolas,"D2Coding",monospace;color:#cfd6e6}
table{border-collapse:collapse;width:100%;font-size:12.5px}th,td{text-align:left;border-bottom:1px solid var(--line);padding:12px 10px;vertical-align:top;word-break:break-word}
th{color:var(--muted);font-weight:600;font-size:11px;letter-spacing:.4px;text-transform:uppercase}tr:hover td{background:rgba(255,255,255,.015)}
td form{margin:6px 0}td input{width:100%}code{overflow-wrap:anywhere;font-family:Consolas,monospace}
.table-scroll{overflow:auto}
footer{font-size:11px;color:#5f6880;margin-top:22px;text-align:center}
.actions{display:flex;flex-wrap:wrap;gap:10px;margin-top:14px}
.review-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px}.review-card{border:1px solid var(--line);border-radius:12px;padding:16px;background:var(--sunk)}
.review-status{background:#1c2132;padding:11px 14px;border-radius:10px}
.more-settings{margin-top:22px;background:transparent}.more-settings>summary{font-size:13px}.more-settings>section{margin-top:14px}

/* home */
.welcome{display:flex;justify-content:space-between;gap:20px;align-items:flex-end;margin:4px 0 18px}.welcome p{margin:0}
.metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:0 0 16px}
.metric{padding:14px 18px;background:linear-gradient(180deg,var(--panel2),var(--panel));border:1px solid var(--line);border-radius:14px;display:flex;align-items:center;justify-content:space-between;gap:10px;box-shadow:var(--shadow)}
.metric small{font-size:12px}.metric strong{font-size:26px;font-weight:700;letter-spacing:-.5px}
.metric.alert strong{color:var(--danger)}.metric.act strong{color:#cbbfff}
.focus-head{display:flex;justify-content:space-between;gap:14px;align-items:flex-start}.focus-head h2{margin-bottom:6px}
.stage-strip{display:grid;grid-template-columns:repeat(5,1fr);gap:6px;margin:16px 0}
.stage-strip span{position:relative;font-size:11.5px;color:var(--muted);padding:8px 4px 10px;text-align:center;border-radius:8px;background:var(--sunk)}
.stage-strip span:after{content:"";position:absolute;left:10px;right:10px;bottom:4px;height:3px;border-radius:3px;background:#283044}
.stage-strip .done{color:#8fe3c3}.stage-strip .done:after{background:#3f8f76}
.stage-strip .current{color:#fff;background:#251f45}.stage-strip .current:after{background:linear-gradient(90deg,#bcafff,#8f7dff)}
.next-action{background:#1c1a31;border:1px solid #3a3360;padding:12px 16px;border-radius:12px;margin:0 0 14px}
.next-action strong{display:block;color:#e4dcff;margin-bottom:2px}.next-action p{margin:0;color:#b6bbd0;font-size:12.5px}
.next-action.tone-alert{background:#2b1820;border-color:#5f2c3a}.next-action.tone-alert strong{color:#ffc3cf}
.next-action.tone-wait{background:#132722;border-color:#2a5348}.next-action.tone-wait strong{color:#a9f0d6}
.empty{padding:14px 0;text-align:center;color:var(--muted)}.empty-icon{display:none}.empty strong{display:block;color:var(--text);margin-bottom:6px}.empty p{margin-bottom:14px}
.flow-list{margin-top:18px;border-top:1px solid var(--line);padding-top:12px}.flow-list h3{font-size:12px;color:var(--muted);font-weight:600;margin-bottom:6px}
.flow-row{display:grid;grid-template-columns:minmax(0,1fr) 92px 200px;gap:12px;align-items:center;padding:9px 12px;border-radius:10px;color:var(--text)}.flow-row:hover{background:#1c2232;text-decoration:none}
.flow-goal{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:13px}.flow-stage{font-size:11.5px;color:var(--muted)}
.tone{font-size:11px;padding:3px 10px;border-radius:20px;justify-self:start;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%;font-weight:600}
.tone-alert{background:#3b1d27;color:#ffb3c1}.tone-act{background:#29234a;color:#d5c8ff}.tone-wait{background:#173430;color:#86e9c9}.tone-idle{background:#20263a;color:#b9c1d8}.tone-done{background:#162a24;color:#79dbb6}

/* AI workroom */
.room{margin:6px 0 16px}
.room-head{display:flex;justify-content:space-between;align-items:flex-end;gap:12px;margin:22px 0 12px}.room-head h2{margin:0}.room-head p{margin:2px 0 0;font-size:12.5px}
.agent-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.agent{padding:0;overflow:hidden;position:relative;margin:0}
.agent:before{content:"";position:absolute;inset:0 0 auto;height:2px;background:var(--agent)}
.agent.codex{--agent:var(--codex)}.agent.claude{--agent:var(--claude)}
.agent-head{padding:14px 18px 12px;display:flex;justify-content:space-between;align-items:center;gap:10px}
.agent-id{display:flex;align-items:center;gap:11px}.agent-id strong{display:block;font-size:15px;line-height:1.2}.agent-id small{font-size:11.5px}
.avatar{width:34px;height:34px;border-radius:11px;display:grid;place-items:center;background:color-mix(in srgb,var(--agent) 18%,#141924);border:1px solid color-mix(in srgb,var(--agent) 45%,transparent);color:var(--agent);font-weight:800;font-size:14px}
.state-chip{font-size:11px;font-weight:700;padding:4px 10px;border-radius:20px;display:inline-flex;align-items:center;gap:6px;background:#20263a;color:#b9c1d8;white-space:nowrap}
.state-chip:before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor}
.s-running .state-chip{background:#173430;color:#86e9c9}.s-running .state-chip:before{animation:blink 1.2s infinite}
.s-queued .state-chip{background:#29234a;color:#d5c8ff}.s-done .state-chip{background:#162a24;color:#79dbb6}.s-failed .state-chip{background:#3b1d27;color:#ffb3c1}
.scene{display:block;width:100%;height:auto;background:#0e121b;border-top:1px solid var(--line);border-bottom:1px solid var(--line)}
.agent-bottom{padding:13px 18px 16px}.agent-bottom p{margin:0 0 6px;font-size:12.5px}.agent-bottom .status-line{color:var(--soft);font-weight:600;font-size:13px}
.agent-bottom a{font-size:12.5px}
.id{font:11px Consolas,monospace;color:var(--muted);cursor:help}
/* scene animation (paused for reduced motion) */
.scene .code{transform-box:fill-box;transform-origin:left center;animation:type 3.2s steps(14,end) infinite}
.scene .cursor{animation:blink 1s steps(1) infinite}
.scene .led{animation:blink 1.6s infinite}
.s-running .scene .head{animation:bob 2.4s ease-in-out infinite;transform-box:fill-box}
.s-running .scene .arm{animation:tap .35s ease-in-out infinite alternate;transform-box:fill-box;transform-origin:right top}
.scene .eyes{animation:look 6s infinite}
.scene .steam{animation:steam 3s ease-in-out infinite;opacity:0}.scene .steam+.steam{animation-delay:1.4s}
.scene .zz{animation:zz 3s ease-in-out infinite;opacity:0}.scene .zz+.zz{animation-delay:1.5s}
.scene .pulse{animation:pulse 2s ease-in-out infinite;transform-box:fill-box;transform-origin:center}
.scene .glow{animation:glow 3s ease-in-out infinite}
@keyframes type{0%{transform:scaleX(0)}55%,100%{transform:scaleX(1)}}
@keyframes blink{50%{opacity:.15}}
@keyframes bob{50%{transform:translateY(-2px)}}
@keyframes tap{to{transform:translateY(-2px)}}
@keyframes look{0%,92%,100%{transform:scaleY(1)}95%{transform:scaleY(.1)}}
@keyframes steam{0%{opacity:0;transform:translateY(4px)}40%{opacity:.55}100%{opacity:0;transform:translateY(-8px)}}
@keyframes zz{0%{opacity:0;transform:translate(0,4px)}40%{opacity:.8}100%{opacity:0;transform:translate(6px,-10px)}}
@keyframes pulse{50%{transform:scale(1.08);opacity:.75}}
@keyframes glow{50%{opacity:.55}}
@media (prefers-reduced-motion:reduce){*,*:before{animation:none!important;transition:none!important}.scene .steam,.scene .zz{opacity:.5}}

/* rail */
.rail{min-width:0}
.rail-card{border:1px solid var(--line);background:linear-gradient(180deg,var(--panel2),var(--panel));border-radius:var(--radius);padding:16px 16px 6px;box-shadow:var(--shadow);margin-bottom:14px}
.rail h2{font-size:13px;margin-bottom:8px;display:flex;justify-content:space-between;align-items:center}
.rail article{position:relative;padding:9px 0 10px 16px;border-bottom:1px solid var(--line);font-size:12px}
.rail article:before{content:"";position:absolute;left:0;top:15px;width:6px;height:6px;border-radius:50%;background:#4b5470}
.rail article:last-child{border:0}.rail article strong{font-size:12.5px;font-weight:600}
.rail article p{margin:2px 0;overflow-wrap:anywhere;line-height:1.5}.rail time{font-size:10.5px;color:#6f7891}
.rail .empty{text-align:left;padding:6px 0 12px}.rail details{background:transparent;border:0;padding:0;margin:4px 0 10px}
.rail .links{font-size:12px;padding:4px 0 12px}

/* workflow cards */
.wf-card .stage-strip{margin:12px 0}.wf-card .wf-head{display:flex;justify-content:space-between;gap:12px;align-items:flex-start}.wf-card .wf-head strong{font-size:15px}
.job-line{display:flex;flex-wrap:wrap;gap:8px;align-items:center;font-size:12.5px;margin:8px 0}
.agent-tag{font-weight:700}.agent-tag.codex{color:var(--codex)}.agent-tag.claude{color:var(--claude)}
#workflows>form{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px}#workflows>form input[name=goal]{grid-column:1/-1;width:100%;min-height:48px}
#workflows>form label{display:flex;flex-direction:column;align-items:stretch;font-size:12px;color:var(--muted)}#workflows>form button{grid-column:1/-1;justify-self:end}#workflows>form input[type=hidden]{display:none}

/* page headers: first heading + hint of each top-level panel */
main>section>h2:first-child,main>details>section>h2:first-child{font-size:19px;margin-bottom:4px}
main>section>h2:first-child+.hint{margin-bottom:16px;max-width:820px}

/* AI queue cards */
.job-group{margin-top:20px}.job-group>h3{display:flex;align-items:center;gap:8px;font-size:13px;color:var(--soft);margin-bottom:10px}
.dot{width:8px;height:8px;border-radius:50%;padding:0!important}.dot.tone-alert{background:var(--danger)}.dot.tone-act{background:var(--accent)}.dot.tone-wait{background:var(--ok)}.dot.tone-done{background:#3f8f76}
.job-card{--agent:var(--accent);border:1px solid var(--line);background:var(--sunk);border-radius:14px;padding:14px 16px;margin-bottom:10px;border-left:3px solid var(--agent)}
.job-card.codex{--agent:var(--codex)}.job-card.claude{--agent:var(--claude)}
.job-main{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:12px;align-items:center}
.job-title{font-weight:600;font-size:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.job-meta{font-size:12px;color:var(--muted);margin-top:2px}.job-meta small.hint{font-size:11px}
.job-actions{display:flex;flex-wrap:wrap;gap:8px 10px;align-items:center;margin-top:10px;padding-left:46px}
.job-actions:empty{display:none}.job-actions form{margin:0}.job-actions details{flex:1 1 100%;margin:2px 0 0}
.job-actions button{padding:7px 13px;font-size:12px}
.job-actions form[action="/engine-cancel"] button{background:transparent;color:#ffb3c1;border:1px solid #5f2c3a;box-shadow:none}
.job-actions form[action="/engine-cross-review"] button{background:var(--panel2);color:var(--soft);border:1px solid var(--line2);box-shadow:none}.job-actions>div a{font-size:12.5px}

/* counts, inputs, review cards */
.count-chips{display:flex;flex-wrap:wrap;gap:10px}.count-chips span{display:flex;flex-direction:column;min-width:96px;padding:10px 14px;border-radius:12px;background:var(--sunk);border:1px solid var(--line)}
.count-chips strong{font-size:20px}
.confirm-input{min-width:12ch;border:2px solid var(--accent);background:#120f22;color:#fff;font-weight:700;letter-spacing:2px}
.review-card.codex{border-top:2px solid var(--codex)}.review-card.claude{border-top:2px solid var(--claude)}.review-card.codex>h3{color:var(--codex)}.review-card.claude>h3{color:var(--claude)}
.review-status .tone,td .tone,summary .tone,p .tone{vertical-align:middle}
section ul{padding-left:20px;color:var(--soft)}section ul li{margin:4px 0}
#team-management td form{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}#team-management td form label{display:flex;flex-direction:column;align-items:stretch;font-size:11px;color:var(--muted);gap:4px}
#team-management td form button{grid-column:1/-1;justify-self:start}#team-management td small{display:block}
td .empty{padding:18px 0}

/* web novel */
.page-head{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;margin-bottom:14px}.page-head h2{font-size:21px;margin-bottom:4px}
.head-actions{display:flex;gap:8px;flex-wrap:wrap}.crumbs{font-size:12px;color:var(--muted);margin-bottom:10px}.crumbs a{color:var(--soft)}
h3.sub{font-size:13px;color:var(--soft);margin:20px 0 10px}
.novel-create form{display:grid;grid-template-columns:2fr 1fr 3fr auto;gap:10px}.novel-create input{width:100%}
.novel-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px;margin-top:18px}
.novel-card{display:flex;gap:14px;padding:16px;border:1px solid var(--line);border-radius:14px;background:var(--sunk);color:var(--text);transition:border-color .15s,transform .15s}
.novel-card:hover{border-color:#4a4180;text-decoration:none;transform:translateY(-1px)}
.novel-cover{flex:none;width:54px;height:72px;border-radius:8px;display:grid;place-items:center;font-size:22px;font-weight:800;color:#fff;background:linear-gradient(160deg,#7d6cf2,#2b2650 70%);box-shadow:inset -4px 0 rgba(0,0,0,.25)}
.novel-info{min-width:0}.novel-info strong{display:block;font-size:15px}.novel-info small{display:block;margin:2px 0 6px}.novel-info p{font-size:12.5px;color:var(--soft);margin:0 0 6px}.novel-info time{font-size:11px;color:#6f7891}
.episode-list{display:grid;gap:6px}
.episode-row{display:grid;grid-template-columns:52px minmax(0,1fr) 150px 74px 86px;gap:12px;align-items:center;padding:11px 14px;border-radius:10px;background:var(--sunk);border:1px solid var(--line);color:var(--text)}
.episode-row:hover{border-color:#4a4180;text-decoration:none}.ep-no{font-weight:800;color:var(--accent)}.ep-title{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ep-chars{font-size:12px;color:var(--muted)}.episode-row time{font-size:11px;color:#6f7891;text-align:right}
.meter{height:4px;border-radius:4px;background:#232a3c;margin-top:4px;overflow:hidden}.meter span{display:block;height:100%;background:linear-gradient(90deg,#8f7dff,#5fd4b0)}
.episode-create form{display:flex;gap:10px;align-items:center;margin-top:14px}.episode-create input[name=title]{flex:1}.ep-next{font-weight:800;color:var(--accent);min-width:44px}
.editor-layout{display:grid;grid-template-columns:minmax(0,1fr) 230px;gap:18px;align-items:start}
.editor-main form{display:block;margin:0}.editor-label{display:flex;justify-content:space-between;flex-wrap:wrap;gap:6px;font-weight:600;font-size:13px;margin-bottom:8px}.editor-label .muted{font-weight:400;font-size:12px}
.manuscript-input{width:100%;min-height:560px;resize:vertical;font:15.5px/1.95 "Malgun Gothic","Apple SD Gothic Neo","Segoe UI",sans-serif;padding:20px 22px;background:#0c0f17;border:1px solid var(--line2);border-radius:12px;color:#e6e9f3;letter-spacing:.1px}
.editor-foot{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:10px 0}.editor-foot input{flex:1 1 260px}.editor-main button{margin-top:4px}
.manuscript{max-height:none;font:15px/1.95 "Malgun Gothic","Apple SD Gothic Neo",sans-serif;padding:20px 22px;color:#d9deea}
.old-banner{display:flex;flex-wrap:wrap;gap:10px;align-items:center;padding:10px 14px;border-radius:10px;background:#29234a;color:#d5c8ff;margin-bottom:10px;font-size:12.5px}.old-banner a{margin-left:auto}
.version-panel{position:sticky;top:76px;border:1px solid var(--line);border-radius:14px;background:var(--sunk);padding:14px;max-height:calc(100vh - 100px);overflow:auto}
.version-panel h3{font-size:13px;margin-bottom:8px}
.version-row{display:grid;grid-template-columns:auto 1fr;gap:2px 8px;align-items:center;padding:9px 10px;border-radius:9px;color:var(--text);border:1px solid transparent}
.version-row:hover{background:#171c28;text-decoration:none}.version-row.viewing{border-color:var(--accent);background:#1c1a31}
.version-row small{grid-column:1/-1;font-size:11px}.version-row .note{color:var(--soft)}
.msg.warn{background:#2b1820;border-color:#5f2c3a;color:#ffd3dc}
/* story bible + input preview */
#bible form,#context form{display:grid;gap:12px;align-items:start;margin:8px 0}
label.block{display:flex;flex-direction:column;align-items:stretch;gap:6px;font-size:12.5px;color:var(--soft);font-weight:600}
.field-row{display:flex;flex-wrap:wrap;gap:12px}.field-row>label{flex:0 1 220px}.field-row>label.grow{flex:1 1 280px}
#create-novel-order form{display:grid;gap:12px;align-items:start;max-width:860px}#create-novel-order form>button{justify-self:start}#create-novel-order textarea{width:100%;min-height:96px}#create-novel-order .field-row>label{display:flex;flex-direction:column;align-items:stretch;gap:6px;flex:1 1 220px;font-size:12.5px;color:var(--soft);font-weight:600}#create-novel-order .field-row input,#create-novel-order .field-row select{width:100%}
.bible-input,.ctx-input{width:100%;resize:vertical;font:14.5px/1.85 "Malgun Gothic","Apple SD Gothic Neo","Segoe UI",sans-serif;padding:14px 16px;background:#0c0f17;border:1px solid var(--line2);border-radius:12px;color:#e6e9f3}
.bible-input{min-height:300px}.ctx-input{min-height:130px}
#bible form>button,#context form>button{justify-self:start}
.bible-layout{display:grid;grid-template-columns:250px minmax(0,1fr);gap:18px;align-items:start}
.bible-list{border:1px solid var(--line);border-radius:14px;background:var(--sunk);padding:12px;position:sticky;top:76px;max-height:calc(100vh - 100px);overflow:auto}
.bible-list h3{font-size:12px;color:var(--muted);margin:6px 4px 8px}.bible-list h3+.hint{margin:0 4px 12px}
.bible-item{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:8px;align-items:center;padding:8px 9px;border-radius:9px;color:var(--text);font-size:13px;border:1px solid transparent}
.bible-item:hover{background:#171c28;text-decoration:none}.bible-item.active{border-color:var(--accent);background:#1c1a31}.bible-item.archived{opacity:.6}
.bible-title{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.bible-item small{font-size:10.5px}
.editor-title{font-size:15px;margin:2px 0 4px}.archive-form button{background:transparent;color:#ffb3c1;border:1px solid #5f2c3a;box-shadow:none;font-size:12px;padding:7px 12px}
.tag{font-size:10.5px;font-weight:700;padding:2px 7px;border-radius:6px;background:#20263a;color:#b9c1d8;white-space:nowrap}
.tag-character{background:#3a2a1f;color:#f6c39e}.tag-world{background:#1d2c3f;color:#9cc8f5}.tag-setting{background:#29234a;color:#d5c8ff}.tag-thread{background:#173430;color:#86e9c9}.tag-fact{background:#3b1d27;color:#ffb3c1}
.ctx-grid{display:grid;grid-template-columns:minmax(0,1fr) 280px;gap:18px;align-items:start}.ctx-main{display:grid;gap:12px}
.ctx-settings{border:1px solid var(--line);border-radius:14px;background:var(--sunk);padding:12px 14px;margin:0;display:grid;gap:4px;max-height:520px;overflow:auto}
.ctx-settings legend{font-size:12px;color:var(--muted);font-weight:700;padding:0 4px}
label.check{display:flex;gap:8px;align-items:center;font-size:13px;padding:6px 4px;border-radius:8px;cursor:pointer}label.check:hover{background:#171c28}
label.check input{width:16px;height:16px;min-height:0;accent-color:#9d8cff}
.ctx-settings button{margin-top:8px;justify-self:start;font-size:12px;padding:7px 12px}
.ctx-result{margin-top:10px;border-top:1px solid var(--line);padding-top:6px}
.budget{display:flex;height:12px;border-radius:6px;background:#1a2030;overflow:hidden;margin:6px 0 10px;border:1px solid var(--line)}.budget.over{border-color:var(--danger)}
.seg-instruction{background:#a596ff}.seg-manuscript{background:#5fd4b0}.seg-settings{background:#f0a678}.seg-continuity{background:#9cc8f5}
.budget-legend{list-style:none;padding:0;display:flex;flex-wrap:wrap;gap:6px 16px;font-size:12.5px;color:var(--soft)}.budget-legend .dot{display:inline-block;margin-right:6px;vertical-align:middle}
/* step 5: novel-first home, flow steps, dev tools grouped, wide writing screens */
.layout.wide{grid-template-columns:minmax(0,1fr);max-width:1320px}
.sidebar .dev-links a{font-size:12.5px;padding:7px 11px;color:#7f89a3}.sidebar .dev-links a svg{width:16px;height:16px;opacity:.6}
.dev-overview{margin-top:18px;background:transparent}.dev-overview>summary{font-size:13px}
#memory form{display:grid;gap:10px;margin:10px 0;align-items:start}#memory form>button{justify-self:start}
#memory .job-box form{display:grid}#memory .thread-form form{margin:6px 0}#memory .bible-input{min-height:220px}
#memory .summary-card p.hint{margin:4px 0 8px}
.continuity-box{display:grid;gap:6px}.continuity-box .thread-pick{display:grid;gap:2px;margin-top:4px}
.activity-list{list-style:none;padding:0;margin:4px 0 0;display:grid;gap:6px}
.activity-row{display:grid;grid-template-columns:34px minmax(0,1fr) auto auto;gap:12px;align-items:center;padding:10px 12px;border-radius:12px;background:var(--sunk);border:1px solid var(--line);color:var(--text)}
.activity-row:hover{border-color:#4a4180;text-decoration:none}.activity-row:hover .activity-go{color:var(--accent)}
.activity-icon{display:grid;place-items:center;width:30px;height:30px;border-radius:9px;font-size:12px;font-weight:800}
.activity-main{min-width:0}.activity-main strong{display:block;font-size:13.5px}.activity-main small{display:block;font-size:11.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.activity-row time{font-size:11px;color:#6f7891;white-space:nowrap}.activity-go{font-size:12px;color:var(--muted);white-space:nowrap}
@media(max-width:760px){.activity-row{grid-template-columns:30px minmax(0,1fr)}.activity-row time{grid-column:2}.activity-go{display:none}}
.home-row{display:grid;grid-template-columns:auto minmax(0,1fr) minmax(0,220px) auto;gap:14px;align-items:center;padding:12px 14px;margin:8px 0;border:1px solid var(--line);border-radius:12px;background:var(--sunk);color:var(--text)}
.home-task:hover{outline:1px solid var(--accent);outline-offset:2px;text-decoration:none}.home-title strong{display:block}.home-title small{font-size:11.5px}.home-where{font-size:13px;color:var(--soft);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.nav-tools{margin-top:20px;border-top:1px solid var(--line);padding-top:10px}.nav-tools summary{cursor:pointer;color:var(--soft);padding:8px}
.writing-live{display:grid;grid-template-columns:minmax(160px,230px) minmax(0,1fr);align-items:center;gap:24px;padding:18px 22px;margin:12px 0 22px;border:1px solid #6553a0;border-radius:16px;background:radial-gradient(ellipse at 15% 5%,#392a63,transparent 64%),var(--sunk)}
.writing-live .scene{width:100%;margin:0}.writing-live h3{margin:0 0 4px}.writing-live p{margin:6px 0}.writing-wave{display:flex;align-items:center;gap:5px;height:18px;margin-bottom:8px}.writing-wave i{height:12px;width:4px;border-radius:4px;background:#bba6ff;animation:writing-beat 1s ease-in-out infinite alternate}.writing-wave i:nth-child(2){animation-delay:.18s}.writing-wave i:nth-child(3){animation-delay:.36s}.writing-wave i:nth-child(4){animation-delay:.54s}
@keyframes writing-beat{from{transform:scaleY(.35);opacity:.5}to{transform:scaleY(1.35);opacity:1}}
@media(max-width:560px){.writing-live{grid-template-columns:1fr;gap:10px}.writing-live .scene{max-width:220px}}
.novel-cover.small{width:36px;height:48px;font-size:16px;border-radius:6px}
.flow-steps{list-style:none;display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding:0;margin:0 0 14px}
.flow-steps li{display:flex;align-items:center;gap:7px;font-size:12px;color:var(--muted);padding:6px 11px 6px 7px;border-radius:20px;background:var(--sunk);border:1px solid var(--line)}
.flow-steps li span{display:grid;place-items:center;width:20px;height:20px;border-radius:50%;background:#232a3c;font-size:11px;font-weight:700}
.flow-steps li.done{color:#8fe3c3}.flow-steps li.done span{background:#1f4a40;color:#8fe3c3}
.flow-steps li.current{color:#fff;border-color:var(--accent);background:#1c1a31}.flow-steps li.current span{background:var(--accent);color:var(--accent-ink)}
.flow-steps li.next-hint{background:transparent;border:0;margin-left:auto;font-size:12.5px}
@media(max-width:760px){.home-row{grid-template-columns:auto minmax(0,1fr)}.home-row .home-where{grid-column:2}.home-row .tone{grid-column:2;justify-self:start}.flow-steps li.next-hint{margin-left:0}}
/* step 4: confirmation, summaries, hand-over */
.series-box{border:1px solid var(--line);border-radius:12px;background:#151a26;padding:12px;margin-bottom:14px;font-size:12.5px}
.series-box h3{font-size:13px;margin-bottom:8px}.series-box p{margin:0 0 8px}.series-box form{margin:4px 0 10px}.series-box form button{font-size:12px;padding:7px 12px}
.series-summary small{display:block;margin-top:4px;color:var(--soft);line-height:1.5}.warn-text{color:#ffcf7a}
.summary-card{border:1px solid var(--line);border-radius:14px;background:var(--sunk);padding:12px 14px;margin:10px 0}.summary-card.approved{border-color:#3f8f76}
.summary-head{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:6px}.summary-head small{margin-left:auto}
.summary-card pre{margin:6px 0;max-height:240px}.summary-card form{margin:6px 0 0}
#summary form{display:grid;gap:10px;margin:10px 0}#summary form button{justify-self:start}
.handover{border:1px dashed var(--line2);border-radius:12px;padding:10px 12px;font-size:12.5px}.handover ul{margin:6px 0 0;padding-left:18px}.handover li{margin:4px 0}
.small-btn{font-size:12px!important;padding:6px 11px!important}
/* AI job page */
.page-head h2 .tone{font-size:11.5px;vertical-align:middle;margin-left:6px}
.job-box{border:1px solid var(--line);border-radius:14px;background:var(--sunk);padding:14px 16px;margin:10px 0 14px}
.job-box form{display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end;margin:4px 0}.job-box label.block{flex:1 1 280px}
.cancel-form button{background:transparent;color:#ffb3c1;border:1px solid #5f2c3a;box-shadow:none;font-size:12px;padding:7px 12px}
.ctx-jobs{margin-top:18px;border-top:1px solid var(--line);padding-top:6px}.ctx-jobs .version-row{margin-bottom:4px;background:var(--sunk);border-color:var(--line)}
.limit-form form{display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end;margin:6px 0 12px}.limit-form label.block{flex:0 1 220px}
@media(max-width:980px){.bible-layout,.ctx-grid{grid-template-columns:1fr}.bible-list{position:static;max-height:none}}

@media(min-width:1500px){.agent-grid{gap:20px}}
@media(max-width:980px){.editor-layout{grid-template-columns:1fr}.version-panel{position:static;max-height:none}.novel-create form{grid-template-columns:1fr 1fr}.novel-create button{grid-column:1/-1;justify-self:start}}
@media(max-width:760px){.episode-row{grid-template-columns:44px minmax(0,1fr) 70px}.episode-row .ep-chars,.episode-row time{display:none}.page-head{display:block}.head-actions{margin-top:10px}.manuscript-input{min-height:420px;font-size:15px;padding:14px}.novel-create form{grid-template-columns:1fr}}
@media(max-width:760px){.job-main{grid-template-columns:auto minmax(0,1fr)}.job-main>.tone{grid-column:2;justify-self:start}.job-actions{padding-left:0}.job-title{white-space:normal}#team-management td form{grid-template-columns:1fr 1fr}}
@media(max-width:1180px){.layout{grid-template-columns:minmax(0,1fr)}.rail{display:grid;grid-template-columns:1fr 1fr;gap:14px}.rail-card{margin:0}}
@media(max-width:980px){.agent-grid{grid-template-columns:1fr}}
@media(max-width:760px){.app{display:block}.sidebar{position:static;height:auto;padding:14px 14px 10px;backdrop-filter:none}.brand-sub,.sidebar .nav-label,.sidebar .foot{display:none}
.sidebar nav{margin-top:12px;display:flex;overflow:auto;gap:4px;padding-bottom:4px}.sidebar nav a{white-space:nowrap;font-size:12.5px;padding:7px 10px}.sidebar nav a svg{width:15px;height:15px}
.topbar{padding:0 16px;height:52px;position:static}.crumb{font-size:12px}.layout{padding:18px 14px 30px}.welcome{display:block}.welcome>.button{margin-top:12px}.welcome h1{font-size:22px}
.metrics{gap:8px}.metric{display:block;padding:10px 12px}.metric small{font-size:11px;display:block}.metric strong{font-size:22px}
.rail{display:block}.rail-card{margin-bottom:12px}section,.panel{padding:16px}table{min-width:560px}section:has(>table){overflow:auto}
.stage-strip{gap:3px}.stage-strip span{font-size:10px;padding:7px 2px 9px}.flow-row{grid-template-columns:1fr;gap:4px}#workflows>form{grid-template-columns:repeat(2,minmax(0,1fr))}}
/* category hub, consent, stage bar, work list, AI meeting room, settings */
a.badge{text-decoration:none}
.hub-cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:0 0 18px}
.hub-card{display:flex;flex-direction:column;gap:4px;padding:16px 18px;border-radius:16px;background:var(--panel);border:1px solid var(--line);text-decoration:none;color:var(--text);transition:transform .15s,border-color .15s}
.hub-card:hover{transform:translateY(-2px);border-color:var(--accent)}.hub-card small{color:var(--muted);font-weight:600}.hub-card strong{font-size:16px}
.hub-card span{margin-top:auto;color:var(--accent);font-size:12.5px;font-weight:600}
.hub-work{box-shadow:inset 3px 0 0 var(--warn)}.hub-library{box-shadow:inset 3px 0 0 var(--accent)}.hub-team{box-shadow:inset 3px 0 0 var(--codex)}.hub-settings{box-shadow:inset 3px 0 0 var(--claude)}
fieldset.consent{border:1px solid var(--line2);border-radius:14px;padding:12px 16px 14px;margin:6px 0 0;background:var(--sunk)}
fieldset.consent legend{padding:0 6px;font-weight:700;color:var(--soft);font-size:13px}
.consent-facts{margin:4px 0 10px;padding-left:18px;color:var(--soft);font-size:13px}.consent-facts li{margin:2px 0}
.consent-check{display:flex;gap:8px;align-items:flex-start;font-weight:600;color:var(--text);cursor:pointer}.consent-check input{width:18px;height:18px;margin-top:2px;accent-color:var(--accent)}
fieldset.mode-pick{border:1px solid var(--line2);border-radius:14px;padding:10px 14px 12px;margin:0;display:grid;grid-template-columns:1fr 1fr;gap:10px}
fieldset.mode-pick legend{padding:0 6px;font-weight:700;color:var(--soft);font-size:13px}
.mode-option{display:flex;gap:10px;align-items:flex-start;padding:10px 12px;border-radius:12px;background:var(--sunk);border:1px solid var(--line);cursor:pointer}
.mode-option:has(input:checked){border-color:var(--accent);box-shadow:0 0 0 3px rgba(165,150,255,.15)}.mode-option input{margin-top:3px;accent-color:var(--accent)}
.mode-option span{display:flex;flex-direction:column}.mode-option small{font-size:12px}
@media(max-width:760px){fieldset.mode-pick{grid-template-columns:1fr}}
.stage-bar{display:flex;gap:6px;list-style:none;padding:0;margin:8px 0 14px;flex-wrap:wrap}
.stage-bar li{padding:5px 12px;border-radius:999px;border:1px solid var(--line2);color:var(--muted);font-size:12.5px;font-weight:600}
.stage-bar li.done{color:var(--ok);border-color:#2f5d4f;background:#12241f}.stage-bar li.now{color:var(--accent-ink);background:var(--accent);border-color:var(--accent);animation:stagepulse 1.6s ease-in-out infinite}
.stage-bar li.paused{color:#2a1f05;background:var(--warn);border-color:var(--warn)}
@keyframes stagepulse{50%{box-shadow:0 0 0 5px rgba(165,150,255,.18)}}
.shelf-progress{display:block;height:6px;border-radius:999px;background:var(--line);overflow:hidden;margin:6px 0 2px}.shelf-progress i{display:block;height:100%;background:linear-gradient(90deg,var(--accent),var(--codex))}
.work-list{display:grid;gap:8px;margin-bottom:8px}
.work-row{display:grid;grid-template-columns:auto 1fr auto auto;gap:14px;align-items:center;padding:12px 14px;border-radius:14px;background:var(--panel2);border:1px solid var(--line);text-decoration:none;color:var(--text)}
.work-row:hover{border-color:var(--accent)}.work-main{display:flex;flex-direction:column;min-width:0}.work-main small{color:var(--muted)}.row-note{color:var(--warn)!important}
.work-go{color:var(--accent);font-size:12.5px;font-weight:600;white-space:nowrap}.work-row.state-running{box-shadow:inset 3px 0 0 var(--codex)}
.meeting{position:relative;height:300px;margin:6px 0 18px;border-radius:18px;background:radial-gradient(closest-side,#1d2333,#10141d);border:1px solid var(--line)}
.meeting-table{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);width:min(62%,460px);padding:18px 20px;border-radius:50%/42%;background:linear-gradient(#3a2b20,#2a1e16);border:2px solid #4a3828;text-align:center;box-shadow:0 18px 40px rgba(0,0,0,.4)}
.meeting-table strong{display:block;margin-bottom:4px}.meeting-table small{color:#d9c7b5}.meeting-table .stage-bar{justify-content:center;margin:6px 0 0}
.seat{position:absolute;display:flex;flex-direction:column;align-items:center;gap:2px;width:110px;text-align:center}.seat small{color:var(--muted);font-size:11.5px}
.seat-avatar{width:46px;height:46px;border-radius:50%;display:grid;place-items:center;font-weight:800;font-size:18px;background:var(--panel2);border:2px solid var(--line2)}
.seat-me{left:50%;top:10px;transform:translateX(-50%)}.seat-lead{left:50%;bottom:8px;transform:translateX(-50%)}.seat-codex{left:18px;top:50%;transform:translateY(-50%)}.seat-claude{right:18px;top:50%;transform:translateY(-50%)}
.seat-codex .seat-avatar{color:var(--codex);border-color:var(--codex)}.seat-claude .seat-avatar{color:var(--claude);border-color:var(--claude)}.seat-me .seat-avatar{color:var(--accent)}.seat-lead .seat-avatar{color:var(--warn)}
.seat.speaking .seat-avatar{animation:speak 1.2s ease-in-out infinite}
.lamp{display:inline-block;width:9px;height:9px;border-radius:50%;flex:none}
.lamp-ok{background:var(--ok);box-shadow:0 0 0 3px rgba(111,220,178,.2)}
.lamp-busy,.lamp-example-busy{background:var(--warn);box-shadow:0 0 0 3px rgba(255,207,122,.22)}
.lamp-busy{animation:blink 1.2s infinite}
.lamp-down{background:var(--danger);box-shadow:0 0 0 3px rgba(255,122,142,.22)}
.seat-avatar{position:relative}.seat-avatar .lamp{position:absolute;right:-2px;bottom:-2px;width:12px;height:12px;border:2px solid var(--panel)}
.lamp-legend{display:flex;flex-wrap:wrap;gap:14px;font-size:12.5px;color:var(--soft);margin:6px 0 0}.lamp-legend span{display:inline-flex;align-items:center;gap:7px}
.agent-id strong{white-space:nowrap}.agent.link-ok .agent-head,.agent.link-busy .agent-head,.agent.link-down .agent-head{flex-wrap:wrap;row-gap:8px}
.link-chip{font-size:11px;font-weight:700;padding:4px 10px;border-radius:20px;display:inline-flex;align-items:center;gap:7px;white-space:nowrap}
.link-ok .link-chip{background:#12241f;color:var(--ok)}.link-busy .link-chip{background:#2e2614;color:var(--warn)}.link-down .link-chip{background:#2b1218;color:var(--danger)}
.agent.link-ok{box-shadow:inset 0 3px 0 var(--ok)}.agent.link-busy{box-shadow:inset 0 3px 0 var(--warn)}.agent.link-down{box-shadow:inset 0 3px 0 var(--danger)}
.lamp-why{margin:6px 0 0;font-size:12.5px;color:var(--danger)}
.room-tabs{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 14px;padding:4px;background:var(--panel2);border:1px solid var(--line);border-radius:12px;width:max-content;max-width:100%}
.room-tabs a{padding:7px 14px;border-radius:9px;font-size:13px;font-weight:700;color:var(--soft);text-decoration:none}.room-tabs a.on{background:var(--accent);color:var(--accent-ink)}
.team-bar{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;padding:12px 16px;margin:0 0 14px;background:var(--panel2);border:1px solid var(--line);border-radius:14px}
.team-book{display:flex;flex-wrap:wrap;align-items:center;gap:10px}.team-book small{color:var(--muted);font-size:11.5px}.team-book .stage-bar{margin:0}
.team-counts{display:flex;flex-wrap:wrap;gap:6px;align-items:center}.team-counts>span:not(.link-chip){font-size:11.5px;font-weight:700;padding:4px 10px;border-radius:20px;background:#20263a;color:var(--soft)}
.team-layout{display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:16px;align-items:start}
.team-lead{display:grid;grid-template-columns:minmax(200px,300px) minmax(0,1fr);border:1px solid var(--line);border-radius:16px;background:var(--panel);margin:0 0 14px}
.team-lead .scene{border:0;border-right:1px solid var(--line);height:100%;object-fit:cover}.team-lead-info{min-width:0}
.role-card{--agent:var(--accent)}.role-card.codex{--agent:var(--codex)}.role-card.claude{--agent:var(--claude)}
@media(max-width:1200px){.team-layout{grid-template-columns:1fr}}
@media(max-width:640px){.team-lead{grid-template-columns:1fr}.team-lead .scene{border-right:0;border-bottom:1px solid var(--line)}}
.link-chip.link-ok{background:#12241f;color:var(--ok)}.link-chip.link-busy{background:#2e2614;color:var(--warn)}.link-chip.link-down{background:#2b1218;color:var(--danger)}
.role-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:12px}
.role-card{margin:0;padding:12px 12px 10px;border:1px solid var(--line);border-radius:14px;background:var(--panel)}
.role-card .scene{border-radius:10px;border:1px solid var(--line);margin:8px 0}.role-card h4{margin:8px 0 2px;font-size:14px}.role-card h4 em{font-style:normal;font-size:11px;color:var(--warn);font-weight:700}
.role-duty{margin:0;font-size:12px;color:var(--muted);min-height:32px}.role-card .status-line{margin:0;font-size:12.5px;color:var(--soft);font-weight:600}.role-note{margin:4px 0 0;font-size:11.5px;color:var(--muted)}
.role-head{display:flex;justify-content:space-between;align-items:center;gap:6px}
.dept{font-size:10.5px;font-weight:800;padding:3px 8px;border-radius:20px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.dept-A{background:#1e2a44;color:#8fb4ff}.dept-B{background:#2b2140;color:#c9a8ff}.dept-C{background:#1a2f29;color:#7fe0bd}.dept-D{background:#33261a;color:#ffc78a}.dept-E{background:#2f1d2a;color:#ff9cc8}
.role-chip{font-size:11px;font-weight:700;padding:3px 9px;border-radius:20px;background:#20263a;color:#b9c1d8;white-space:nowrap}
.r-running .role-chip{background:#2e2614;color:var(--warn)}.r-running{box-shadow:inset 0 3px 0 var(--warn)}.r-failed .role-chip{background:#2b1218;color:var(--danger)}
.r-planned{opacity:.62}.r-planned .role-chip{background:transparent;border:1px dashed #3a4157;color:var(--muted)}
.settings-card.wide{grid-column:1/-1}
.share-bar{display:flex;height:28px;border-radius:10px;overflow:hidden;border:1px solid var(--line);margin:6px 0 10px;background:#141924}
.share-bar i{display:flex;align-items:center;justify-content:center;font-style:normal;font-size:12px;font-weight:800;min-width:0;white-space:nowrap;overflow:hidden}
.share-claude{background:color-mix(in srgb,var(--claude) 30%,#141924);color:var(--claude)}.share-codex{background:color-mix(in srgb,var(--codex) 26%,#141924);color:var(--codex)}
.table-wrap{overflow-x:auto;margin:0 0 12px}
.role-table{width:100%;border-collapse:collapse;font-size:13px}.role-table th,.role-table td{padding:8px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:middle}
.role-table thead th{font-size:11.5px;color:var(--muted);font-weight:700}.role-table td small{display:block;color:var(--muted);font-size:11.5px;margin-top:2px}
.role-table .dept-row th{padding-top:14px;border-bottom:0}.role-table td.load b{font-size:15px}.role-table select{min-width:96px}
.role-table label.inline{display:inline-flex;gap:6px;align-items:center;white-space:nowrap}
#create-novel-order form:has(input[name=mode][value=dept]:checked) .agent-pick{display:none}
.dept-report{margin:8px 0;border:1px solid var(--line);border-radius:12px;padding:8px 14px;background:var(--panel2)}
.dept-report>summary{cursor:pointer;font-weight:700}.report-role h4{margin:12px 0 6px;font-size:14px}.report-role h4 small{color:var(--muted);font-weight:500}
.report{white-space:pre-wrap;font:13.5px/1.75 "Malgun Gothic","Apple SD Gothic Neo",sans-serif;background:var(--sunk);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin:0;color:var(--soft);max-height:320px;overflow:auto}
.fact-list{list-style:none;padding:0;margin:0 0 14px;display:grid;gap:10px}
.fact{border:1px solid var(--line);border-radius:12px;padding:10px 14px;background:var(--panel2)}.fact-approved{box-shadow:inset 3px 0 0 var(--ok)}
.fact-rejected,.fact-retired{opacity:.6}.fact-head{display:flex;flex-wrap:wrap;gap:6px;align-items:center}.fact-head small{color:var(--muted)}
.fact-cert,.fact-kind{font-size:11px;font-weight:700;padding:2px 8px;border-radius:20px;background:#20263a;color:var(--soft)}
.cert-confirmed{background:#12241f;color:var(--ok)}.cert-claim{background:#29234a;color:#d5c8ff}.cert-guess{background:#2e2614;color:var(--warn)}.cert-proposal{background:#1e2a44;color:#8fb4ff}
.fact-text{margin:8px 0 4px}.fact-quote{margin:0 0 6px;padding:6px 10px;border-left:3px solid var(--line2);color:var(--muted);font-size:13px}
.fact-actions{display:flex;flex-wrap:wrap;gap:6px}.fact-actions form{margin:0}
.report.old{opacity:.7;margin-top:6px}.report-history summary{font-size:12px;color:var(--muted);cursor:pointer;margin-top:6px}
@keyframes speak{50%{box-shadow:0 0 0 8px rgba(165,150,255,.22);transform:scale(1.06)}}
.room-grid{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(260px,1fr);gap:16px;align-items:start}.room-grid .agent-grid{grid-template-columns:1fr 1fr}
.minutes{background:var(--panel2);border:1px solid var(--line);border-radius:16px;padding:14px;max-height:620px;overflow:auto}
.minutes h3{margin:0 0 4px}.minutes .legend span{font-size:11px;padding:1px 8px;border-radius:999px;margin-right:4px}
.minutes article{border-left:3px solid var(--line2);padding:6px 10px;margin:8px 0;border-radius:0 10px 10px 0;background:var(--sunk)}.minutes article p{margin:2px 0;font-size:13px}
.minutes time{color:var(--muted);font-size:11.5px;margin-left:6px}
.kind-order{border-left-color:var(--claude)!important}.legend .kind-order{background:#3a2618;color:var(--claude)}
.kind-report{border-left-color:var(--ok)!important}.legend .kind-report{background:#12241f;color:var(--ok)}
.kind-alert{border-left-color:var(--danger)!important}.legend .kind-alert{background:#2b1218;color:var(--danger)}
.settings-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}.settings-card{background:var(--panel2);border:1px solid var(--line);border-radius:16px;padding:16px}
.settings-card h3{margin-top:0}.settings-card .big{font-size:28px;font-weight:800;margin:4px 0}.settings-card form{display:grid;gap:8px}.settings-card form button{justify-self:start}
@media(max-width:980px){.hub-cards{grid-template-columns:repeat(2,minmax(0,1fr))}.room-grid,.settings-grid{grid-template-columns:1fr}}
@media(max-width:760px){.hub-cards,.room-grid .agent-grid{grid-template-columns:1fr}.work-row{grid-template-columns:auto 1fr}.work-row .tone,.work-go{grid-column:2}
.meeting{height:360px}.meeting-table{width:78%;padding:12px}.seat{width:84px}.seat-codex{left:4px}.seat-claude{right:4px}
.sidebar nav{align-items:flex-start}.sidebar nav>a{flex:none}.sidebar nav .nav-tools{flex:none}}
'''

STAGE_LABELS=['기획','설계','코딩','테스트','검토']
WF_STATE={'READY':'시작 전','WAITING':'진행 중','COMPLETE':'완료'}
JOB_STATE={'QUEUED':'실행 승인 대기','RUNNING':'작업 중','SUCCEEDED':'완료','FAILED':'실패','CANCELLED':'취소'}
AGENT_NAME={'codex':'Codex','claude':'Claude'}
EVENT_KIND={'project':'프로젝트 생성','task':'작업 등록','state':'상태 변경','decision':'관리자 결정','submission':'결과 제출'}

def short_id(value):
    """Short, readable id; the full id stays available on hover."""
    value=str(value)
    return f'<span class="id" title="{e(value)}">#{e(value[:8])}</span>'

def fmt_time(value):
    """Epoch seconds or ISO text → 'MM-DD HH:MM' in local time; unknown text is returned unchanged."""
    from datetime import datetime
    try:
        if isinstance(value,(int,float)):
            moment=datetime.fromtimestamp(value)
        else:
            moment=datetime.fromisoformat(str(value).replace(' UTC','+00:00')).astimezone()
        return moment.strftime('%m-%d %H:%M')
    except (ValueError,OverflowError,OSError):
        return str(value)

def _current(wf):
    return [job for job in wf.get('jobs',[]) if job[0]==wf['stage']]

def urgency(wf):
    """Lower is more urgent: what needs the operator first."""
    current=_current(wf)
    if wf['state']=='COMPLETE': return 9
    if any(job[3] in ('FAILED','CANCELLED') for job in current): return 0
    if current and all(job[3]=='SUCCEEDED' and job[4] for job in current): return 1
    if any(job[3]=='QUEUED' for job in current): return 2
    if any(job[3]=='RUNNING' for job in current): return 3
    if wf['state']=='READY': return 4
    return 5

TONE={0:'alert',1:'act',2:'act',3:'wait',4:'idle',5:'idle',9:'done'}

def next_action(wf):
    current=_current(wf)
    if wf['state']=='READY':
        return '첫 단계를 등록하세요', '목표와 역할을 확인한 뒤 기획 작업을 등록할 수 있습니다.'
    if any(job[3] in ('FAILED','CANCELLED') for job in current):
        return '작업 결과를 확인하세요', '실패하거나 취소된 작업이 있습니다. 대기열에서 상세 내용을 확인하세요.'
    if any(job[3]=='RUNNING' for job in current):
        return 'AI가 작업 중입니다', '새로고침하면 최신 상태를 확인할 수 있습니다.'
    if current and all(job[3]=='SUCCEEDED' and job[4] for job in current):
        return '결과를 검토하고 다음 단계로 진행하세요', '단계 진행 화면에서 검증 조건을 확인할 수 있습니다.'
    if any(job[3]=='QUEUED' for job in current):
        return '실행 승인이 필요합니다', 'AI 대기열에서 입력 내용과 시간을 확인한 뒤 실행을 승인하세요. LIVE가 꺼져 있으면 실행되지 않습니다.'
    return '등록된 작업을 확인하세요', 'AI 대기열에서 실행 준비 상태와 필요한 승인을 확인하세요.'

def workflow_link(wf,revisions):
    return '/revision-cycle?revision_id='+wf['id'] if wf['id'] in revisions else '/?view=workflows#wf-'+wf['id']

def stage_strip(wf):
    out='<div class="stage-strip">'
    for i,label in enumerate(STAGE_LABELS):
        state='done' if i<wf['stage'] or wf['state']=='COMPLETE' else 'current' if i==wf['stage'] else ''
        out+=f'<span class="{state}">{i+1} · {label}</span>'
    return out+'</div>'

def job_index(workflows):
    """job_id → (stage label, workflow goal) for human-readable job references."""
    index={}
    for wf in workflows:
        for job in wf.get('jobs',[]):
            if 0<=job[0]<len(STAGE_LABELS): index[job[2]]=(STAGE_LABELS[job[0]],wf['goal'])
    return index

def activity_items(rows,workflows):
    """engine_events rows (state, job_id, created_at, agent) → (title, detail, time) for the rail."""
    index=job_index(workflows); items=[]
    for state,job_id,created,agent in rows:
        stage,goal=index.get(job_id,('',''))
        title=f'{AGENT_NAME.get(agent,agent or "AI")} · {JOB_STATE.get(state,state)}'
        detail=(f'{stage} · {goal[:48]}' if goal else f'작업 #{str(job_id)[:8]}')
        items.append((title,detail,fmt_time(created)))
    return items

# ---------------------------------------------------------------- illustrations

AGENT_COLOR={'codex':('#5fd4b0','#1f4a40'),'claude':('#f0a678','#5a3626')}
SCENE_STATE={'RUNNING':'running','QUEUED':'queued','SUCCEEDED':'done','FAILED':'failed','CANCELLED':'failed'}

def _screen(mode,main):
    """Monitor contents for one job state (screen area x 99..213, y 53..119)."""
    if mode=='running':
        rows=[(0,48,main),(10,66,'#8a94ab'),(10,40,'#a596ff'),(20,58,'#8a94ab'),(0,30,main),(10,72,'#8a94ab')]
        out='<rect x="99" y="53" width="114" height="66" rx="4" fill="url(#G-glow)" class="glow"/>'
        for i,(indent,width,color) in enumerate(rows):
            out+=f'<rect class="code" x="{108+indent}" y="{61+i*9}" width="{width}" height="4" rx="2" fill="{color}" style="animation-delay:{i*.45:.2f}s"/>'
        return out+f'<rect class="cursor" x="{108}" y="{61+6*9}" width="6" height="5" rx="1" fill="{main}"/>'
    if mode=='queued':
        return ('<g class="pulse"><path d="M146 68h20M146 104h20M148 68c0 11 8 13 8 18s-8 7-8 18M164 68c0 11-8 13-8 18s8 7 8 18" '
                'stroke="#d5c8ff" stroke-width="2.6" fill="none" stroke-linecap="round"/><path d="M150 102h12l-6-7z" fill="#d5c8ff"/></g>')
    if mode=='done':
        return ('<circle cx="156" cy="86" r="17" fill="#6fdcb2" fill-opacity=".12" stroke="#6fdcb2" stroke-width="2.6"/>'
                '<path d="M148 86l6 6 11-12" stroke="#6fdcb2" stroke-width="3" fill="none" stroke-linecap="round" stroke-linejoin="round"/>')
    if mode=='failed':
        return ('<path class="pulse" d="M156 68l19 33h-38z" fill="#ff7a8e" fill-opacity=".12" stroke="#ff7a8e" stroke-width="2.6" stroke-linejoin="round"/>'
                '<path d="M156 79v11" stroke="#ff7a8e" stroke-width="3" stroke-linecap="round"/><circle cx="156" cy="96" r="1.9" fill="#ff7a8e"/>')
    return '<rect x="122" y="84" width="68" height="3" rx="1.5" fill="#1f2638"/><rect x="138" y="92" width="36" height="3" rx="1.5" fill="#1f2638"/>'

def _eyes(mode,main):
    if mode=='running':   # looking at the monitor
        return f'<g class="eyes" style="transform-origin:268px 84px"><rect x="256" y="79" width="7" height="9" rx="3.5" fill="{main}"/><rect x="269" y="79" width="7" height="9" rx="3.5" fill="{main}"/></g>'
    if mode=='done':
        return f'<path d="M259 86q4-6 8 0M273 86q4-6 8 0" stroke="{main}" stroke-width="2.4" fill="none" stroke-linecap="round"/>'
    if mode=='failed':
        return '<path d="M259 80l6 6M265 80l-6 6M273 80l6 6M279 80l-6 6" stroke="#ff7a8e" stroke-width="2.2" stroke-linecap="round"/>'
    if mode=='queued':
        return f'<g class="eyes" style="transform-origin:270px 84px"><rect x="260" y="79" width="7" height="9" rx="3.5" fill="{main}"/><rect x="273" y="79" width="7" height="9" rx="3.5" fill="{main}"/></g>'
    return '<path d="M259 85h8M273 85h8" stroke="#5b6580" stroke-width="2.4" stroke-linecap="round"/>'

def scene(agent,state,uid=None):
    """Inline SVG desk scene. `state` is an engine job state or None (no job)."""
    main,deep=AGENT_COLOR.get(agent,('#a596ff','#2b2650'))
    mode=SCENE_STATE.get(state,'idle')
    g=f'{uid or agent}-'   # unique gradient ids per card (uid when one page shows several desks of one AI)
    screen_fill={'running':'#0a1520','failed':'#1a0d13'}.get(mode,'#090c14')
    lit=mode!='idle'
    arm=('<path class="arm" d="M252 112q-16 4-26 14" stroke="'+deep+'" stroke-width="8" fill="none" stroke-linecap="round"/><circle class="arm" cx="225" cy="127" r="4.5" fill="#c9d1e3"/>'
         if mode=='running' else '<path d="M251 112q-7 10-2 21" stroke="'+deep+'" stroke-width="8" fill="none" stroke-linecap="round"/>')
    extra=('<text class="zz" x="296" y="64" font-size="11" fill="#6f7891" font-weight="700">z</text><text class="zz" x="303" y="56" font-size="9" fill="#6f7891" font-weight="700">z</text>'
           if mode=='idle' else '')
    svg=(f'<svg class="scene" viewBox="0 0 360 200" role="img" aria-label="{e(AGENT_NAME.get(agent,agent))}의 작업 책상 그림" xmlns="http://www.w3.org/2000/svg">'
         '<defs>'
         f'<linearGradient id="{g}wall" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1a2033"/><stop offset="1" stop-color="#121725"/></linearGradient>'
         f'<radialGradient id="{g}glow" cx=".5" cy=".5" r=".7"><stop offset="0" stop-color="{main}" stop-opacity=".22"/><stop offset="1" stop-color="{main}" stop-opacity="0"/></radialGradient>'
         f'<radialGradient id="{g}spill" cx=".5" cy="0" r="1"><stop offset="0" stop-color="{main}" stop-opacity="{".28" if lit else "0"}"/><stop offset="1" stop-color="{main}" stop-opacity="0"/></radialGradient>'
         f'<linearGradient id="{g}lamp" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffd59a" stop-opacity=".32"/><stop offset="1" stop-color="#ffd59a" stop-opacity="0"/></linearGradient>'
         '</defs>'
         # room
         f'<rect width="360" height="152" fill="url(#{g}wall)"/><rect y="152" width="360" height="48" fill="#0d1119"/><rect y="151" width="360" height="2" fill="#20273a"/>'
         # window with night sky
         '<rect x="22" y="20" width="66" height="52" rx="5" fill="#0a1121" stroke="#2a3350" stroke-width="2"/><path d="M55 21v50M23 46h64" stroke="#2a3350" stroke-width="1.5"/>'
         '<circle cx="74" cy="33" r="6" fill="#efe6c4" opacity=".85"/><circle cx="70" cy="31" r="5" fill="#0a1121"/>'
         '<circle cx="33" cy="30" r="1" fill="#cfd6ff"/><circle cx="44" cy="38" r=".8" fill="#cfd6ff"/><circle cx="36" cy="58" r=".9" fill="#cfd6ff"/><circle cx="66" cy="60" r=".8" fill="#cfd6ff"/>'
         # pin board
         '<rect x="118" y="14" width="76" height="26" rx="4" fill="#161c2b" stroke="#252d42"/>'
         f'<rect x="124" y="19" width="16" height="14" rx="2" fill="{main}" opacity=".55" transform="rotate(-4 132 26)"/><rect x="145" y="19" width="16" height="14" rx="2" fill="#a596ff" opacity=".5"/><rect x="166" y="20" width="16" height="13" rx="2" fill="#ffcf7a" opacity=".45" transform="rotate(5 174 26)"/>'
         # shelf
         '<rect x="296" y="44" width="54" height="3" rx="1.5" fill="#2a3247"/>'
         f'<rect x="302" y="26" width="7" height="18" rx="1.5" fill="{main}" opacity=".7"/><rect x="310" y="29" width="6" height="15" rx="1.5" fill="#a596ff" opacity=".6"/><rect x="317" y="24" width="8" height="20" rx="1.5" fill="#3a4157"/>'
         '<path d="M334 44c0-6 3-9 6-9s6 3 6 9z" fill="#2b3145"/><path d="M340 35c-4-6-1-11 2-12 1 5 0 9-2 12zM340 35c3-5 7-6 9-5-2 4-5 5-9 5z" fill="#3d7a63"/>'
         # chair + robot (desk drawn afterwards hides the lower body)
         '<rect x="238" y="92" width="64" height="58" rx="12" fill="#1a2030" stroke="#283048"/>'
         f'<rect x="248" y="100" width="44" height="46" rx="13" fill="{deep}"/><circle cx="270" cy="116" r="3.2" fill="{main}" class="led"/>'
         '<g class="head">'
         f'<path d="M270 62v-9" stroke="#8a94ab" stroke-width="2"/><circle class="led" cx="270" cy="51" r="3.4" fill="{main}"/>'
         f'<rect x="242" y="78" width="6" height="12" rx="3" fill="{deep}"/><rect x="292" y="78" width="6" height="12" rx="3" fill="{deep}"/>'
         '<rect x="246" y="62" width="48" height="39" rx="15" fill="#c9d1e3"/><rect x="246" y="62" width="48" height="12" rx="6" fill="#ffffff" opacity=".18"/>'
         '<rect x="252" y="73" width="36" height="20" rx="10" fill="#0d1220"/>'
         + _eyes(mode,main) +
         '</g>'
         + extra +
         # desk
         f'<ellipse cx="156" cy="133" rx="70" ry="5" fill="url(#{g}spill)"/>'
         '<rect x="28" y="131" width="304" height="8" rx="3" fill="#2b3145"/><rect x="32" y="139" width="296" height="7" fill="#1e2436"/>'
         '<rect x="42" y="146" width="6" height="44" fill="#1a2030"/><rect x="312" y="146" width="6" height="44" fill="#1a2030"/>'
         # lamp
         f'<polygon points="47,86 66,81 96,131 30,131" fill="url(#{g}lamp)"/>'
         '<ellipse cx="60" cy="130" rx="12" ry="2.6" fill="#3a4157"/><path d="M60 130l8-30-15-17" stroke="#3a4157" stroke-width="3" fill="none" stroke-linecap="round"/>'
         '<path d="M42 82l19-7 4 10z" fill="#4a5270"/>'
         # monitor
         '<rect x="151" y="120" width="10" height="11" fill="#39415a"/><rect x="138" y="128" width="36" height="3.5" rx="1.75" fill="#39415a"/>'
         '<rect x="94" y="48" width="124" height="76" rx="8" fill="#232a3c"/>'
         f'<rect x="99" y="53" width="114" height="66" rx="4" fill="{screen_fill}"/>'
         + _screen(mode,main).replace('G-glow',g+'glow') +
         # keyboard, mug
         '<rect x="178" y="126" width="52" height="5" rx="2" fill="#3b4360"/><path d="M183 128h42" stroke="#525b78" stroke-width="1" stroke-dasharray="2 2"/>'
         '<rect x="292" y="118" width="13" height="13" rx="2.5" fill="#3a4157"/><path d="M305 121h3a3 3 0 0 1 0 6h-3" stroke="#3a4157" stroke-width="2" fill="none"/>'
         '<path class="steam" d="M296 114c-2-3 2-4 0-8" stroke="#8a94ab" stroke-width="1.4" fill="none" stroke-linecap="round"/><path class="steam" d="M301 114c-2-3 2-4 0-8" stroke="#8a94ab" stroke-width="1.4" fill="none" stroke-linecap="round"/>'
         + arm +
         # floor plant
         '<rect x="8" y="170" width="20" height="22" rx="4" fill="#232a3c"/><path d="M18 170c-8-10-6-20 0-24 4 8 4 16 0 24zM18 170c4-9 12-12 16-10-3 7-9 10-16 10zM18 170c-5-7-13-8-16-6 3 6 9 7 16 6z" fill="#3d7a63"/>'
         '</svg>')
    return svg

# ---------------------------------------------------------------- icons

_ICON={
 'novels':'<path d="M5 4.5h9.5a2 2 0 0 1 2 2V20H7a2 2 0 0 1-2-2z"/><path d="M5 18a2 2 0 0 1 2-2h9.5M19 7v13"/><path d="M8.5 8.5h5M8.5 11.5h4"/>',
 'home':'<path d="M4 11l8-6.5 8 6.5v8.5a1 1 0 0 1-1 1h-4.5v-6h-5v6H5a1 1 0 0 1-1-1z"/>',
 'work':'<path d="M4 19.5h16"/><path d="M14.5 4.5l5 5L10 19H5v-5z"/><path d="M12.5 6.5l5 5"/>',
 'room':'<ellipse cx="12" cy="13" rx="7" ry="3.5"/><circle cx="5" cy="6.5" r="1.8"/><circle cx="12" cy="5" r="1.8"/><circle cx="19" cy="6.5" r="1.8"/><path d="M12 16.5v3.5"/>',
 'studio':'<circle cx="12" cy="12" r="3"/><path d="M12 3.5v2.5M12 18v2.5M3.5 12H6M18 12h2.5M6 6l1.8 1.8M16.2 16.2L18 18M6 18l1.8-1.8M16.2 7.8L18 6"/>',
 'workflows':'<rect x="3.5" y="4" width="6" height="6" rx="1.5"/><rect x="14.5" y="14" width="6" height="6" rx="1.5"/><path d="M9.5 7h4a3 3 0 0 1 3 3v4"/>',
 'queue':'<path d="M5 6.5h14M5 12h14M5 17.5h9"/>',
 'review':'<path d="M4 5h12v8H9l-5 4z"/><path d="M19 9h1v9l-3-2h-6"/>',
 'revision':'<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3"/><path d="M19.5 4.5v4.5H15"/>',
 'settings':'<circle cx="9" cy="8.5" r="3"/><path d="M3.5 19.5c0-3 2.5-5.5 5.5-5.5s5.5 2.5 5.5 5.5"/><path d="M16 5.5a3 3 0 0 1 0 6M20.5 19.5c0-2.4-1.3-4.4-3.3-5.2"/>',
 'approvals':'<path d="M12 3.5l7.5 3v5.5c0 4.6-3.2 7.6-7.5 8.5-4.3-.9-7.5-3.9-7.5-8.5V6.5z"/><path d="M9 12l2.2 2.2L15.5 10"/>',
 'logs':'<path d="M6.5 3.5h8l4 4v13h-12z"/><path d="M9.5 12h6M9.5 16h6M9.5 8h3"/>',
}
def icon(name):
    return ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            +_ICON[name]+'</svg>')

# ---------------------------------------------------------------- pages

def panels(content):
    """Split trusted renderer output at top-level sections, preserving forms verbatim."""
    depth=0; start=0; result=[]
    for match in re.finditer(r'</?section\b[^>]*>',content):
        if match.group().startswith('</'):
            depth-=1
            if depth==0: result.append(content[start:match.end()])
        else:
            if depth==0: start=match.start()
            depth+=1
    return result

def overview(workflows,jobs,projects,events,revisions):
    # Most urgent first; stable sort keeps the newest first within the same urgency.
    open_flows=sorted((wf for wf in workflows if wf['state']!='COMPLETE'),key=urgency)
    active=open_flows[0] if open_flows else None
    pending=sum(job[3]=='QUEUED' for job in jobs)
    attention=sum(urgency(wf)==0 for wf in open_flows)
    out='<div class="welcome"><div><div class="eyebrow">Your development workspace</div><h1>우리 팀의 작업 공간</h1><p class="muted">프로젝트의 흐름을 보고, 다음 작업을 결정하세요.</p></div><a class="button" href="/?view=workflows">＋ 새 작업</a></div>'
    out+=(f'<div class="metrics"><div class="metric"><small>진행 중 워크플로</small><strong>{len(open_flows)}</strong></div>'
          f'<div class="metric{" act" if pending else ""}"><small>실행 승인 대기 · 최근 작업</small><strong>{pending}</strong></div>'
          f'<div class="metric{" alert" if attention else ""}"><small>확인 필요 (실패·취소)</small><strong>{attention}</strong></div></div>')
    out+='<section><div class="focus-head"><div><div class="eyebrow">Next up</div><h2>지금 먼저 볼 작업</h2></div><span class="badge paused">관리자 승인 방식</span></div>'
    if active:
        out+=f'<h3>{e(active["goal"][:160])}</h3>'+stage_strip(active)
        title,description=next_action(active)
        out+=f'<div class="next-action tone-{TONE[urgency(active)]}"><strong>{e(title)}</strong><p>{e(description)}</p></div><a class="button" href="{e(workflow_link(active,revisions))}">작업 이어가기 →</a>'
        others=open_flows[1:6]
        if others:
            out+=f'<div class="flow-list"><h3>다른 진행 중 워크플로 · {len(open_flows)-1}건</h3>'
            for wf in others:
                stage=f'{wf["stage"]+1}/5 · {STAGE_LABELS[wf["stage"]]}' if 0<=wf['stage']<5 else ''
                out+=f'<a class="flow-row" href="{e(workflow_link(wf,revisions))}"><span class="flow-goal" title="{e(wf["goal"][:300])}">{e(wf["goal"][:120])}</span><span class="flow-stage">{e(stage)}</span><span class="tone tone-{TONE[urgency(wf)]}">{e(next_action(wf)[0])}</span></a>'
            if len(open_flows)>6: out+='<a href="/?view=workflows" class="hint">전체 워크플로 보기 →</a>'
            out+='</div>'
    else:
        out+='<div class="empty"><strong>새로운 프로젝트를 시작해 보세요</strong><p>목표를 정하면 기획부터 검토까지 한곳에서 관리할 수 있습니다.</p><a class="button" href="/?view=workflows">첫 협업 작업 만들기</a></div>'
    out+=('</section><div class="room"><div class="room-head"><div><div class="eyebrow">AI team room</div><h2>AI 팀 작업실</h2>'
          '<p class="muted">DB에 기록된 작업 상태를 그림으로 보여 줍니다. CLI 연결 상태와는 별개입니다.</p></div><a href="/?view=queue">전체 작업 보기 →</a></div><div class="agent-grid">')
    states={'QUEUED':'승인 대기','RUNNING':'작업 중','SUCCEEDED':'완료','FAILED':'실패','CANCELLED':'취소'}
    kinds={'implementation':'구현','review':'검토','test':'테스트'}
    index=job_index(workflows)
    for agent,caption in [('codex','구현과 검증 담당'),('claude','분석과 교차 검토 담당')]:
        job=next((j for j in jobs if j[1]==agent and j[3]=='RUNNING'),None) or next((j for j in jobs if j[1]==agent),None)
        status=states.get(job[3],job[3]) if job else '등록된 작업 없음'
        mode=SCENE_STATE.get(job[3],'idle') if job else 'idle'
        if job:
            stage,goal=index.get(job[0],(kinds.get(job[2],job[2]),''))
            line=e(stage)+(' · '+e(goal[:40]) if goal else '')
            recent='최근 작업: '+line+' '+short_id(job[0])
        else:
            recent='역할은 프로젝트마다 자유롭게 배정할 수 있습니다.'
        out+=(f'<section class="agent {agent} s-{mode}"><div class="agent-head"><div class="agent-id"><span class="avatar">{agent[0].upper()}</span>'
              f'<div><strong>{AGENT_NAME[agent]}</strong><small>{caption}</small></div></div><span class="state-chip">{e(status)}</span></div>'
              + scene(agent,job[3] if job else None) +
              f'<div class="agent-bottom"><p class="status-line">{e(status)}</p><p class="muted">{recent}</p><a href="/?view=queue">작업 및 결과 확인 →</a></div></section>')
    return out+'</div></div><div class="actions"><a class="button secondary" href="/review-room">교차 리뷰 회의실</a><a class="button secondary" href="/revision-cycle">수정 진행·재검토</a></div>'

def shell(content,message,live,path='/',home='',events=(),*,refresh=False,session=False):
    view=parse_qs(urlsplit(path).query).get('view',['home'])[0]
    main_links=[('home','홈 · 새 소설','/'),('work','작업실','/my-work'),('history','작업 이력','/work-history'),('novels','내 서재','/novels'),
                ('room','AI 회의실','/ai-room'),('studio','설정','/studio-settings')]
    admin_links=[('workflows','협업 워크플로','/?view=workflows'),('queue','AI 작업 대기열','/?view=queue'),('review','교차 리뷰 회의실','/review-room'),('revision','수정 진행·재검토','/revision-cycle'),
                 ('settings','프로젝트 · 팀 관리','/?view=settings'),('approvals','승인 관리','/?view=approvals'),('logs','작업 로그','/?view=logs')]
    if home:
        sections=panels(content)
        groups={'workflows':[], 'queue':[], 'approvals':[], 'logs':[], 'settings':[]}
        for section in sections:
            key=next((k for k,ident in [('workflows','workflows'),('queue','engine-queue'),('approvals','approvals'),('logs','activity-log')] if section.startswith(f'<section id="{ident}"')), 'settings')
            groups[key].append(section)
        if view in groups: content=''.join(groups[view])
        else:
            view='home'
            content=home() if callable(home) else home
    else:
        route=urlsplit(path).path.rstrip('/')
        view=('work' if route in ('/my-work','/novel-order','/novel-order-run','/novel-order-session','/novel-order-limit',
                                  '/novel-order-resolve','/novel-order-extend','/novel-batch-revise','/novel-revisions-run','/novel-revisions-cancel','/novel-revisions-stop')
              else 'history' if route=='/work-history'
              else 'room' if route=='/ai-room'
              else 'studio' if route in ('/studio-settings','/studio-limit')
              else 'novels' if route in ('/novels','/novel','/episode','/novel-create','/novel-rename','/episode-rename','/episode-create','/episode-save','/episode-restore',
                                   '/bible','/bible-save','/bible-archive','/bible-unarchive','/novel-context',
                                   '/novel-memory','/synopsis-save','/synopsis-approve','/thread-mark',
                                   '/synopsis-job-preview','/synopsis-job-queue','/novel-job-synopsis',
                                   '/thread-job-preview','/thread-job-queue','/novel-job-thread-mark',
                                   '/novel-write','/novel-write-queue',
                                   '/novel-order','/novel-order-run','/novel-order-session','/novel-order-limit',
                                   '/novel-order-resolve','/novel-order-extend','/novel-read',
                                   '/episode-facts','/fact-add','/fact-decide','/fact-ai',
                                   '/novel-job','/novel-job-run','/novel-limit','/novel-job-cancel','/novel-job-adopt',
                                   '/novel-job-summary','/episode-summary','/episode-confirm','/summary-save','/summary-approve',
                                   '/episode-export','/novel-export')
              else 'review' if route=='/review-room' else 'revision')
    def links(items):
        return ''.join(f'<a class="{"active" if key==view else ""}" href="{url}"'+(' aria-current="page"' if key==view else '')+f'>{icon("logs" if key=="history" else key)}<span>{title}</span></a>' for key,title,url in items)
    nav=links(main_links)
    if view not in ('workflows', 'logs') and any(key == view for key, _, _ in admin_links):
        content = '<p><a href="/?view=workflows">협업 워크플로로 돌아가기</a></p>' + content
    wide=view not in ('workflows', 'logs')
    current=next((title for key,title,_ in main_links+admin_links if key==view),'작업 공간')
    label = '실제 AI 호출 가능 · 시작할 때 동의' if live else '실제 AI 호출 꺼짐'
    live_badge=f'<a class="badge paused live{" on" if live else ""}" href="/studio-settings">{label}</a>'
    rail = ''
    if view == 'logs':
        activity = ''.join(
            f'<article><strong>{e(EVENT_KIND.get(kind, kind))}</strong>'
            f'<p class="muted">{e(subject)}</p><time>{e(fmt_time(created))}</time></article>'
            for kind, subject, created in events[:6]
        ) or '<div class="empty"><p>아직 활동이 없습니다.</p></div>'
        rail = ('<aside class="rail"><div class="rail-card"><h2>최근 활동</h2>' + activity
                + '<div class="links"><a href="/?view=approvals">승인 관리</a></div></div></aside>')
    elif view == 'workflows':
        rail = ('<aside class="rail"><div class="rail-card"><h2>관련 개발 도구</h2>'
                '<div class="links"><a href="/?view=queue">코드 작업 대기열</a><br>'
                '<a href="/?view=settings">코드 프로젝트 · 팀 관리</a><br>'
                '<a href="/review-room">교차 리뷰 회의실</a><br>'
                '<a href="/revision-cycle">수정 진행·재검토</a><br>'
                '<a href="/feedback">수정 피드백</a> · '
                '<a href="/revision-compare">수정 전후 비교</a></div></div></aside>')
    refresh_tag = '<meta http-equiv="refresh" content="2">' if refresh else ''
    return ('<!doctype html><html lang="ko"><head><meta charset="utf-8">'+refresh_tag+'<meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" type="image/png" href="/favicon.png"><title>AI Studio · 웹소설 작업실</title><style>'+CSS+'</style></head><body><div class="app">'
            '<aside class="sidebar"><a class="brand" href="/"><i>A</i> 웹소설 스튜디오</a><small class="brand-sub">연재 작업실</small><nav aria-label="주요 메뉴">'+nav+'</nav>'
            '<div class="foot">웹소설 스튜디오 · v0.51</div></aside>'
            '<div class="workspace"><header class="topbar"><span class="crumb">AI Studio / <strong>'+e(current)+'</strong></span>'+live_badge+'</header>'
            f'<div class="layout{" wide" if wide else ""}"><main>'+(f'<div class="msg" role="status">{e(message)}</div>' if message else '')+content+'<footer>작업 등록과 AI 실행은 별도입니다. 자동 실행·자동 병합 없음.</footer></main>'
            +rail+'</div></div></div></body></html>')
