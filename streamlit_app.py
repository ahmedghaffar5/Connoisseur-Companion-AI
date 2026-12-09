"""Connoisseur Companion Diamond — self-contained Streamlit v2 chat UI.

Upload this file at the repository root. Keep the working agent.py, catalog.py,
server.py, datasets and requirements.txt unchanged. No external frontend assets.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import os
import re
import threading
import uuid
from copy import deepcopy

MAX_INPUT = 1500
MAX_MESSAGES = 24
MAX_CHATS = 8
LOGGER = logging.getLogger(__name__)
GREETINGS = {
    'hi', 'hey', 'hello', 'good morning', 'good afternoon', 'good evening',
    'how are you', 'help', 'what can you do', 'who are you', 'thanks', 'thank you',
}


def new_session():
    first = new_conversation()
    return {'chats': [first], 'active': first['id'], 'ack': None, 'seen': []}


def new_conversation():
    return {'id': uuid.uuid4().hex, 'title': 'New conversation', 'route': 'dining', 'messages': []}


def active_chat(state):
    return next(c for c in state['chats'] if c['id'] == state['active'])


def public_state(state, mode, can_lock=False):
    return {'chats': state['chats'], 'active': state['active'], 'ack': state['ack'],
            'mode': mode, 'canLock': bool(can_lock)}


def make_title(question):
    title = ' '.join(question.split())
    return title[:53] + ('…' if len(title) > 53 else '')


def handle_event(state, event, runner, mode):
    """Pure session reducer. A caller supplies the real backend runner in production.

    The browser can request only supported actions. It cannot select or unlock
    the server's runtime mode, alter tool results, or supply model credentials.
    """
    if not isinstance(event, dict):
        return state
    event_id = event.get('id')
    if not isinstance(event_id, str) or not event_id or len(event_id) > 120:
        return state
    if event_id in state['seen']:
        return state
    state = deepcopy(state)
    state['seen'] = (state['seen'] + [event_id])[-100:]
    state['ack'] = event_id
    kind = event.get('type')
    chat = active_chat(state)
    if kind == 'new':
        if chat['messages']:
            new = new_conversation()
            state['chats'] = (state['chats'] + [new])[-MAX_CHATS:]
            state['active'] = new['id']
        return state
    if kind == 'select':
        if any(c['id'] == event.get('chat') for c in state['chats']):
            state['active'] = event['chat']
        return state
    if kind == 'delete':
        state['chats'] = [c for c in state['chats'] if c['id'] != event.get('chat')]
        if not state['chats']:
            state['chats'] = [new_conversation()]
        if not any(c['id'] == state['active'] for c in state['chats']):
            state['active'] = state['chats'][-1]['id']
        return state
    if kind == 'clear' or (kind == 'lock' and mode == 'watsonx'):
        fresh = new_session()
        fresh.update(ack=event_id, seen=state['seen'])
        return fresh
    if kind != 'send' or event.get('chat') != state['active']:
        return state
    question = event.get('question')
    if not isinstance(question, str) or not question.strip():
        return state
    question = question.strip()[:MAX_INPUT]
    route = 'general' if mode == 'watsonx' and event.get('route') == 'general' else 'dining'
    history = chat['messages'][-MAX_MESSAGES:]
    if not history:
        chat['title'] = make_title(question)
    chat['route'] = route
    user = {'role': 'user', 'content': question, 'route': route}
    reply = {'role': 'assistant', 'route': route, 'trace': []}
    normalized = re.sub(r'\s+', ' ', question.casefold()).strip(' !?.,')
    if route == 'dining' and normalized in GREETINGS:
        reply.update(content=(
            'Hello! I’m Connoisseur, your restaurant discovery companion. '
            'Ask me about a fictional restaurant, find a dining atmosphere, explore a neighborhood, '
            'or read a sample review. Try **Cinder & Coast** or **Find moody restaurants**.'
            + ('\n\nFor general questions, choose **General AI** below the chat.' if mode == 'watsonx'
               else '\n\nThis free demo uses MCP retrieval, not general-purpose model inference.')
        ), local_help=True)
    else:
        try:
            answer, trace = runner(question, history, route, mode)
            if not isinstance(answer, str) or not answer.strip():
                raise ValueError('Empty response')
            if mode == 'demo' and answer.startswith('No matching sample restaurant.'):
                answer += ('\n\n*This public demo is limited to the fictional dining catalog. '
                           'General knowledge, coding and writing questions require the optional Watsonx mode.*')
            reply.update(content=answer, trace=trace if isinstance(trace, list) else [])
        except Exception as exc:
            LOGGER.warning('Chat request failed: %s', type(exc).__name__)
            reply.update(content='I couldn’t complete this request. Please retry in a new message. '
                                 'If the issue continues, the app owner can check the server logs.', failed=True)
    chat['messages'] = (history + [user, reply])[-MAX_MESSAGES:]
    return state


async def general_reply(question, history):
    """Optional real general model call; only accessible in authorized Watsonx mode."""
    from agent import make_model
    from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
    messages = [SystemMessage(content=(
        'You are Connoisseur Companion in General AI mode, a helpful general-purpose assistant. '
        'Answer accurately and clearly; acknowledge uncertainty. You have no web browsing or MCP tools in this mode. '
        'The restaurant discovery catalog in the other mode is fictional; never present it as real. '
        'For questions about the sample catalog, suggest switching to Dining assistant. '
        'Keep ordinary answers concise; include code examples when useful.'
    ))]
    for message in history[-8:]:
        if message.get('route') != 'general' or message.get('failed'):
            continue
        content = message.get('content')
        if not isinstance(content, str):
            continue
        cls = HumanMessage if message.get('role') == 'user' else AIMessage
        messages.append(cls(content=content[:2000]))
    messages.append(HumanMessage(content=question))
    response = await make_model().ainvoke(messages)
    raw = response.content
    if isinstance(raw, list):
        raw = ' '.join(block.get('text', '') for block in raw
                       if isinstance(block, dict) and block.get('type') == 'text')
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("Empty model answer")
    return raw, []


async def backend_reply(question, history, route, mode):
    if route == 'general':
        if mode != 'watsonx':
            raise PermissionError('General AI is not enabled')
        return await asyncio.wait_for(general_reply(question, history), timeout=90)
    from agent import chat_with_trace
    return await asyncio.wait_for(chat_with_trace(question, history, mode), timeout=90)


def main():
    import streamlit as st
    from dotenv import load_dotenv

    st.set_page_config(page_title='Connoisseur Companion | Diamond', page_icon='💎',
                       layout='wide', initial_sidebar_state='collapsed')
    load_dotenv()
    # Streamlit makes top-level secrets available as environment variables. Read
    # only known settings explicitly, without ever sending them to the frontend.
    secret_names = ('APP_MODE', 'APP_PASSWORD', 'ALLOW_PUBLIC_LLM', 'WATSONX_APIKEY',
                    'WATSONX_PROJECT_ID', 'WATSONX_URL', 'WATSONX_MODEL_ID')
    try:
        for name in secret_names:
            if name in st.secrets:
                os.environ.setdefault(name, str(st.secrets[name]))
    except FileNotFoundError:
        pass
    mode = os.getenv('APP_MODE', 'demo').strip().lower()
    if mode not in ('demo', 'watsonx'):
        st.error('APP_MODE must be demo or watsonx.')
        st.stop()
    public_llm = os.getenv('ALLOW_PUBLIC_LLM') == '1'
    if mode == 'watsonx':
        if not all(os.getenv(key) for key in ('WATSONX_APIKEY', 'WATSONX_PROJECT_ID')):
            st.error('Watsonx mode requires personal API credentials and a project ID.')
            st.stop()
        if not public_llm and not st.session_state.get('premium_authorized'):
            password = os.getenv('APP_PASSWORD', '')
            st.title('Connoisseur Companion')
            st.caption('Private Watsonx workspace')
            if not password:
                st.error('Set APP_PASSWORD in Streamlit Secrets before enabling Watsonx.')
                st.stop()
            with st.form('owner_access'):
                attempt = st.text_input('Owner access password', type='password')
                submitted = st.form_submit_button('Unlock workspace', type='primary')
            if submitted:
                if hmac.compare_digest(attempt.encode(), password.encode()):
                    st.session_state.premium_authorized = True
                    st.rerun()
                st.error('Incorrect password.')
            st.stop()

    # The actual UI is isolated in its own shadow DOM. These few host rules only
    # size the surrounding Streamlit canvas and keep the native management bar.
    st.html('''<style>
        [data-testid="stMainBlockContainer"],.main .block-container {max-width:none!important;padding:3.5rem .7rem .55rem!important;}
        .stApp {background:#f2f0eb;}
        [data-testid="stHeader"] {background:#f2f0eb;color:#39463d;}
        [data-testid="stHeader"] button {color:#39463d;}
        @media(max-width:600px){[data-testid="stMainBlockContainer"],.main .block-container{padding:3.5rem .3rem .3rem!important;}}
    </style>''')
    if not hasattr(st.components, 'v2'):
        st.error('This edition requires the existing Streamlit 1.66.0 dependency. Check requirements.txt.')
        st.stop()

    @st.cache_resource(show_spinner=False)
    def gate():
        return threading.BoundedSemaphore(1)

    def run(question, history, route, runtime):
        semaphore = gate()
        if not semaphore.acquire(blocking=False):
            raise RuntimeError('Server busy')
        try:
            return asyncio.run(backend_reply(question, history, route, runtime))
        finally:
            semaphore.release()

    if st.session_state.get('premium_runtime') != mode or 'premium_state' not in st.session_state:
        st.session_state.premium_state = new_session()
        st.session_state.premium_runtime = mode
    state = st.session_state.premium_state
    component = st.components.v2.component('connoisseur_diamond_workspace', html=UI_HTML,
                                          css=UI_CSS, js=UI_JS, isolate_styles=True)
    result = component(key='diamond_workspace', data=public_state(state, mode, mode == 'watsonx' and not public_llm),
                       on_event_change=lambda: None)
    event = getattr(result, 'event', None)
    if isinstance(event, dict) and event.get('id') not in state['seen']:
        next_state = handle_event(state, event, run, mode)
        if next_state is not state:
            st.session_state.premium_state = next_state
            if event.get('type') == 'lock' and mode == 'watsonx' and not public_llm:
                st.session_state.premium_authorized = False
            st.rerun()


UI_HTML = r'''
<div class="cc-app" id="cc-app" data-theme="light">
  <div class="cc-backdrop" id="cc-backdrop" hidden></div>
  <aside class="cc-side" id="cc-side" aria-label="Conversation sidebar">
    <div class="cc-brand"><span class="cc-logo" data-icon="diamond"></span><div><strong>Connoisseur</strong><span>COMPANION</span></div><button class="cc-icon mobile-close" id="close-nav" aria-label="Close sidebar" data-icon="x"></button></div>
    <button class="cc-new" id="new-chat"><span data-icon="plus"></span> New chat</button>
    <div class="cc-side-heading">Conversations <span id="chat-count"></span></div>
    <nav class="cc-history" id="history" aria-label="Conversations"></nav>
    <div class="cc-sidebar-bottom">
      <div class="cc-mode-card"><span class="cc-status-dot"></span><div><strong id="side-mode">MCP discovery</strong><p id="side-mode-copy">Live tool calls · No LLM inference</p></div></div>
      <button class="cc-side-action" id="export-chat"><span data-icon="download"></span> Export conversation</button>
      <a class="cc-side-action" href="https://github.com/ahmedghaffar5/Connoisseur-Companion-AI" target="_blank" rel="noopener noreferrer"><span data-icon="github"></span> View source <span class="cc-end" data-icon="external"></span></a>
      <button class="cc-side-action" id="clear-chats"><span data-icon="trash"></span> Clear session chats</button>
      <button class="cc-side-action" id="lock-ai" hidden><span data-icon="lock"></span> Lock AI mode</button>
      <div class="cc-side-foot"><span class="cc-mini-mark" data-icon="diamond"></span><span>Portfolio edition<br><small>IBM capstone adaptation</small></span></div>
    </div>
  </aside>
  <main class="cc-main" aria-label="Connoisseur chat workspace">
    <header class="cc-topbar"><div class="cc-top-left"><button id="open-nav" class="cc-icon cc-mobile" aria-label="Open conversations" data-icon="menu"></button><div><div class="cc-top-title">Connoisseur Companion <span class="cc-version">DIAMOND</span></div><div class="cc-top-sub" id="top-sub">Restaurant discovery workspace</div></div></div><div class="cc-top-right"><span class="cc-mode-pill"><span class="cc-status-dot"></span><span id="top-mode">MCP demo</span></span><button class="cc-icon" id="theme-toggle" aria-label="Switch to dark theme" title="Switch theme" data-icon="moon"></button><button class="cc-icon" id="info-toggle" aria-label="About this assistant" title="About this assistant" data-icon="info"></button></div></header>
    <div class="cc-scroll" id="scroll-area" tabindex="0" aria-label="Chat content">
      <div class="cc-content" id="content">
        <section class="cc-welcome" id="welcome">
          <div class="cc-eyebrow"><span class="cc-eyebrow-mark" data-icon="sparkle"></span> YOUR DISCOVERY COMPANION</div>
          <h1 id="welcome-title">Find a place<br class="cc-desktop-break"> <em>worth discovering.</em></h1>
          <p id="welcome-copy">Explore restaurants by cuisine, neighborhood or atmosphere, with answers retrieved from a fictional dining catalog through MCP.</p>
          <div class="cc-suggestions" id="suggestions"></div>
          <p class="cc-welcome-note"><span data-icon="info"></span> Fictional restaurants and reviews, built for demonstration.</p>
        </section>
        <section class="cc-messages" id="messages" hidden aria-label="Conversation"></section>
      </div>
    </div>
    <div class="cc-composer-wrap"><div class="cc-composer-inner">
      <div id="mode-selector" class="cc-mode-selector" hidden><button class="cc-mode-choice" data-route="dining">Dining assistant</button><button class="cc-mode-choice" data-route="general">General AI</button></div>
      <form id="composer" class="cc-composer"><label class="cc-sr" for="question">Your message</label><textarea id="question" maxlength="1500" rows="1" placeholder="Ask about a restaurant…" aria-describedby="composer-hint"></textarea><div class="cc-compose-bottom"><div class="cc-compose-label"><span data-icon="layers"></span><span id="composer-mode">MCP discovery</span></div><button id="send" class="cc-send" type="submit" aria-label="Send message" title="Send message" disabled data-icon="arrow-up"></button></div></form>
      <div class="cc-hint" id="composer-hint"><span id="disclaimer">MCP demo · Fictional catalog · No general AI inference</span><span class="cc-desktop-hint">Enter to send · Shift+Enter for a new line</span></div>
      <div class="cc-sr" id="live-status" role="status" aria-live="polite"></div>
    </div></div>
  </main>
  <div class="cc-dialog-backdrop" id="dialog-wrap" hidden><section class="cc-dialog" role="dialog" aria-modal="true" aria-labelledby="dialog-title"><div class="cc-dialog-head"><span class="cc-logo" data-icon="diamond"></span><button class="cc-icon" id="dialog-close" aria-label="Close dialog" data-icon="x"></button></div><h2 id="dialog-title">About Connoisseur</h2><div id="dialog-content"></div><div class="cc-dialog-actions" id="dialog-actions"></div></section></div>
</div>
'''

UI_CSS = r'''
/* Self-contained theme. No dependence on Streamlit's generated class names. */
.cc-app, .cc-app * {box-sizing:border-box;}
.cc-app {
  --bg:#fbfaf7;--side:#f2f0eb;--paper:#fffefa;--ink:#232923;--muted:#626a62;--faint:#626e64;--line:#dedfd7;--soft:#eaece5;--accent:#315b4b;--accent-hover:#23483b;--accent-soft:#e2ebe4;--on-accent:#fff;--user:#e9eee7;--danger:#963c38;--shadow:0 10px 36px rgba(38,46,39,.075);--focus:#568674;
  position:relative;display:flex;width:100%;height:calc(100dvh - 4.35rem);min-height:480px;overflow:hidden;border:1px solid var(--line);border-radius:16px;background:var(--bg);color:var(--ink);font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",Arial,sans-serif;font-size:14px;line-height:1.5;letter-spacing:0;container-type:inline-size;
}
.cc-app[data-theme="dark"] {--bg:#181c1a;--side:#202622;--paper:#222a25;--ink:#eef0e9;--muted:#b2bcb4;--faint:#99a69e;--line:#39433c;--soft:#2a342e;--accent:#b3d9c1;--accent-hover:#d1e8d9;--accent-soft:#304238;--on-accent:#17251d;--user:#2c3b32;--danger:#f6aca5;--shadow:0 12px 36px #0003;--focus:#b3d9c1;color-scheme:dark;}
.cc-app [hidden]{display:none!important;}
.cc-app button,.cc-app textarea,.cc-app a{font:inherit;}
.cc-app button {cursor:pointer;}
.cc-app button:disabled{cursor:default;opacity:.45;}
.cc-app a{color:inherit;text-decoration:none;}
.cc-app button:focus-visible,.cc-app a:focus-visible,.cc-app textarea:focus-visible,.cc-app [tabindex]:focus-visible{outline:2px solid var(--focus);outline-offset:3px;}
.cc-app svg {width:19px;height:19px;display:block;flex:none;stroke:currentColor;stroke-width:1.65;fill:none;stroke-linejoin:round;stroke-linecap:round;}
.cc-app [data-icon]{display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;}
.cc-app .cc-icon {display:inline-flex;align-items:center;justify-content:center;width:38px;height:38px;border:1px solid transparent;border-radius:10px;padding:0;background:transparent;color:var(--muted);}
.cc-app .cc-icon:hover:not(:disabled){background:var(--soft);color:var(--ink);}
.cc-side {display:flex;flex-direction:column;flex:0 0 256px;width:256px;min-width:0;background:var(--side);border-right:1px solid var(--line);padding:23px 15px 16px;overflow:hidden;}
.cc-brand{display:flex;gap:11px;align-items:center;padding:1px 5px 23px;min-width:0;}
.cc-logo{display:grid!important;place-items:center;width:39px;height:39px;background:var(--accent);color:var(--on-accent);border-radius:12px;}
.cc-logo svg{width:23px;height:23px;}
.cc-brand strong{display:block;font-size:18px;font-weight:650;letter-spacing:-.65px;line-height:1.1;}
.cc-brand div>span{display:block;margin-top:4px;font-size:9px;letter-spacing:2.3px;font-weight:650;color:var(--muted);}
.cc-new{width:100%;display:flex;align-items:center;gap:9px;padding:12px 13px;border-radius:9px;background:var(--accent);color:var(--on-accent);border:1px solid transparent;text-align:left;font-weight:600!important;min-height:45px;}
.cc-new:hover:not(:disabled){background:var(--accent-hover);}
.cc-key{margin-left:auto;opacity:.8;font-size:15px;}
.cc-side-heading{display:flex;align-items:center;justify-content:space-between;padding:24px 9px 8px;color:var(--muted);font-size:11px;letter-spacing:1px;text-transform:uppercase;font-weight:650;}
.cc-side-heading span{font-size:11px;letter-spacing:0;}
.cc-history{display:flex;flex-direction:column;gap:3px;flex:1;overflow:auto;min-height:60px;scrollbar-width:thin;}
.cc-history-row{display:flex;align-items:center;border:1px solid transparent;border-radius:8px;gap:2px;min-width:0;}
.cc-history-row.active{background:var(--accent-soft);border-color:var(--line);}
.cc-history-row:hover{background:var(--soft);}
.cc-history-row.active:hover{background:var(--accent-soft);}
.cc-history-select{display:flex;gap:9px;align-items:center;min-width:0;width:100%;border:0;background:transparent;color:var(--ink);padding:10px 8px;text-align:left;}
.cc-history-select svg{width:16px;height:16px;color:var(--muted);}
.cc-history-title{font-size:13px;white-space:nowrap;text-overflow:ellipsis;overflow:hidden;}
.cc-history-row .cc-icon{width:28px;height:28px;margin-right:4px;opacity:.75;}
.cc-history-row .cc-icon svg{width:15px;height:15px;}
.cc-history-row.active .cc-history-title{font-weight:600;}
.cc-sidebar-bottom{margin-top:auto;padding-top:12px;display:flex;flex-direction:column;gap:4px;}
.cc-mode-card{display:flex;gap:9px;align-items:flex-start;padding:12px 10px;margin:0 0 7px;border:1px solid var(--line);background:var(--paper);border-radius:10px;}
.cc-status-dot{display:block;width:7px;height:7px;background:#648b73;border-radius:50%;flex:none;}
.cc-mode-card .cc-status-dot{margin-top:7px;}
.cc-mode-card strong{font-size:12px;font-weight:650;display:block;}
.cc-mode-card p{font-size:11px;color:var(--muted);margin:3px 0 0;line-height:1.45;}
.cc-side-action{display:flex;align-items:center;gap:9px;background:transparent;border:0;padding:9px 8px;min-height:35px;border-radius:8px;color:var(--muted)!important;text-align:left;font-size:12.5px!important;width:100%;}
.cc-side-action:hover:not(:disabled){background:var(--soft);color:var(--ink)!important;}
.cc-side-action svg{width:16px;height:16px;}
.cc-end{margin-left:auto;}
.cc-side-foot{display:flex;gap:9px;align-items:center;margin-top:9px;padding:13px 5px 1px;border-top:1px solid var(--line);font-size:11px;font-weight:600;color:var(--muted);line-height:1.5;}
.cc-side-foot small{font-size:10px;font-weight:400;}
.cc-mini-mark{width:30px;height:30px;background:var(--soft);border:1px solid var(--line);border-radius:9px;color:var(--accent);}
.cc-mini-mark svg{width:17px;height:17px;}
.cc-main{display:flex;flex-direction:column;min-width:0;flex:1;overflow:hidden;background:var(--bg);}
.cc-topbar{display:flex;justify-content:space-between;gap:12px;align-items:center;padding:17px 26px;min-height:72px;border-bottom:1px solid var(--line);flex:none;}
.cc-top-left,.cc-top-right{display:flex;align-items:center;gap:10px;min-width:0;}
.cc-top-title{font-size:16px;font-weight:650;letter-spacing:-.4px;line-height:1.4;display:flex;gap:9px;align-items:center;flex-wrap:wrap;}
.cc-version{font-size:9px;letter-spacing:1.05px;font-weight:700;border:1px solid var(--line);background:var(--paper);border-radius:5px;padding:2px 5px;color:var(--muted);white-space:nowrap;}
.cc-top-sub{font-size:11.5px;color:var(--muted);margin-top:2px;}
.cc-mode-pill{display:flex;align-items:center;gap:6px;padding:5px 9px;border:1px solid var(--line);border-radius:999px;color:var(--muted);font-size:11px;font-weight:550;white-space:nowrap;}
.cc-mode-pill .cc-status-dot{width:6px;height:6px;}
.cc-scroll{flex:1;min-height:0;overflow-y:auto;overflow-x:hidden;scrollbar-width:thin;scrollbar-color:var(--line) transparent;}
.cc-content{width:min(100%,850px);margin:0 auto;padding:32px 28px 25px;min-height:100%;display:flex;flex-direction:column;}
.cc-welcome{width:100%;max-width:794px;margin:auto;display:flex;flex-direction:column;align-items:flex-start;padding:19px 0 12px;}
.cc-eyebrow{display:flex;align-items:center;gap:8px;color:var(--accent);font-weight:650;letter-spacing:1.7px;font-size:10px;margin-bottom:18px;}
.cc-eyebrow-mark{width:30px;height:30px;background:var(--accent-soft);border:1px solid var(--line);border-radius:9px;}
.cc-eyebrow-mark svg{width:17px;height:17px;}
.cc-welcome h1{margin:0;color:var(--ink);font-family:Georgia,"Times New Roman",serif;font-weight:400;font-size:clamp(37px,4.1cqi,56px);line-height:1.09;letter-spacing:-1.8px;}
.cc-welcome h1 em{font-weight:400;font-style:italic;color:var(--accent);}
.cc-welcome>p:not(.cc-welcome-note){color:var(--muted);font-size:15px;line-height:1.75;max-width:580px;margin:17px 0 25px;}
.cc-suggestions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;width:100%;}
.cc-suggestion{min-height:86px;display:flex;align-items:center;text-align:left;gap:12px;padding:15px 14px;border:1px solid var(--line);background:var(--paper);border-radius:12px;color:var(--ink);box-shadow:0 2px 6px #00000003;transition:border-color .16s,background .16s;}
.cc-suggestion:hover:not(:disabled){background:var(--accent-soft);border-color:var(--focus);}
.cc-suggest-icon{width:36px;height:36px;border-radius:10px;color:var(--accent);background:var(--accent-soft);}
.cc-suggest-icon svg{width:19px;height:19px;}
.cc-suggest-copy{display:flex;flex-direction:column;min-width:0;flex:1;}
.cc-suggest-copy strong{font-size:13px;font-weight:650;line-height:1.4;}
.cc-suggest-copy small{margin-top:4px;color:var(--muted);font-size:12px;line-height:1.45;}
.cc-suggest-arrow{color:var(--faint);margin-left:auto;}
.cc-suggest-arrow svg{width:15px;height:15px;}
.cc-welcome-note{font-size:11.5px;color:var(--muted);display:flex;align-items:center;gap:6px;margin:16px 0 0;line-height:1.5;}
.cc-welcome-note svg{width:14px;height:14px;}
.cc-messages{display:flex;flex-direction:column;gap:29px;min-width:0;width:100%;padding-top:4px;}
.cc-message{display:flex;gap:13px;min-width:0;}
.cc-msg-avatar{width:34px;height:34px;flex:none;background:var(--accent);color:var(--on-accent);border-radius:10px;}
.cc-msg-avatar svg{width:19px;height:19px;}
.cc-msg-body{flex:1;min-width:0;max-width:100%;}
.cc-message.user{justify-content:flex-end;}
.cc-message.user .cc-msg-body{flex:0 1 auto;max-width:min(86%,620px);background:var(--user);padding:12px 16px;border-radius:16px 16px 4px 16px;border:1px solid var(--line);}
.cc-msg-label{font-size:12px;line-height:1.4;font-weight:650;color:var(--ink);margin:2px 0 8px;display:flex;align-items:center;gap:8px;}
.cc-msg-label small{font-weight:400;color:var(--muted);font-size:11px;}
.cc-message.user .cc-msg-label{justify-content:flex-end;margin:0 0 4px;font-size:11px;color:var(--muted);}
.cc-markdown{font-size:15px;line-height:1.75;color:var(--ink);overflow-wrap:anywhere;}
.cc-markdown p{margin:0 0 10px;white-space:pre-wrap;}
.cc-markdown p:last-child{margin-bottom:0;}
.cc-markdown strong{font-weight:650;}
.cc-markdown h2,.cc-markdown h3,.cc-markdown h4{font:650 17px/1.4 Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",Arial,sans-serif;letter-spacing:-.25px;margin:14px 0 8px;}
.cc-markdown ul,.cc-markdown ol{margin:8px 0 12px;padding-left:22px;}
.cc-markdown li{margin:3px 0;}
.cc-markdown hr{border:0;border-top:1px solid var(--line);margin:18px 0;}
.cc-markdown code{background:var(--soft);padding:2px 5px;border-radius:4px;color:var(--ink);font:12.5px/1.6 ui-monospace,SFMono-Regular,Consolas,monospace;}
.cc-markdown pre{background:var(--paper);border:1px solid var(--line);padding:14px;border-radius:10px;overflow:auto;white-space:pre;max-width:100%;}
.cc-markdown pre code{padding:0;background:none;}
.cc-message.user .cc-markdown{font-size:14px;line-height:1.6;white-space:pre-wrap;}
.cc-response-footer{display:flex;align-items:center;gap:8px;margin-top:10px;color:var(--muted);font-size:11px;flex-wrap:wrap;}
.cc-response-footer .cc-icon{width:28px;height:28px;border-radius:7px;}
.cc-response-footer svg{width:15px;height:15px;}
.cc-trace{border:1px solid var(--line);border-radius:9px;background:var(--paper);margin-top:13px;overflow:hidden;}
.cc-trace summary{cursor:pointer;padding:11px 12px;font-size:12px;font-weight:600;display:flex;align-items:center;gap:7px;list-style:none;}
.cc-trace summary::-webkit-details-marker{display:none;}
.cc-trace summary>span:nth-child(2){flex:1;}
.cc-trace summary .cc-trace-arrow{transition:transform .15s;}
.cc-trace[open] .cc-trace-arrow{transform:rotate(180deg);}
.cc-trace summary svg{width:15px;height:15px;color:var(--accent);}
.cc-trace-body{border-top:1px solid var(--line);padding:8px 12px;}
.cc-trace-row{display:flex;gap:9px;align-items:center;padding:7px 0;font-size:11px;min-width:0;}
.cc-trace-row code{font:11px/1.4 ui-monospace,Consolas,monospace;overflow-wrap:anywhere;min-width:0;flex:1;}
.cc-trace-row .cc-ok{color:var(--accent);font-weight:650;}
.cc-trace-row .cc-error{color:var(--danger);font-weight:650;}
.cc-trace-row .cc-time{font-variant-numeric:tabular-nums;white-space:nowrap;color:var(--muted);}
.cc-trace-body p{font-size:10.5px;color:var(--muted);margin:6px 0;}
.cc-loading{display:flex;gap:7px;align-items:center;color:var(--muted);font-size:13px;}
.cc-loading span{width:7px;height:7px;border-radius:50%;background:var(--accent);animation:ccPulse 1.2s infinite;}
.cc-loading span:nth-child(2){animation-delay:.16s}.cc-loading span:nth-child(3){animation-delay:.32s}
@keyframes ccPulse{0%,80%,100%{opacity:.3;transform:scale(.85)}40%{opacity:1;transform:scale(1)}}
.cc-composer-wrap{flex:none;padding:8px 28px 13px;background:var(--bg);border-top:1px solid transparent;}
.cc-composer-inner{width:min(100%,794px);margin:auto;}
.cc-mode-selector{display:flex;gap:5px;margin-bottom:8px;}
.cc-mode-choice{padding:5px 9px;border:1px solid var(--line);color:var(--muted);background:var(--paper);border-radius:7px;font-size:11px!important;}
.cc-mode-choice.active{color:var(--accent);background:var(--accent-soft);font-weight:650;}
.cc-composer{display:flex;flex-direction:column;gap:8px;background:var(--paper);border:1px solid var(--line);border-radius:17px;padding:13px 13px 10px;box-shadow:var(--shadow);}
.cc-composer:focus-within{border-color:var(--focus);}
.cc-composer textarea{border:0;background:transparent;outline:none!important;box-shadow:none;color:var(--ink);font-size:15px;line-height:1.5;width:100%;min-height:28px;max-height:130px;resize:none;padding:2px 3px;overflow-y:auto;}
.cc-composer textarea::placeholder{color:var(--faint);opacity:1;}
.cc-compose-bottom{display:flex;align-items:center;justify-content:space-between;gap:10px;}
.cc-compose-label{display:flex;align-items:center;gap:6px;color:var(--muted);font-size:11.5px;padding-left:3px;}
.cc-compose-label svg{width:15px;height:15px;}
.cc-send{width:36px;height:36px;border-radius:11px;color:var(--on-accent);background:var(--accent);border:0;padding:0;}
.cc-send:hover:not(:disabled){background:var(--accent-hover);}
.cc-send svg{width:20px;height:20px;stroke-width:2;}
.cc-hint{display:flex;justify-content:space-between;gap:12px;font-size:10px;color:var(--muted);margin-top:9px;padding:0 3px;line-height:1.45;}
.cc-dialog-backdrop,.cc-backdrop{position:absolute;inset:0;background:#0006;z-index:20;}
.cc-dialog-backdrop{display:flex;justify-content:center;align-items:center;padding:20px;z-index:30;}
.cc-dialog{width:min(100%,440px);max-height:90%;overflow:auto;background:var(--paper);border:1px solid var(--line);border-radius:16px;padding:23px;box-shadow:0 16px 60px #0003;}
.cc-dialog-head{display:flex;justify-content:space-between;align-items:center;}
.cc-dialog h2{font-size:20px;letter-spacing:-.4px;margin:17px 0 9px;line-height:1.3;}
.cc-dialog p{font-size:13.5px;line-height:1.7;color:var(--muted);margin:0 0 11px;}
.cc-dialog-actions{display:flex;justify-content:flex-end;gap:9px;margin-top:18px;}
.cc-dialog-actions button{padding:9px 13px;border:1px solid var(--line);border-radius:8px;color:var(--ink);background:var(--soft);font-weight:600;}
.cc-dialog-actions .primary{background:var(--accent);color:var(--on-accent);border-color:transparent;}
.cc-sr{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0;}
.cc-mobile,.mobile-close{display:none!important;}
@media(prefers-reduced-motion:reduce){.cc-app *{animation:none!important;transition:none!important;}}
@container (max-width:1020px){.cc-side{flex-basis:226px;width:226px;padding-left:12px;padding-right:12px;}.cc-topbar{padding-left:20px;padding-right:20px;}.cc-content{padding-left:24px;padding-right:24px;}.cc-composer-wrap{padding-left:24px;padding-right:24px;}.cc-suggestion{padding:12px 10px;gap:9px;}.cc-suggest-arrow{display:none;}}
@container (max-width:760px){.cc-side{position:absolute;left:0;top:0;bottom:0;z-index:25;width:min(295px,88%);transform:translateX(-103%);visibility:hidden;transition:transform .18s ease;box-shadow:none;}.cc-app.nav-open .cc-side{transform:none;visibility:visible;box-shadow:0 0 30px #0003;}.cc-mobile,.mobile-close{display:inline-flex!important;}.mobile-close{margin-left:auto;}.cc-topbar{padding:12px 14px;min-height:62px;gap:6px;}.cc-top-left,.cc-top-right{gap:5px;}.cc-top-title{font-size:14px;gap:5px;}.cc-top-sub{font-size:10px;}.cc-mode-pill{display:none;}.cc-top-right .cc-icon,.cc-top-left .cc-icon{width:34px;height:34px;}.cc-content{padding:24px 16px 20px;}.cc-welcome{padding:0;}.cc-welcome h1{font-size:38px;letter-spacing:-1px;}.cc-welcome>p:not(.cc-welcome-note){font-size:14px;margin:13px 0 20px;}.cc-eyebrow{font-size:9px;margin-bottom:14px;}.cc-suggestions{gap:8px;}.cc-suggestion{min-height:76px;}.cc-suggest-icon{width:31px;height:31px;}.cc-suggest-icon svg{width:17px;height:17px;}.cc-suggest-copy strong{font-size:12px;}.cc-suggest-copy small{font-size:11px;}.cc-composer-wrap{padding:7px 16px 10px;}.cc-hint{font-size:10px;justify-content:center;text-align:center;}.cc-desktop-hint{display:none;}.cc-message{gap:9px;}.cc-markdown{font-size:14px;}.cc-msg-avatar{width:31px;height:31px;}.cc-message.user .cc-msg-body{max-width:90%;}.cc-messages{gap:23px;}}
@container (max-width:420px){.cc-version{display:none;}.cc-top-sub{display:none;}.cc-top-title{font-size:14px;}.cc-suggestions{grid-template-columns:1fr;}.cc-suggestion{min-height:60px;}.cc-welcome h1{font-size:35px;}.cc-welcome-note{font-size:10px;}.cc-content{padding-top:20px;}.cc-composer textarea{font-size:16px;}.cc-suggest-copy small{font-size:11.5px;}}
'''

UI_JS = r'''
// Streamlit v2 frontend. The same renderer is used by the offline browser test.
// Only static icons use innerHTML. All user/model/catalog strings are text nodes.
const icons = {
 diamond:'<path d="M6 4h12l4 6-10 10L2 10l4-6Z"/><path d="M2 10h20M6 4l3 6 3 10 3-10 3-6M9 10l3-6 3 6"/>',
 plus:'<path d="M12 5v14M5 12h14"/>', x:'<path d="m6 6 12 12M18 6 6 18"/>',
 menu:'<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 4v16"/>',
 moon:'<path d="M20.5 15A9 9 0 0 1 9 3.5 9.2 9.2 0 1 0 20.5 15Z"/>',
 sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2"/>',
 info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8h.01"/>',
 sparkle:'<path d="M12 2 14.4 9.6 22 12l-7.6 2.4L12 22l-2.4-7.6L2 12l7.6-2.4L12 2Z"/>',
 restaurant:'<path d="M4 3v6a3 3 0 0 0 6 0V3M7 3v18M18 3c-3 0-4 4-4 7v3h4m0-10v18"/>',
 atmosphere:'<path d="M20 15a8.5 8.5 0 0 1-11-11 8.5 8.5 0 1 0 11 11Z"/><path d="M17 3v6m-3-3h6"/>',
 compass:'<circle cx="12" cy="12" r="9"/><path d="m15.8 8.2-2.1 5.5-5.5 2.1 2.1-5.5 5.5-2.1Z"/>',
 review:'<path d="M4 4h16v13H9l-5 4V4Z"/><path d="M8 8h8m-8 4h6"/>',
 arrow:'<path d="M5 12h14m-6-6 6 6-6 6"/>',
 'arrow-up':'<path d="M12 20V4M6 10l6-6 6 6"/>',
 chat:'<path d="M20 11.5a8 8 0 0 1-8.5 8H4l2-5A8 8 0 1 1 20 11.5Z"/>',
 download:'<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',
 github:'<path d="M8 20v-3c-3 1-4-2-5-2m13 5v-4c0-1-.4-2-1-2.5 3-.4 5-1.5 5-5 0-1.3-.5-2.5-1.3-3.3.1-1-.1-2.2-.6-3.2-1.6 0-2.8.9-3.7 1.6a13 13 0 0 0-4.8 0C8.7 2.9 7.5 2 5.9 2c-.5 1-.7 2.2-.6 3.2C4.5 6 4 7.2 4 8.5c0 3.5 2 4.6 5 5-.6.5-1 1.5-1 2.5"/>',
 external:'<path d="M13 5h6v6M19 5l-9 9M11 5H5v14h14v-6"/>',
 trash:'<path d="M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7"/>',
 lock:'<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 1 1 8 0v3m-4 4v3"/>',
 layers:'<path d="m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5M3 16l9 5 9-5"/>',
 activity:'<path d="M3 12h4l3-7 4 14 3-7h4"/>',
 chevron:'<path d="m6 9 6 6 6-6"/>',
 copy:'<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V4H4v12h4"/>',
 check:'<path d="m5 12 4 4L19 6"/>',
 globe:'<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18 14 14 0 0 1 0-18Z"/>'
};
const diningSuggestions = [
 ['restaurant','Explore a restaurant','Tell me about Cinder & Coast'],
 ['atmosphere','Find an atmosphere','Find moody restaurants'],
 ['compass','Discover a neighborhood','Zen dining in Little Tokyo?'],
 ['review','Read a sample review','Review Cinder & Coast']
];
const generalSuggestions = [
 ['sparkle','Learn something new','Explain how AI agents use tools.'],
 ['review','Get writing help','Write a concise professional project introduction.'],
 ['layers','Explore a concept','What is the difference between RAG and MCP?'],
 ['globe','Ask a general question','Explain the phases of the Moon in simple terms.']
];
function element(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=String(text);return e;}
function icon(e,name){e.dataset.icon=name;e.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">'+(icons[name]||icons.sparkle)+'</svg>';return e;}
function iconSpan(name,cls=''){return icon(element('span',cls),name);}
function inlineMarkdown(target,text){
 const source=String(text), rx=/(`[^`\n]+`|\*\*[^*\n]+\*\*|__[^_\n]+__|\*[^*\n]+\*)/g; let pos=0;
 for(const match of source.matchAll(rx)){target.append(document.createTextNode(source.slice(pos,match.index)));const s=match[0];let tag='em',body=s.slice(1,-1);if(s.startsWith('`'))tag='code';else if(s.startsWith('**')||s.startsWith('__')){tag='strong';body=s.slice(2,-2);}target.append(element(tag,'',body));pos=match.index+s.length;}
 target.append(document.createTextNode(source.slice(pos)));
}
function renderMarkdown(target,text){
 const lines=String(text).replace(/\r\n/g,'\n').split('\n');let list=null,para=[],code=null;
 const flush=()=>{if(para.length){let p=element('p');inlineMarkdown(p,para.join('\n'));target.append(p);para=[];}};
 for(const line of lines){
  if(code!==null){if(/^\s*```/.test(line)){let pre=element('pre');pre.append(element('code','',code.join('\n')));target.append(pre);code=null;}else code.push(line);continue;}
  if(/^\s*```/.test(line)){flush();list=null;code=[];continue;}
  if(!line.trim()){flush();list=null;continue;}
  if(/^\s*(?:---+|\*\*\*+)\s*$/.test(line)){flush();list=null;target.append(element('hr'));continue;}
  let h=line.match(/^\s*(#{1,6})\s+(.+)$/);if(h){flush();list=null;let e=element(h[1].length<=2?'h2':'h3');inlineMarkdown(e,h[2]);target.append(e);continue;}
  let m=line.match(/^\s*(?:[-*+]\s+|(\d+)\.\s+)(.*)$/);if(m){flush();let type=m[1]?'ol':'ul';if(!list||list.tagName.toLowerCase()!==type){list=element(type);target.append(list);}let li=element('li');inlineMarkdown(li,m[2]);list.append(li);continue;}
  list=null;para.push(line);
 }
 flush();if(code!==null){let pre=element('pre');pre.append(element('code','',code.join('\n')));target.append(pre);}
}
function shortTitle(chat){return String(chat.title||'New conversation');}
function safeTrace(trace){return Array.isArray(trace)?trace:[];}
function getActive(data){return (data.chats||[]).find(c=>c.id===data.active)||{id:'',title:'New conversation',messages:[]};}
function makeButton(label,cls,fn){const b=element('button',cls,label);b.type='button';b.onclick=fn;return b;}
function messageNode(msg,notify){
 const user=msg.role==='user';const row=element('article','cc-message '+(user?'user':'assistant'));
 if(!user)row.append(iconSpan('diamond','cc-msg-avatar'));
 const body=element('div','cc-msg-body');const label=element('div','cc-msg-label',user?'You':'Connoisseur');
 if(!user){const sub=msg.failed?'Request issue':msg.route==='general'?'General AI':msg.local_help?'Assistant help':'Dining assistant';label.append(element('small','',sub));}
 body.append(label);const text=element('div','cc-markdown');if(user)text.textContent=msg.content;else renderMarkdown(text,msg.content);body.append(text);
 if(!user){const trace=safeTrace(msg.trace);if(trace.length){const details=element('details','cc-trace');const sum=element('summary');sum.append(iconSpan('activity'),element('span','',`MCP activity · ${trace.length} tool call${trace.length===1?'':'s'}`),iconSpan('chevron','cc-trace-arrow'));details.append(sum);const inner=element('div','cc-trace-body');for(const t of trace){const item=element('div','cc-trace-row');item.append(element('code','',t.tool),element('span',t.status==='ok'?'cc-ok':'cc-error',t.status==='ok'?'OK':'Error'),element('span','cc-time',`${t.elapsed_ms} ms`));inner.append(item);}inner.append(element('p','','Recorded tool durations, not total answer latency. OK means protocol success, not necessarily a matching record.'));details.append(inner);body.append(details);}
  const footer=element('div','cc-response-footer');const b=icon(makeButton('','cc-icon',async()=>{try{await navigator.clipboard.writeText(String(msg.content));icon(b,'check');b.setAttribute('aria-label','Copied response');notify('Response copied');}catch(_){const ta=document.createElement('textarea');ta.value=String(msg.content);ta.style.position='fixed';ta.style.left='-9999px';document.body.append(ta);ta.select();let ok=false;try{ok=document.execCommand('copy');}catch(_){}ta.remove();notify(ok?'Response copied':'Copy unavailable; select the response text.');}}),'copy');b.setAttribute('aria-label','Copy response');b.title='Copy response';footer.append(b);
  const status=msg.failed?'Request failed':msg.route==='general'?'Model response · No MCP tools':msg.local_help?'Local help · No tool call':trace.length?'Retrieved using MCP':'No recorded tool activity';footer.append(element('span','',status));body.append(footer);
 }
 row.append(body);return row;
}
export default function(component){
 const {parentElement,data,setTriggerValue}=component;
 const app=parentElement.querySelector('#cc-app');if(!app||!data)return;
 const $=id=>app.querySelector('#'+id);const active=getActive(data);
 const s=app.__ccState||(app.__ccState={theme:'light',route:'dining',pending:null,nav:false,lastChat:null,lastCount:-1,dialog:null});
 const notify=text=>{$('live-status').textContent=text;};
 const acknowledged=s.pending&&data.ack===s.pending.id;const completedSend=acknowledged&&s.pending.type==='send';if(acknowledged){s.pending=null;notify('Ready');}
 if(data.mode!=='watsonx')s.route='dining';
 if(s.lastChat!==active.id){s.route=(data.mode==='watsonx'&&active.route==='general')?'general':'dining';$('question').value='';}
 const busy=!!s.pending;
 const messages=Array.isArray(active.messages)?active.messages:[];
 const refreshIcons=()=>{app.querySelectorAll('[data-icon]').forEach(e=>icon(e,e.dataset.icon));};
 refreshIcons();
 const syncTheme=()=>{app.dataset.theme=s.theme;icon($('theme-toggle'),s.theme==='dark'?'sun':'moon');$('theme-toggle').setAttribute('aria-label',s.theme==='dark'?'Switch to light theme':'Switch to dark theme');};syncTheme();
 const syncInput=()=>{const input=$('question');input.style.height='auto';input.style.height=Math.min(130,Math.max(28,input.scrollHeight))+'px';$('send').disabled=!!s.pending||!input.value.trim();input.disabled=!!s.pending;};
 const closeNav=()=>{s.nav=false;app.classList.remove('nav-open');$('cc-backdrop').hidden=true;$('open-nav').setAttribute('aria-expanded','false');};
 const openNav=()=>{s.nav=true;app.classList.add('nav-open');$('cc-backdrop').hidden=false;$('open-nav').setAttribute('aria-expanded','true');$('close-nav').focus();};
 if(s.nav)openNav();else closeNav();
 $('open-nav').onclick=openNav;$('close-nav').onclick=closeNav;$('cc-backdrop').onclick=closeNav;
 $('theme-toggle').onclick=()=>{s.theme=s.theme==='dark'?'light':'dark';syncTheme();};
 function hideDialog(){s.dialog=null;$('dialog-wrap').hidden=true;if(s.dialogFocus&&s.dialogFocus.isConnected)s.dialogFocus.focus();}
 function dialog(title,paragraphs,confirm){s.dialogFocus=parentElement.activeElement||document.activeElement;$('dialog-title').textContent=title;$('dialog-content').replaceChildren(...paragraphs.map(x=>element('p','',x)));$('dialog-actions').replaceChildren(makeButton(confirm?'Cancel':'Close','',hideDialog));if(confirm)$('dialog-actions').append(makeButton('Clear','primary',()=>{hideDialog();confirm();}));$('dialog-wrap').hidden=false;s.dialog=true;$('dialog-close').focus();}
 $('dialog-close').onclick=hideDialog;$('dialog-wrap').onclick=e=>{if(e.target===$('dialog-wrap'))hideDialog();};
 app.onkeydown=e=>{if(e.key==='Escape'){if(s.dialog)hideDialog();else if(s.nav)closeNav();}if(s.dialog&&e.key==='Tab'){const controls=[...$('dialog-wrap').querySelectorAll('button:not([disabled])')];const focus=parentElement.activeElement||document.activeElement;if(e.shiftKey&&focus===controls[0]){e.preventDefault();controls.at(-1).focus();}else if(!e.shiftKey&&focus===controls.at(-1)){e.preventDefault();controls[0].focus();}}};
 $('info-toggle').onclick=()=>dialog('About Connoisseur Companion',[data.mode==='watsonx'?'Watsonx mode uses an independently configured language model. Dining questions use MCP; General AI questions use the model directly, without MCP.':'The public demo retrieves fictional restaurant data with genuine Model Context Protocol tool calls. It uses rule-based routing and does not perform general-purpose AI inference.','The three tools are restaurant lookup, vibe search and sample reviews. Tool activity is visible under answers.','All restaurant information is fictional. Conversation history is limited to the current browser session. This is an AI-assisted portfolio adaptation of the IBM capstone, not an official IBM product.']);
 const renderSuggestions=()=>{const items=s.route==='general'?generalSuggestions:diningSuggestions;const target=$('suggestions');target.replaceChildren();for(const [ic,title,question] of items){const b=makeButton('','cc-suggestion',()=>send(question));b.disabled=!!s.pending;b.setAttribute('aria-label',question);const copy=element('span','cc-suggest-copy');copy.append(element('strong','',title),element('small','',question));b.append(iconSpan(ic,'cc-suggest-icon'),copy,iconSpan('arrow','cc-suggest-arrow'));target.append(b);}};
 function updateRoute(){const isGeneral=s.route==='general';$('mode-selector').hidden=data.mode!=='watsonx';app.querySelectorAll('[data-route]').forEach(b=>{b.classList.toggle('active',b.dataset.route===s.route);b.setAttribute('aria-pressed',String(b.dataset.route===s.route));b.disabled=!!s.pending;b.onclick=()=>{if(!s.pending){s.route=b.dataset.route;updateRoute();}};});$('top-sub').textContent=isGeneral?'General-purpose conversation':'Restaurant discovery workspace';$('composer-mode').textContent=isGeneral?'General AI · Watsonx':data.mode==='watsonx'?'Dining assistant · Watsonx + MCP':'MCP discovery';$('question').placeholder=isGeneral?'Ask a general question…':'Ask about a restaurant…';$('disclaimer').textContent=isGeneral?'General AI · Answers may contain errors':data.mode==='watsonx'?'Watsonx + MCP · Fictional catalog':'MCP demo · Fictional catalog · No general AI inference';const title=$('welcome-title');title.replaceChildren(document.createTextNode(isGeneral?'Explore your next':'Find a place'),element('br','cc-desktop-break'),document.createTextNode(' '),element('em','',isGeneral?'great question.':'worth discovering.'));$('welcome-copy').textContent=isGeneral?'Ask the configured IBM language model to explain a concept, help with writing or answer a general question.':'Explore restaurants by cuisine, neighborhood or atmosphere, with answers retrieved from a fictional dining catalog through MCP.';$('welcome-note')?.setAttribute('aria-hidden','false');const note=app.querySelector('.cc-welcome-note');if(note)note.hidden=isGeneral;renderSuggestions();syncInput();}
 function renderHistory(){const target=$('history');target.replaceChildren();const chats=data.chats||[];$('chat-count').textContent=chats.length+' / 8';for(const chat of [...chats].reverse()){const row=element('div','cc-history-row'+(chat.id===data.active?' active':''));const b=makeButton('','cc-history-select',()=>{if(chat.id!==data.active)dispatch('select',{chat:chat.id});else closeNav();});b.append(iconSpan('chat'),element('span','cc-history-title',shortTitle(chat)));b.title=shortTitle(chat);b.disabled=!!s.pending;b.setAttribute('aria-current',chat.id===data.active?'page':'false');const del=icon(makeButton('','cc-icon',()=>dispatch('delete',{chat:chat.id})),'x');del.disabled=!!s.pending;del.setAttribute('aria-label','Delete '+shortTitle(chat));del.title='Delete conversation';row.append(b,del);target.append(row);}}
 function renderMessages(forceScroll=false){const target=$('messages');const pending=s.pending&&s.pending.type==='send'&&s.pending.chat===active.id?s.pending:null;const scroll=$('scroll-area');const nearBottom=scroll.scrollHeight-scroll.scrollTop-scroll.clientHeight<100;target.replaceChildren();const showWelcome=messages.length===0&&!pending;$('welcome').hidden=!showWelcome;target.hidden=showWelcome;for(const msg of messages)target.append(messageNode(msg,notify));if(pending){target.append(messageNode({role:'user',content:pending.question},notify));const row=element('article','cc-message assistant');row.append(iconSpan('diamond','cc-msg-avatar'));const body=element('div','cc-msg-body');body.append(element('div','cc-msg-label','Connoisseur'));const loader=element('div','cc-loading');loader.append(element('span'),element('span'),element('span'),element('div','',pending.route==='general'?'Preparing an answer…':'Retrieving catalog information…'));body.append(loader);row.append(body);target.append(row);}if(forceScroll||nearBottom)requestAnimationFrame(()=>{scroll.scrollTop=scroll.scrollHeight;});}
 function updateControls(){const pending=!!s.pending;for(const id of ['new-chat','clear-chats','lock-ai'])$(id).disabled=pending;$('export-chat').disabled=pending||messages.length===0;renderHistory();updateRoute();}
 function dispatch(type,extra={}){if(s.pending)return;const id=Date.now().toString(36)+'-'+Math.random().toString(36).slice(2);const event={id,type,...extra};s.pending={...event,chat:extra.chat||active.id};if(type==='send'){$('question').value='';notify('Preparing a response');}closeNav();updateControls();if(type==='send')renderMessages(true);try{setTriggerValue('event',event);}catch(_){s.pending=null;notify('Could not send request. Please retry.');updateControls();renderMessages();}}
 function send(value){const q=String(value||'').trim().slice(0,1500);if(q&&!s.pending)dispatch('send',{question:q,route:s.route,chat:active.id});}
 $('new-chat').onclick=()=>dispatch('new');$('clear-chats').onclick=()=>dialog('Clear all conversations?',['This removes the chat history from this browser session. Export anything you want to keep first.'],()=>dispatch('clear'));$('lock-ai').hidden=!(data.mode==='watsonx'&&data.canLock);$('lock-ai').onclick=()=>dispatch('lock');
 $('export-chat').onclick=()=>{const lines=['# Connoisseur Companion','',data.mode==='watsonx'?'Watsonx portfolio session':'Fictional catalog · MCP demo',''];for(const m of messages){lines.push('## '+(m.role==='user'?'You':'Connoisseur'),'',m.content,'');for(const t of safeTrace(m.trace))lines.push(`- MCP: ${t.tool} | ${t.status} | ${t.elapsed_ms} ms`);lines.push('');}const blob=new Blob([lines.join('\n')],{type:'text/markdown;charset=utf-8'});const url=URL.createObjectURL(blob);const a=element('a');a.href=url;a.download='connoisseur-chat.md';app.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1500);notify('Conversation exported');};
 $('question').oninput=syncInput;$('question').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send($('question').value);}};$('composer').onsubmit=e=>{e.preventDefault();send($('question').value);};
 $('top-mode').textContent=data.mode==='watsonx'?'Watsonx enabled':'MCP demo';$('side-mode').textContent=data.mode==='watsonx'?'Watsonx enabled':'MCP discovery';$('side-mode-copy').textContent=data.mode==='watsonx'?'Dining + general AI · Metered model':'Live tool calls · No LLM inference';
 const signature=JSON.stringify([active.id,messages,s.pending?.id||null]);const changed=s.lastSignature!==signature;s.lastSignature=signature;s.lastChat=active.id;s.lastCount=messages.length;updateControls();if(changed)renderMessages(true);if(!s.pending&&changed&&data.ack)notify('Conversation updated');if(completedSend&&app.getBoundingClientRect().width>760)$('question').focus({preventScroll:true});
}
'''


if __name__ == "__main__":
    main()
