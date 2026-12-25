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

from core.chat_service import ChatServiceError
from core.quota import QuotaExceeded
from services.mcp_service import MCPToolError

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
    return {'id': uuid.uuid4().hex, 'title': 'New conversation', 'route': 'auto', 'messages': []}


def active_chat(state):
    return next(c for c in state['chats'] if c['id'] == state['active'])


def public_state(state, mode, live_enabled=False, can_lock=False, theme='light'):
    return {'chats': state['chats'], 'active': state['active'], 'ack': state['ack'],
            'mode': mode, 'liveEnabled': bool(live_enabled), 'canLock': bool(can_lock),
            'defaultRoute': 'auto' if live_enabled else 'demo',
            'theme': theme if theme in {'light', 'dark'} else 'light'}


def make_title(question):
    title = ' '.join(question.split())
    return title[:53] + ('…' if len(title) > 53 else '')


def handle_event(state, event, runner, mode, live_enabled=False):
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
    if kind == 'clear' or (kind == 'lock' and mode == 'gemini'):
        fresh = new_session()
        fresh.update(ack=event_id, seen=state['seen'])
        return fresh
    if kind != 'send' or event.get('chat') != state['active']:
        return state
    question = event.get('question')
    if not isinstance(question, str) or not question.strip():
        return state
    question = question.strip()[:MAX_INPUT]
    route = event.get('route')
    if mode == 'demo':
        route = 'demo'
    elif not isinstance(route, str) or route not in {'auto', 'general', 'dining', 'demo'}:
        route = 'auto' if live_enabled else 'demo'
    if route != 'demo' and not live_enabled:
        route = 'demo'
    history = chat['messages'][-MAX_MESSAGES:]
    if not history:
        chat['title'] = make_title(question)
    chat['route'] = route
    user = {'role': 'user', 'content': question, 'route': route}
    reply = {'role': 'assistant', 'route': route, 'trace': []}
    normalized = re.sub(r'\s+', ' ', question.casefold()).strip(' !?.,')
    if route == 'demo' and normalized in GREETINGS:
        reply.update(content=(
            'Hello! I’m Connoisseur, your restaurant discovery companion. '
            'Ask me about a fictional restaurant, find a dining atmosphere, explore a neighborhood, '
            'or read a sample review. Try **Cinder & Coast** or **Find moody restaurants**.'
            + '\n\nChoose **Auto AI** or **General AI** for live model responses when enabled.'
        ), local_help=True)
    else:
        try:
            answer, trace = runner(question, history, route, mode)
            if not isinstance(answer, str) or not answer.strip():
                raise ValueError('Empty response')
            if route == 'demo' and answer.startswith('No matching sample restaurant.'):
                answer += ('\n\n*This public demo is limited to the fictional dining catalog. '
                           'General knowledge, coding and writing questions require enabled live AI.*')
            reply.update(content=answer, trace=trace if isinstance(trace, list) else [])
        except (ChatServiceError, QuotaExceeded, MCPToolError) as exc:
            LOGGER.warning('Chat request unavailable: %s', type(exc).__name__)
            reply.update(content=str(exc), failed=True)
        except TimeoutError:
            LOGGER.warning('Chat request timed out')
            reply.update(content='The request timed out. Please try again.', failed=True)
        except (OSError, RuntimeError, ValueError) as exc:
            LOGGER.warning('Chat request failed: %s', type(exc).__name__)
            reply.update(content='The request could not be completed. Please retry in a new message. '
                                 'If the issue continues, the app owner can check the server logs.', failed=True)
    chat['messages'] = (history + [user, reply])[-MAX_MESSAGES:]
    return state


async def backend_reply(question, history, route, mode, settings, session_id):
    from agent import chat_with_trace
    runtime = 'demo' if route == 'demo' else mode
    return await asyncio.wait_for(
        chat_with_trace(question, history, runtime, route, settings, session_id),
        timeout=settings.ai_timeout_seconds + 5,
    )


def main():
    import streamlit as st
    from dotenv import load_dotenv

    from core.config import ConfigurationError, Settings, secrets_as_strings

    st.set_page_config(page_title='Connoisseur Companion AI', page_icon='💎',
                       layout='wide', initial_sidebar_state='expanded')
    secret_values = {}
    try:
        secret_values = secrets_as_strings(st.secrets)
    except FileNotFoundError:
        pass
    for name, value in secret_values.items():
        if not os.environ.get(name, '').strip():
            os.environ[name] = value
    load_dotenv(override=False)
    try:
        settings = Settings.from_sources(os.environ)
    except ConfigurationError as exc:
        st.error(str(exc))
        st.stop()

    configured_live = settings.live_ai_enabled
    authorized = bool(
        configured_live
        and (not settings.app_password or st.session_state.get('premium_authorized'))
    )
    live_enabled = authorized
    can_lock = bool(
        settings.app_mode == 'gemini'
        and settings.app_password
        and not settings.allow_public_llm
        and st.session_state.get('premium_authorized')
    )

    ui_theme = st.session_state.get('cc_ui_theme', 'light')
    sidebar_bg, sidebar_ink = (
        ('#202622', '#eef0e9') if ui_theme == 'dark' else ('#f2f0eb', '#232923')
    )
    st.html(f'''<style>
        [data-testid="stMainBlockContainer"] {{max-width:none!important;padding:4rem 1rem .7rem!important;}}
        [data-testid="stAppViewContainer"],[data-testid="stSidebar"] {{background:{sidebar_bg};color:{sidebar_ink};}}
        [data-testid="stHeader"] {{background:{sidebar_bg};color:{sidebar_ink};}}
        [data-testid="stHeader"] button {{color:{sidebar_ink};}}
        [data-testid="stSidebar"] .cc-sidebar-brand {{display:flex;align-items:center;gap:.65rem;padding:.3rem .15rem 1.1rem;}}
        [data-testid="stSidebar"] .cc-sidebar-mark {{display:grid;place-items:center;width:2.4rem;height:2.4rem;border-radius:.7rem;background:#315b4b;color:white;font-size:1.35rem;}}
        [data-testid="stSidebar"] .cc-sidebar-brand strong {{display:block;color:{sidebar_ink};font-size:1rem;line-height:1.15;}}
        [data-testid="stSidebar"] .cc-sidebar-brand small {{display:block;margin-top:.2rem;color:#626a62;font-size:.58rem;letter-spacing:.17rem;}}
        [data-testid="stSidebar"] input {{background:{'#222a25' if ui_theme == 'dark' else '#fffefa'};color:{sidebar_ink};}}
        @media(max-width:600px){{[data-testid="stMainBlockContainer"] {{padding:4rem .3rem .45rem!important;}}}}
    </style>''')
    if not hasattr(st.components, 'v2'):
        st.error('This edition requires the existing Streamlit 1.66.0 dependency. Check requirements.txt.')
        st.stop()

    @st.cache_resource(show_spinner=False)
    def gate(limit):
        return threading.BoundedSemaphore(limit)

    if 'quota_session_id' not in st.session_state:
        st.session_state.quota_session_id = uuid.uuid4().hex

    def run(question, history, route, runtime):
        from core.chat_service import ChatServiceError

        semaphore = gate(settings.max_concurrent_requests)
        if not semaphore.acquire(blocking=False):
            raise ChatServiceError('The assistant is busy. Please wait a moment and try again.')
        try:
            return asyncio.run(
                backend_reply(
                    question,
                    history,
                    route,
                    runtime,
                    settings,
                    st.session_state.quota_session_id,
                )
            )
        finally:
            semaphore.release()

    if st.session_state.get('premium_runtime') != settings.app_mode or 'premium_state' not in st.session_state:
        st.session_state.premium_state = new_session()
        st.session_state.premium_runtime = settings.app_mode
    state = st.session_state.premium_state

    def sidebar_event(kind, **values):
        current = st.session_state.premium_state
        event = {'id': uuid.uuid4().hex, 'type': kind, **values}
        st.session_state.premium_state = handle_event(
            current, event, run, settings.app_mode, live_enabled
        )
        if kind == 'lock' and settings.app_mode == 'gemini':
            st.session_state.premium_authorized = False
        st.rerun()

    def authenticate():
        attempt = st.session_state.get('cc_password_input', '')
        valid = isinstance(attempt, str) and hmac.compare_digest(
            attempt.encode(), settings.app_password.encode()
        )
        st.session_state.premium_authorized = bool(valid)
        st.session_state.cc_login_error = not valid
        st.session_state.cc_password_input = ''

    with st.sidebar:
        st.markdown(
            '<div class="cc-sidebar-brand"><span class="cc-sidebar-mark">◇</span>'
            '<span><strong>Connoisseur</strong><small>COMPANION</small></span></div>',
            unsafe_allow_html=True,
        )
        if st.button('＋ New chat', key='cc_new_chat', use_container_width=True):
            sidebar_event('new')

        st.markdown('#### Conversations')
        for chat in reversed(state['chats']):
            columns = st.columns([5, 1], gap='small')
            if columns[0].button(
                chat['title'],
                key=f"cc_select_{chat['id']}",
                help=chat['title'],
                type='primary' if chat['id'] == state['active'] else 'secondary',
                use_container_width=True,
            ):
                sidebar_event('select', chat=chat['id'])
            if columns[1].button(
                '×',
                key=f"cc_delete_{chat['id']}",
                help=f"Delete {chat['title']}",
                use_container_width=True,
            ):
                sidebar_event('delete', chat=chat['id'])

        st.divider()
        with st.container(border=True):
            if live_enabled:
                st.markdown('**Gemini AI ready**')
                st.caption('General AI + restaurant tools')
                if can_lock and st.button(
                    'Lock AI mode', key='cc_lock_ai', use_container_width=True
                ):
                    sidebar_event('lock')
            elif settings.app_mode == 'gemini' and settings.gemini_api_key:
                st.markdown('**Unlock live AI**')
                st.caption('Access the full AI experience. Offline Demo remains available.')
                if settings.app_password:
                    with st.form('cc_owner_access', clear_on_submit=True):
                        st.text_input(
                            'Application password',
                            type='password',
                            key='cc_password_input',
                            placeholder='Application password',
                        )
                        st.form_submit_button(
                            'Unlock AI',
                            type='primary',
                            use_container_width=True,
                            on_click=authenticate,
                        )
                    if st.session_state.get('cc_login_error'):
                        st.error('Incorrect password.')
                else:
                    st.warning('Configure APP_PASSWORD in server settings to unlock live AI.')
            elif settings.app_mode == 'gemini':
                st.markdown('**Live AI unavailable**')
                st.caption('Configure GEMINI_API_KEY. Offline Demo remains available.')
            else:
                st.markdown('**Offline Demo**')
                st.caption('Fictional restaurant data · MCP tools')

        chat = active_chat(state)
        messages = chat['messages']
        export_lines = ['# Connoisseur Companion AI', '']
        for message in messages:
            export_lines.extend([
                f"## {'You' if message['role'] == 'user' else 'AI assistant'}",
                '',
                message['content'],
                '',
            ])
            for item in message.get('trace', []):
                export_lines.append(
                    f"- MCP: {item['tool']} | {item['status']} | {item['elapsed_ms']} ms"
                )
        st.download_button(
            '↓ Export conversation',
            data='\n'.join(export_lines),
            file_name='connoisseur-chat.md',
            mime='text/markdown',
            disabled=not messages,
            use_container_width=True,
        )
        st.markdown(
            '[↗ View source](https://github.com/ahmedghaffar5/Connoisseur-Companion-AI)'
        )
        if st.session_state.get('cc_confirm_clear'):
            st.warning('Clear all conversations from this session?')
            clear_columns = st.columns(2)
            if clear_columns[0].button('Clear', key='cc_confirm_clear_yes'):
                st.session_state.cc_confirm_clear = False
                sidebar_event('clear')
            if clear_columns[1].button('Cancel', key='cc_confirm_clear_no'):
                st.session_state.cc_confirm_clear = False
                st.rerun()
        elif st.button('Clear session chats', key='cc_clear_chats', use_container_width=True):
            st.session_state.cc_confirm_clear = True
            st.rerun()
        st.markdown('---')
        st.caption('◇  Connoisseur Companion AI')

    component = st.components.v2.component('connoisseur_diamond_workspace', html=UI_HTML,
                                          css=UI_CSS, js=UI_JS, isolate_styles=True)
    result = component(key='diamond_workspace',
                       data=public_state(
                           state, settings.app_mode, live_enabled, can_lock, ui_theme
                       ),
                       on_event_change=lambda: None)
    event = getattr(result, 'event', None)
    if isinstance(event, dict) and event.get('id') not in state['seen']:
        if event.get('type') == 'theme':
            event_id = event.get('id')
            if (
                isinstance(event_id, str)
                and event_id != st.session_state.get('cc_last_theme_event')
                and event.get('theme') in {'light', 'dark'}
            ):
                st.session_state.cc_ui_theme = event['theme']
                st.session_state.cc_last_theme_event = event_id
                st.rerun()
        else:
            next_state = handle_event(state, event, run, settings.app_mode, live_enabled)
            if next_state is not state:
                st.session_state.premium_state = next_state
                if (
                    event.get('type') == 'lock'
                    and settings.app_mode == 'gemini'
                    and not settings.allow_public_llm
                ):
                    st.session_state.premium_authorized = False
                st.rerun()
            st.rerun()


UI_HTML = r'''
<div class="cc-app" id="cc-app" data-theme="light">
  <main class="cc-main" aria-label="Connoisseur chat workspace">
    <header class="cc-topbar"><div class="cc-top-left"><div><div class="cc-top-title">Connoisseur Companion AI <span class="cc-version">DIAMOND</span></div><div class="cc-top-sub" id="top-sub">A practical general-purpose assistant</div></div></div><div class="cc-top-right"><span class="cc-mode-pill"><span class="cc-status-dot"></span><span id="top-mode">Offline Demo</span></span><button class="cc-icon" id="theme-toggle" aria-label="Switch to dark theme" title="Switch theme" data-icon="moon"></button><button class="cc-icon" id="info-toggle" aria-label="About this assistant" title="About this assistant" data-icon="info"></button></div></header>
    <div class="cc-scroll" id="scroll-area" tabindex="0" aria-label="Chat content">
      <div class="cc-content" id="content">
        <section class="cc-welcome" id="welcome">
          <div class="cc-eyebrow"><span class="cc-eyebrow-mark" data-icon="sparkle"></span> YOUR AI COMPANION</div>
          <h1 id="welcome-title">How can I help you today?</h1>
          <p id="welcome-copy">Explore the demo or unlock your full AI experience.</p>
          <div class="cc-suggestions" id="suggestions"></div>
          <p class="cc-welcome-note" id="welcome-note"><span data-icon="info"></span> Offline Demo uses fictional restaurant data. Free-tier AI prompts may be reviewed; do not share sensitive information.</p>
        </section>
        <section class="cc-messages" id="messages" hidden aria-label="Conversation"></section>
      </div>
    </div>
    <div class="cc-composer-wrap"><div class="cc-composer-inner">
      <div id="mode-selector" class="cc-mode-selector" role="group" aria-label="Assistant mode"><button class="cc-mode-choice" data-route="auto">Auto AI</button><button class="cc-mode-choice" data-route="general">General AI</button><button class="cc-mode-choice" data-route="dining">Dining AI</button><button class="cc-mode-choice" data-route="demo">Offline Demo</button></div>
      <form id="composer" class="cc-composer"><label class="cc-sr" for="question">Your message</label><textarea id="question" maxlength="1500" rows="1" placeholder="Explore the restaurant catalog…" aria-describedby="composer-hint"></textarea><div class="cc-compose-bottom"><div class="cc-compose-label"><span data-icon="layers"></span><span id="composer-mode">MCP discovery</span></div><button id="send" class="cc-send" type="submit" aria-label="Send message" title="Send message" disabled data-icon="arrow-up"></button></div></form>
      <div class="cc-hint" id="composer-hint"><span id="disclaimer">Offline Demo · Fictional catalog</span><span class="cc-desktop-hint">Enter to send · Shift+Enter for a new line</span></div>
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
  position:relative;display:flex;width:100%;height:calc(100dvh - 8.3rem);min-height:480px;overflow:hidden;border:1px solid var(--line);border-radius:16px;background:var(--bg);color:var(--ink);font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",Arial,sans-serif;font-size:14px;line-height:1.5;letter-spacing:0;container-type:inline-size;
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
.cc-logo{display:grid!important;place-items:center;width:39px;height:39px;background:var(--accent);color:var(--on-accent);border-radius:12px;}
.cc-logo svg{width:23px;height:23px;}
.cc-main{display:flex;flex-direction:column;min-width:0;flex:1;overflow:hidden;background:var(--bg);}
.cc-topbar{display:flex;justify-content:space-between;gap:12px;align-items:center;padding:17px 26px;min-height:72px;border-bottom:1px solid var(--line);flex:none;}
.cc-top-left,.cc-top-right{display:flex;align-items:center;gap:10px;min-width:0;}
.cc-top-title{font-size:16px;font-weight:650;letter-spacing:-.4px;line-height:1.4;display:flex;gap:9px;align-items:center;flex-wrap:wrap;}
.cc-version{font-size:9px;letter-spacing:1.05px;font-weight:700;border:1px solid var(--line);background:var(--paper);border-radius:5px;padding:2px 5px;color:var(--muted);white-space:nowrap;}
.cc-top-sub{font-size:11.5px;color:var(--muted);margin-top:2px;}
.cc-status-dot{display:block;width:7px;height:7px;background:#648b73;border-radius:50%;flex:none;}
.cc-mode-pill{display:flex;align-items:center;gap:6px;padding:5px 9px;border:1px solid var(--line);border-radius:999px;color:var(--muted);font-size:11px;font-weight:550;white-space:nowrap;}
.cc-mode-pill .cc-status-dot{width:6px;height:6px;}
.cc-scroll{flex:1;min-height:0;overflow-y:auto;overflow-x:hidden;scrollbar-width:thin;scrollbar-color:var(--line) transparent;}
.cc-content{width:min(100%,850px);margin:0 auto;padding:32px 28px 25px;min-height:100%;display:flex;flex-direction:column;}
.cc-welcome{width:100%;max-width:794px;margin:auto;display:flex;flex-direction:column;align-items:center;padding:16px 0 12px;text-align:center;}
.cc-eyebrow{display:flex;align-items:center;gap:8px;color:var(--accent);font-weight:650;letter-spacing:1.7px;font-size:10px;margin-bottom:12px;}
.cc-eyebrow-mark{width:30px;height:30px;background:var(--accent-soft);border:1px solid var(--line);border-radius:9px;}
.cc-eyebrow-mark svg{width:17px;height:17px;}
.cc-welcome h1{margin:0;color:var(--ink);font-family:Georgia,"Times New Roman",serif;font-weight:400;font-size:clamp(36px,3.8cqi,48px);line-height:1.12;letter-spacing:-1.3px;}
.cc-welcome h1 em{font-weight:400;font-style:italic;color:var(--accent);}
.cc-welcome>p:not(.cc-welcome-note){color:var(--muted);font-size:14px;line-height:1.65;max-width:580px;margin:11px 0 19px;}
.cc-suggestions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;width:100%;}
.cc-suggestion{min-height:74px;display:flex;align-items:center;text-align:left;gap:12px;padding:12px 14px;border:1px solid var(--line);background:var(--paper);border-radius:12px;color:var(--ink);box-shadow:0 2px 6px #00000003;transition:border-color .16s,background .16s;}
.cc-suggestion:hover:not(:disabled){background:var(--accent-soft);border-color:var(--focus);}
.cc-suggest-icon{width:36px;height:36px;border-radius:10px;color:var(--accent);background:var(--accent-soft);}
.cc-suggest-icon svg{width:19px;height:19px;}
.cc-suggest-copy{display:flex;flex-direction:column;min-width:0;flex:1;}
.cc-suggest-copy strong{font-size:13px;font-weight:650;line-height:1.4;}
.cc-suggest-copy small{margin-top:4px;color:var(--muted);font-size:12px;line-height:1.45;}
.cc-suggest-arrow{color:var(--faint);margin-left:auto;}
.cc-suggest-arrow svg{width:15px;height:15px;}
.cc-welcome-note{font-size:11px;color:var(--muted);display:flex;align-items:center;justify-content:center;gap:6px;margin:12px 0 0;line-height:1.5;}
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
.cc-markdown a{color:var(--accent);text-decoration:underline;text-underline-offset:2px;}
.cc-markdown table{display:block;width:max-content;max-width:100%;overflow-x:auto;border-collapse:collapse;border-spacing:0;margin:12px 0;font-size:13px;}
.cc-markdown th,.cc-markdown td{border:1px solid var(--line);padding:7px 10px;text-align:left;vertical-align:top;min-width:84px;}
.cc-markdown th{background:var(--soft);font-weight:650;}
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
.cc-dialog-backdrop{position:absolute;inset:0;background:#0006;z-index:20;}
.cc-dialog-backdrop{display:flex;justify-content:center;align-items:center;padding:20px;z-index:30;}
.cc-dialog{width:min(100%,440px);max-height:90%;overflow:auto;background:var(--paper);border:1px solid var(--line);border-radius:16px;padding:23px;box-shadow:0 16px 60px #0003;}
.cc-dialog-head{display:flex;justify-content:space-between;align-items:center;}
.cc-dialog h2{font-size:20px;letter-spacing:-.4px;margin:17px 0 9px;line-height:1.3;}
.cc-dialog p{font-size:13.5px;line-height:1.7;color:var(--muted);margin:0 0 11px;}
.cc-dialog-actions{display:flex;justify-content:flex-end;gap:9px;margin-top:18px;}
.cc-dialog-actions button{padding:9px 13px;border:1px solid var(--line);border-radius:8px;color:var(--ink);background:var(--soft);font-weight:600;}
.cc-dialog-actions .primary{background:var(--accent);color:var(--on-accent);border-color:transparent;}
.cc-sr{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0;}
@media(prefers-reduced-motion:reduce){.cc-app *{animation:none!important;transition:none!important;}}
@container (max-width:1020px){.cc-topbar{padding-left:20px;padding-right:20px;}.cc-content{padding-left:24px;padding-right:24px;}.cc-composer-wrap{padding-left:24px;padding-right:24px;}.cc-suggestion{padding:12px 10px;gap:9px;}.cc-suggest-arrow{display:none;}}
@container (max-width:760px){.cc-topbar{padding:12px 14px;min-height:62px;gap:6px;}.cc-top-left,.cc-top-right{gap:5px;}.cc-top-title{font-size:14px;gap:5px;}.cc-top-sub{font-size:10px;}.cc-mode-pill{display:none;}.cc-top-right .cc-icon{width:34px;height:34px;}.cc-content{padding:24px 16px 20px;}.cc-welcome{padding:0;}.cc-welcome h1{font-size:38px;letter-spacing:-1px;}.cc-welcome>p:not(.cc-welcome-note){font-size:14px;margin:13px 0 20px;}.cc-eyebrow{font-size:9px;margin-bottom:14px;}.cc-suggestions{gap:8px;}.cc-suggestion{min-height:70px;}.cc-suggest-icon{width:31px;height:31px;}.cc-suggest-icon svg{width:17px;height:17px;}.cc-suggest-copy strong{font-size:12px;}.cc-suggest-copy small{font-size:11px;}.cc-composer-wrap{padding:7px 16px 10px;}.cc-hint{font-size:10px;justify-content:center;text-align:center;}.cc-desktop-hint{display:none;}.cc-message{gap:9px;}.cc-markdown{font-size:14px;}.cc-msg-avatar{width:31px;height:31px;}.cc-message.user .cc-msg-body{max-width:90%;}.cc-messages{gap:23px;}}
@container (max-width:420px){.cc-version{display:none;}.cc-top-sub{display:none;}.cc-top-title{font-size:14px;}.cc-suggestions{grid-template-columns:1fr;}.cc-suggestion{min-height:58px;}.cc-welcome h1{font-size:35px;}.cc-welcome-note{font-size:10px;}.cc-content{padding-top:20px;}.cc-composer textarea{font-size:16px;}.cc-suggest-copy small{font-size:11.5px;}}
@media(max-height:780px){.cc-content{padding-top:12px;padding-bottom:12px;}.cc-welcome{padding:6px 0;}.cc-welcome h1{font-size:clamp(34px,3.5cqi,42px);}.cc-welcome>p:not(.cc-welcome-note){margin:8px 0 13px;}.cc-suggestion{min-height:64px;padding:9px 11px;}.cc-welcome-note{margin-top:9px;}}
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
 ['restaurant','Explore dining','Browse sample restaurants','Tell me about Cinder & Coast','auto'],
 ['atmosphere','Find your atmosphere','Discover a dining vibe','Find moody restaurants','auto'],
 ['compass','Discover a neighborhood','Explore something delicious','Zen dining in Little Tokyo?','auto'],
 ['review','Read a sample review','See a fictional restaurant review','Review Cinder & Coast','auto']
];
const generalSuggestions = [
 ['sparkle','Explore an idea','Learn something new','Explain how AI agents use tools.','auto'],
 ['review','Write & create','Turn ideas into words','Write a concise professional project introduction.','auto'],
 ['layers','Code & solve','Get help with programming','Explain this Python error: TypeError.','general'],
 ['restaurant','Discover dining','Explore the sample catalog','Tell me about Cinder & Coast','auto']
];
const lockedSuggestions = [
 ['restaurant','Explore restaurants','Browse the sample catalog','Tell me about Cinder & Coast','demo'],
 ['atmosphere','Find your atmosphere','Discover a dining vibe','Find moody restaurants','demo'],
 ['compass','Discover cuisines','Explore something delicious','Find Japanese restaurants','demo'],
 ['sparkle','Unlock general AI','Ask questions on any topic','','unlock']
];
function element(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=String(text);return e;}
function icon(e,name){e.dataset.icon=name;e.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">'+(icons[name]||icons.sparkle)+'</svg>';return e;}
function iconSpan(name,cls=''){return icon(element('span',cls),name);}
function inlineMarkdown(target,text){
 const source=String(text),rx=/(\[[^\]\n]+\]\([^)]+\)|`[^`\n]+`|\*\*[^*\n]+\*\*|__[^_\n]+__|\*[^*\n]+\*)/g;
 let pos=0;
 for(const match of source.matchAll(rx)){
  target.append(document.createTextNode(source.slice(pos,match.index)));
  const token=match[0],link=token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
  if(link){
   let url=null;
   try{url=new URL(link[2]);}catch(_){}
   if(url&&['http:','https:','mailto:'].includes(url.protocol)){
    const anchor=element('a','',link[1]);anchor.href=url.href;anchor.rel='noopener noreferrer';
    if(url.protocol!=='mailto:')anchor.target='_blank';
    target.append(anchor);
   }else target.append(document.createTextNode(link[1]));
  }else{
   let tag='em',body=token.slice(1,-1);
   if(token.startsWith('`'))tag='code';
   else if(token.startsWith('**')||token.startsWith('__')){tag='strong';body=token.slice(2,-2);}
   target.append(element(tag,'',body));
  }
  pos=match.index+token.length;
 }
 target.append(document.createTextNode(source.slice(pos)));
}
function renderMarkdown(target,text){
 const lines=String(text).replace(/\r\n/g,'\n').split('\n');let list=null,para=[],code=null;
 const flush=()=>{if(para.length){let p=element('p');inlineMarkdown(p,para.join('\n'));target.append(p);para=[];}};
 const tableCells=line=>line.trim().replace(/^\|/,'').replace(/\|$/,'').split('|').map(cell=>cell.trim());
 const isTableRule=line=>/^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
 for(let index=0;index<lines.length;index++){
  const line=lines[index];
  if(code===null&&line.includes('|')&&index+1<lines.length&&isTableRule(lines[index+1])){
   flush();list=null;
   const table=element('table','cc-markdown-table');
   const head=element('thead'),headRow=element('tr');
   for(const cell of tableCells(line)){const th=element('th');inlineMarkdown(th,cell);headRow.append(th);}
   head.append(headRow);table.append(head);
   const body=element('tbody');index+=2;
   while(index<lines.length&&lines[index].includes('|')){
    const row=element('tr');
    for(const cell of tableCells(lines[index])){const td=element('td');inlineMarkdown(td,cell);row.append(td);}
    body.append(row);index++;
   }
   table.append(body);target.append(table);index--;continue;
  }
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
 const body=element('div','cc-msg-body');const trace=safeTrace(msg.trace);
 const name=msg.route==='demo'?'Offline Demo':msg.route==='dining'||(msg.route==='auto'&&trace.length)?'Dining assistant':'AI assistant';
 const label=element('div','cc-msg-label',user?'You':name);
 if(!user&&msg.failed)label.append(element('small','','Request issue'));
 body.append(label);const text=element('div','cc-markdown');if(user)text.textContent=msg.content;else renderMarkdown(text,msg.content);body.append(text);
 if(!user){if(trace.length){const details=element('details','cc-trace');const sum=element('summary');sum.append(iconSpan('activity'),element('span','',`MCP activity · ${trace.length} tool call${trace.length===1?'':'s'}`),iconSpan('chevron','cc-trace-arrow'));details.append(sum);const inner=element('div','cc-trace-body');for(const t of trace){const item=element('div','cc-trace-row');item.append(element('code','',t.tool),element('span',t.status==='ok'?'cc-ok':'cc-error',t.status==='ok'?'OK':'Error'),element('span','cc-time',`${t.elapsed_ms} ms`));inner.append(item);}inner.append(element('p','','Recorded tool durations, not total answer latency. OK means protocol success, not necessarily a matching record.'));details.append(inner);body.append(details);}
  const footer=element('div','cc-response-footer');const b=icon(makeButton('','cc-icon',async()=>{try{await navigator.clipboard.writeText(String(msg.content));icon(b,'check');b.setAttribute('aria-label','Copied response');notify('Response copied');}catch(_){const ta=document.createElement('textarea');ta.value=String(msg.content);ta.style.position='fixed';ta.style.left='-9999px';document.body.append(ta);ta.select();let ok=false;try{ok=document.execCommand('copy');}catch(_){}ta.remove();notify(ok?'Response copied':'Copy unavailable; select the response text.');}}),'copy');b.setAttribute('aria-label','Copy response');b.title='Copy response';footer.append(b);
  const status=msg.failed?'Request failed':msg.route==='demo'?'Offline Demo · Local response':msg.route==='general'?'Model response · No MCP tools':trace.length?'Retrieved using MCP':'AI response · No tool call';footer.append(element('span','',status));body.append(footer);
 }
 row.append(body);return row;
}
export default function(component){
 const {parentElement,data,setTriggerValue}=component;
 const app=parentElement.querySelector('#cc-app');if(!app||!data)return;
 const $=id=>app.querySelector('#'+id);const active=getActive(data);
 const s=app.__ccState||(app.__ccState={theme:data.theme||'light',route:data.defaultRoute||'demo',pending:null,lastChat:null,lastLive:null,dialog:null});
 const notify=text=>{$('live-status').textContent=text;};
 const acknowledged=s.pending&&data.ack===s.pending.id;const completedSend=acknowledged&&s.pending.type==='send';if(acknowledged){s.pending=null;notify('Ready');}
 if(s.lastLive!==data.liveEnabled){s.route=data.liveEnabled?'auto':'demo';s.lastLive=data.liveEnabled;}
 if(s.lastChat!==active.id){s.route=active.route||data.defaultRoute||'demo';if(!data.liveEnabled)s.route='demo';$('question').value='';}
 const busy=!!s.pending;
 const messages=Array.isArray(active.messages)?active.messages:[];
 const refreshIcons=()=>{app.querySelectorAll('[data-icon]').forEach(e=>icon(e,e.dataset.icon));};
 refreshIcons();
 const syncTheme=()=>{s.theme=data.theme||'light';app.dataset.theme=s.theme;icon($('theme-toggle'),s.theme==='dark'?'sun':'moon');$('theme-toggle').setAttribute('aria-label',s.theme==='dark'?'Switch to light theme':'Switch to dark theme');};syncTheme();
 const syncInput=()=>{const input=$('question');input.style.height='auto';input.style.height=Math.min(130,Math.max(28,input.scrollHeight))+'px';$('send').disabled=!!s.pending||!input.value.trim();input.disabled=!!s.pending;};
 $('theme-toggle').onclick=()=>{const theme=s.theme==='dark'?'light':'dark';try{setTriggerValue('event',{id:Date.now().toString(36)+'-'+Math.random().toString(36).slice(2),type:'theme',theme});}catch(_){notify('Could not change theme. Please retry.');}};
 function hideDialog(){s.dialog=null;$('dialog-wrap').hidden=true;if(s.dialogFocus&&s.dialogFocus.isConnected)s.dialogFocus.focus();}
 function dialog(title,paragraphs,confirm){s.dialogFocus=parentElement.activeElement||document.activeElement;$('dialog-title').textContent=title;$('dialog-content').replaceChildren(...paragraphs.map(x=>element('p','',x)));$('dialog-actions').replaceChildren(makeButton(confirm?'Cancel':'Close','',hideDialog));if(confirm)$('dialog-actions').append(makeButton('Clear','primary',()=>{hideDialog();confirm();}));$('dialog-wrap').hidden=false;s.dialog=true;$('dialog-close').focus();}
 $('dialog-close').onclick=hideDialog;$('dialog-wrap').onclick=e=>{if(e.target===$('dialog-wrap'))hideDialog();};
 app.onkeydown=e=>{if(e.key==='Escape'&&s.dialog)hideDialog();if(s.dialog&&e.key==='Tab'){const controls=[...$('dialog-wrap').querySelectorAll('button:not([disabled])')];const focus=parentElement.activeElement||document.activeElement;if(e.shiftKey&&focus===controls[0]){e.preventDefault();controls.at(-1).focus();}else if(!e.shiftKey&&focus===controls.at(-1)){e.preventDefault();controls[0].focus();}}};
 $('info-toggle').onclick=()=>dialog('About Connoisseur Companion AI',[data.liveEnabled?'Auto AI uses a general-purpose Google model and can call restaurant tools when relevant. General AI does not use MCP; Dining AI can retrieve sample catalog results.':'Offline Demo uses real MCP retrieval for fictional restaurant data and does not provide general-purpose AI.','Restaurant lookup, vibe search and sample reviews are read-only tools. Tool activity appears below answers.','Conversation history stays in this browser session. Free-tier Google AI prompts and responses may be used to improve Google products and may be reviewed; do not submit sensitive or confidential information. No browsing or code execution is provided.']);
 const renderSuggestions=()=>{
  const items=!data.liveEnabled?lockedSuggestions:s.route==='dining'?diningSuggestions:generalSuggestions;
  const target=$('suggestions');target.replaceChildren();
  for(const [ic,title,copyText,question,route] of items){
   const b=makeButton('','cc-suggestion',()=>{
    if(route==='unlock'){notify('Unlock live AI from the sidebar to use general AI.');return;}
    send(question,route);
   });
   b.disabled=!!s.pending;
   b.setAttribute('aria-label',`${title}. ${copyText}`);
   const copy=element('span','cc-suggest-copy');
   copy.append(element('strong','',title),element('small','',copyText));
   b.append(iconSpan(ic,'cc-suggest-icon'),copy,iconSpan('arrow','cc-suggest-arrow'));
   target.append(b);
  }
 };
 function updateRoute(){
  const isGeneral=s.route==='general',isDining=s.route==='dining',isDemo=s.route==='demo';
  const routeLabel=isDemo?'Offline Demo':isGeneral?'General AI':isDining?'Dining AI':'Auto AI';
  app.querySelectorAll('[data-route]').forEach(button=>{
   const locked=!data.liveEnabled&&button.dataset.route!=='demo';
   button.classList.toggle('active',button.dataset.route===s.route);
   button.setAttribute('aria-pressed',String(button.dataset.route===s.route));
   button.setAttribute('aria-disabled',String(locked));
   button.disabled=!!s.pending;
   button.onclick=()=>{
    if(s.pending)return;
    if(locked){notify('Unlock live AI from the sidebar to use this mode.');return;}
    s.route=button.dataset.route;updateRoute();
   };
  });
  $('top-sub').textContent='Your intelligent everyday companion';
  $('top-mode').textContent=routeLabel;
  $('composer-mode').textContent=isDemo?'Offline restaurant catalog':isGeneral?'General-purpose AI':isDining?'Restaurant AI · MCP tools':'AI with restaurant tools when useful';
  $('question').placeholder=data.liveEnabled?'Ask anything…':'Explore the restaurant catalog…';
  $('disclaimer').textContent=isDemo?'Offline Demo · Fictional catalog':isDining?'Sample restaurant data is fictional · MCP tools':data.liveEnabled?'AI responses may be inaccurate':'Offline Demo · Fictional catalog';
  $('welcome-title').textContent='How can I help you today?';
  $('welcome-copy').textContent=data.liveEnabled?'Ask, learn, create, code, or explore something new.':'Explore the demo or unlock your full AI experience.';
  const note=$('welcome-note');
  note.lastChild.textContent=data.liveEnabled?' AI may be inaccurate; do not share sensitive information.':' Offline Demo uses fictional restaurant data.';
  renderSuggestions();syncInput();
 }
 function renderMessages(forceScroll=false){
  const target=$('messages');
  const pending=s.pending&&s.pending.type==='send'&&s.pending.chat===active.id?s.pending:null;
  const scroll=$('scroll-area');
  const nearBottom=scroll.scrollHeight-scroll.scrollTop-scroll.clientHeight<100;
  target.replaceChildren();
  const showWelcome=messages.length===0&&!pending;
  $('welcome').hidden=!showWelcome;target.hidden=showWelcome;
  for(const msg of messages)target.append(messageNode(msg,notify));
  if(pending){
   target.append(messageNode({role:'user',content:pending.question},notify));
   const row=element('article','cc-message assistant');row.append(iconSpan('diamond','cc-msg-avatar'));
   const body=element('div','cc-msg-body');
   const pendingLabel=pending.route==='demo'?'Offline Demo':pending.route==='dining'?'Dining assistant':'AI assistant';
   body.append(element('div','cc-msg-label',pendingLabel));
   const loader=element('div','cc-loading');
   const loading=pending.route==='demo'?'Searching the offline catalog…':pending.route==='dining'?'Checking restaurant tools…':'Preparing an answer…';
   loader.append(element('span'),element('span'),element('span'),element('div','',loading));
   body.append(loader);row.append(body);target.append(row);
  }
  if(forceScroll||nearBottom)requestAnimationFrame(()=>{scroll.scrollTop=scroll.scrollHeight;});
 }
 function updateControls(){updateRoute();}
 function dispatch(type,extra={}){
  if(s.pending)return;
  const id=Date.now().toString(36)+'-'+Math.random().toString(36).slice(2);
  const event={id,type,...extra};
  s.pending={...event,chat:extra.chat||active.id};
  if(type==='send'){$('question').value='';notify('Preparing a response');}
  updateControls();if(type==='send')renderMessages(true);
  try{setTriggerValue('event',event);}
  catch(_){s.pending=null;notify('Could not send request. Please retry.');updateControls();renderMessages();}
 }
 function send(value,route=s.route){
  const q=String(value||'').trim().slice(0,1500);
  if(!q||s.pending)return;
  if(!data.liveEnabled&&route!=='demo'){notify('Unlock live AI from the sidebar to use this mode.');return;}
  dispatch('send',{question:q,route,chat:active.id});
 }
 $('question').oninput=syncInput;
 $('question').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send($('question').value);}};
 $('composer').onsubmit=e=>{e.preventDefault();send($('question').value);};
 const signature=JSON.stringify([active.id,messages,s.pending?.id||null]);
 const changed=s.lastSignature!==signature;s.lastSignature=signature;s.lastChat=active.id;
 updateControls();if(changed)renderMessages();
 if(!s.pending&&changed&&data.ack)notify('Conversation updated');
 if(completedSend&&app.getBoundingClientRect().width>760)$('question').focus({preventScroll:true});
}
'''


if __name__ == "__main__":
    main()
