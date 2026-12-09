"""Connoisseur Companion | Diamond UI. Uses the existing MCP host unchanged."""
import asyncio
import hmac
import logging
import os
import threading

import streamlit as st
from dotenv import load_dotenv
from agent import chat_with_trace

st.set_page_config(page_title='Connoisseur Companion', page_icon='💎', layout='wide', initial_sidebar_state='expanded')
load_dotenv()
logger = logging.getLogger(__name__)
MODE = os.getenv('APP_MODE', 'demo').strip().lower()
MAX_INPUT = 1500
MAX_MESSAGES = 24
MAX_CHATS = 8
REPO = 'https://github.com/ahmedghaffar5/Connoisseur-Companion-AI'
SUGGESTIONS = (
    ('Explore a restaurant', 'Tell me about Cinder & Coast', ':material/restaurant:'),
    ('Find a mood', 'Find moody restaurants', ':material/nights_stay:'),
    ('Discover a neighborhood', 'Zen dining in Little Tokyo?', ':material/explore:'),
    ('Read a sample review', 'Review Cinder & Coast', ':material/rate_review:'),
)

# Static markup only; user and model messages always use safe Markdown.
st.markdown('''
<style>
:root {color-scheme: dark; --ink:#eef1f7; --muted:#9da8b8; --accent:#b9b5ff; --surface:#141925; --line:#293243;}
.stApp {background:radial-gradient(ellipse at 60% -12%,#202038 0%,#10131c 39%,#10131c 100%); color:var(--ink);}
[data-testid="stHeader"] {background:rgba(16,19,28,.90); color:var(--ink); border-bottom:1px solid #252b38;}
[data-testid="stToolbar"] {color:var(--ink);}
[data-testid="stMainBlockContainer"], .main .block-container {max-width:960px; padding:2rem 2.5rem 2rem;}
[data-testid="stMainBlockContainer"] h1 {font-size:1.62rem; letter-spacing:-.045em; padding:0 0 .15rem; font-weight:680;}
[data-testid="stSidebar"] {background:#0d1018; border-right:1px solid #252c3a;}
[data-testid="stSidebar"] [data-testid="stSidebarContent"] {padding-top:1.25rem;}
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {gap:.72rem;}
[data-testid="stMarkdownContainer"], [data-testid="stMarkdownContainer"] p, [data-testid="stMarkdownContainer"] li {color:var(--ink); line-height:1.68;}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {color:var(--muted)!important; font-size:.8rem;}
h1,h2,h3,h4,[data-testid="stWidgetLabel"] p {color:var(--ink)!important;}
a {color:#c5c2ff!important;}
hr {border-color:#293243!important; margin:.65rem 0!important;}
.cc-brand {display:flex; align-items:center; gap:11px; padding:4px 0 12px;}
.cc-mark {display:grid; place-items:center; flex-shrink:0; width:40px; height:40px; border-radius:13px; background:linear-gradient(145deg,#312a52,#1d2844); border:1px solid #5f5784; box-shadow:0 6px 18px #0004;}
.cc-mark svg {width:25px; height:25px;}
.cc-brand strong {display:block; font-size:1.04rem; letter-spacing:-.035em; color:#f4f4fa;}
.cc-brand small {font-size:.68rem; color:#aeb8c8; letter-spacing:.13em; text-transform:uppercase;}
.cc-label {font-size:.67rem; color:#a5afbf; font-weight:650; letter-spacing:.14em; text-transform:uppercase; margin:12px 0 0;}
.cc-mode {display:flex; align-items:center; gap:8px; font-size:.78rem; color:#d4f1e1; padding:9px 11px; background:#142921; border:1px solid #264337; border-radius:10px;}
.cc-dot {width:7px; height:7px; background:#75dcab; border-radius:50%; flex-shrink:0;}
.cc-edition {display:flex; flex-wrap:wrap; gap:7px; align-items:center; margin:0 0 4px;}
.cc-pill {display:inline-flex; align-items:center; gap:6px; border:1px solid #3c3d58; background:#222235; border-radius:999px; padding:4px 10px; font-size:.69rem; font-weight:600; letter-spacing:.03em; color:#d9d7f9;}
.cc-pill-muted {color:#b0bdcd; border-color:#323b4b; background:#181e29;}
.cc-hero {text-align:center; padding:2.1rem .5rem 1.1rem; max-width:690px; margin:auto;}
.cc-hero .cc-mark {width:66px; height:66px; margin:0 auto 18px; border-radius:22px; box-shadow:0 0 38px #a095ff19;}
.cc-hero .cc-mark svg {width:36px;height:36px;}
.cc-kicker {font-size:.72rem; letter-spacing:.16em; text-transform:uppercase; color:#b9b5ff; font-weight:650; margin:0 0 10px;}
.cc-hero h2 {font-size:clamp(1.9rem,4.5vw,2.8rem); font-weight:650; letter-spacing:-.055em; line-height:1.12; margin:0 0 13px; color:#f4f3fb;}
.cc-hero p {font-size:1rem; line-height:1.65; color:#b7c0cf; margin:0 auto; max-width:530px;}
.cc-note {text-align:center; color:#a2acbd; font-size:.78rem; margin:8px 0; line-height:1.5;}
.stButton > button, [data-testid="stDownloadButton"] button, [data-testid="stLinkButton"] a, [data-testid="stFormSubmitButton"] button {background:#1b2230; color:#edf0f6!important; border:1px solid #353e50; border-radius:12px; min-height:44px; transition:background .15s,border-color .15s;}
.stButton > button:hover, [data-testid="stDownloadButton"] button:hover,[data-testid="stLinkButton"] a:hover {background:#272d40; border-color:#8b84d2; color:#fff!important;}
.stButton > button:focus-visible, [data-testid="stChatInput"] textarea:focus-visible {outline:2px solid #b9b5ff; outline-offset:2px;}
.stButton > button[kind="primary"], [data-testid="stBaseButton-primary"] {background:#4a4279!important; color:#fff!important; border:1px solid #8279bd!important;}
.stButton > button[kind="primary"]:hover,[data-testid="stBaseButton-primary"]:hover {background:#5d528e!important;}
[class*="st-key-example_"] button {min-height:76px; text-align:left; padding:12px 15px; justify-content:flex-start; background:#171d29; border-color:#323b4b;}
[class*="st-key-example_"] button p {text-align:left; font-size:.88rem; line-height:1.48;}
[class*="st-key-session_"] button {min-height:36px; justify-content:flex-start; text-align:left; padding:6px 9px; font-size:.8rem;}
[class*="st-key-session_"] button p {text-align:left; font-size:.8rem;}
[data-testid="stChatMessage"] {background:#171c27; border:1px solid #2a3242; border-radius:18px; padding:18px 20px; margin:0 0 5px; gap:13px;}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {background:#20263a; border-color:#343d54; margin-left:12%;}
[data-testid="stChatMessageAvatarAssistant"] {background:#36304f!important; color:#d8d2ff!important; border-radius:11px;}
[data-testid="stChatMessageAvatarUser"] {background:#39465d!important; color:#e7edf5!important; border-radius:11px;}
[data-testid="stChatMessage"] [data-testid="stMarkdownContainer"] p {font-size:.98rem; line-height:1.72;}
[data-testid="stChatMessage"] [data-testid="stMarkdownContainer"] code {color:#c8e8d7; background:#22392e; border-radius:4px; padding:2px 4px;}
[data-testid="stExpander"] details {background:#151b27; border:1px solid #2f394b; border-radius:10px;}
[data-testid="stExpander"] summary {color:#d2dae7; font-size:.83rem;}
[data-testid="stCodeBlock"] pre {background:#101620!important; border:1px solid #273244; border-radius:8px;}
[data-testid="stChatInput"] {border:1px solid #4e526f!important; border-radius:18px!important; background:#1b2230!important; padding:5px!important; box-shadow:0 10px 34px #0003;}
[data-testid="stChatInput"] textarea {background:#1b2230!important; color:#f4f6fc!important; caret-color:#d4ceff; font-size:1rem;}
[data-testid="stChatInput"] textarea::placeholder {color:#aab5c6!important;}
[data-testid="stChatInput"] button {color:#d4ceff!important;}
[data-testid="stBottom"], [data-testid="stBottomBlockContainer"] {background:#10131c!important; color:#e8eaf0;}
[data-testid="stBottomBlockContainer"] {max-width:960px; padding-left:2.5rem; padding-right:2.5rem;}
[data-testid="stTextInput"] input {background:#181e29!important; color:#f4f6fc!important;}
@media (max-width:700px) {
 [data-testid="stMainBlockContainer"],.main .block-container {padding:1rem 1rem 1.5rem;}
 [data-testid="stBottomBlockContainer"] {padding-left:1rem; padding-right:1rem;}
 .cc-hero {padding:1.2rem .1rem .5rem;}
 .cc-hero .cc-mark {width:52px;height:52px;}
 [data-testid="stChatMessage"] {padding:13px 12px; gap:8px;}
 [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {margin-left:4%;}
 [class*="st-key-example_"] button {min-height:58px;}
}
</style>
''', unsafe_allow_html=True)

MARK = '''<span class="cc-mark" aria-hidden="true"><svg viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M7 7h18l5 8-14 13L2 15 7 7Z" stroke="#D0C8FF" stroke-width="1.6" stroke-linejoin="round"/><path d="m2 15 28 0M7 7l5 8 4 13 4-13 5-8M12 15l4-8 4 8" stroke="#AFA5F4" stroke-width="1.2" stroke-linejoin="round"/></svg></span>'''

@st.cache_resource(show_spinner=False)
def request_gate():
    # Keep the existing single-request concurrency limit.
    return threading.BoundedSemaphore(1)

async def run_agent(question, history):
    return await asyncio.wait_for(chat_with_trace(question, history, MODE), timeout=90)

def require_ai_access():
    if MODE not in ('demo', 'watsonx'):
        st.error('Invalid APP_MODE. Configure demo or watsonx in the app settings.')
        st.stop()
    if MODE != 'watsonx':
        return
    if not all(os.getenv(k) for k in ('WATSONX_APIKEY', 'WATSONX_PROJECT_ID')):
        st.error('Watsonx mode requires configured API credentials and project ID.')
        st.stop()
    if os.getenv('ALLOW_PUBLIC_LLM') == '1':
        return
    password = os.getenv('APP_PASSWORD', '')
    if not password:
        st.error('Watsonx mode is private by default. The owner must configure APP_PASSWORD.')
        st.stop()
    if st.session_state.get('ai_authorized'):
        return
    st.info('The optional metered Watsonx mode is restricted to the portfolio owner.')
    with st.form('ai_login'):
        attempt = st.text_input('Portfolio owner access', type='password')
        submitted = st.form_submit_button('Unlock AI mode')
    if submitted:
        if hmac.compare_digest(attempt.encode('utf-8'), password.encode('utf-8')):
            st.session_state.ai_authorized = True
            st.rerun()
        st.error('Access denied.')
    st.stop()

def initialize_chats():
    if 'diamond_chats' not in st.session_state:
        old_messages = list(st.session_state.get('messages', []))[-MAX_MESSAGES:]
        st.session_state.diamond_chats = {'1': old_messages}
        st.session_state.diamond_active = '1'
        st.session_state.diamond_counter = 1
    chats = st.session_state.diamond_chats
    if st.session_state.diamond_active not in chats:
        st.session_state.diamond_active = next(reversed(chats))
    st.session_state.messages = list(chats[st.session_state.diamond_active])

def save_messages(messages):
    limited = list(messages)[-MAX_MESSAGES:]
    chats = dict(st.session_state.diamond_chats)
    chats[st.session_state.diamond_active] = limited
    st.session_state.diamond_chats = chats
    st.session_state.messages = limited

def new_chat():
    chats = dict(st.session_state.diamond_chats)
    if not chats[st.session_state.diamond_active]:
        return
    st.session_state.diamond_counter += 1
    key = str(st.session_state.diamond_counter)
    chats[key] = []
    while len(chats) > MAX_CHATS:
        del chats[next(iter(chats))]
    st.session_state.diamond_chats = chats
    st.session_state.diamond_active = key
    st.session_state.messages = []

def clear_chats():
    st.session_state.diamond_chats = {'1': []}
    st.session_state.diamond_active = '1'
    st.session_state.diamond_counter = 1
    st.session_state.messages = []

def title_for(messages):
    question = next((m['content'] for m in messages if m.get('role') == 'user'), 'New conversation')
    question = ' '.join(question.split())
    return question[:42] + ('…' if len(question) > 42 else '')

def transcript(messages):
    lines = ['# Connoisseur Companion', '', 'Fictional restaurant catalog • session transcript', '']
    for message in messages:
        lines.extend(['## ' + ('You' if message['role'] == 'user' else 'Connoisseur'), '', message['content'], ''])
        for call in message.get('trace', []):
            lines.append(f"- MCP: {call['tool']} | {call['status']} | {call['elapsed_ms']} ms")
        lines.append('')
    return '\n'.join(lines)

def show_message(message):
    user = message['role'] == 'user'
    avatar = ':material/person:' if user else ':material/diamond:'
    with st.chat_message(message['role'], avatar=avatar):
        st.caption('YOU' if user else 'CONNOISSEUR  /  MCP ASSISTANT')
        st.markdown(message['content'])
        trace = message.get('trace', [])
        if trace:
            total_ms = sum(call['elapsed_ms'] for call in trace)
            success = sum(call['status'] == 'ok' for call in trace)
            with st.expander(f'Tool activity  ·  {success}/{len(trace)} successful  ·  {total_ms:,} ms', expanded=False):
                st.caption('Actual MCP calls for this answer. Time is the sum of tool-call durations, not total response latency.')
                for call in trace:
                    st.code(f"{call['tool']}\n{call['status'].upper()}  |  {call['elapsed_ms']} ms", language=None)
        elif message.get('local_help'):
            st.caption('Interface help · no tool call needed')
        elif message.get('failed'):
            st.caption('Request failed · no successful tool trace was returned')

st.title('Connoisseur Companion')
st.markdown('<div class="cc-edition"><span class="cc-pill">✦ DIAMOND EDITION</span><span class="cc-pill cc-pill-muted">MCP-powered portfolio</span></div>', unsafe_allow_html=True)
st.caption('Restaurant discovery • fictional California catalog')
require_ai_access()
initialize_chats()

with st.sidebar:
    st.markdown('<div class="cc-brand">' + MARK + '<div><strong>Connoisseur</strong><small>Companion studio</small></div></div>', unsafe_allow_html=True)
    st.button('New chat', icon=':material/add:', key='new_chat', type='primary', use_container_width=True, on_click=new_chat)
    st.markdown('<div class="cc-label">Your conversations</div>', unsafe_allow_html=True)
    for chat_id, messages in reversed(list(st.session_state.diamond_chats.items())):
        active = chat_id == st.session_state.diamond_active
        if st.button(title_for(messages), icon=':material/chat_bubble_outline:', key=f'session_{chat_id}', type='primary' if active else 'secondary', use_container_width=True):
            if not active:
                st.session_state.diamond_active = chat_id
                st.rerun()
    st.caption('Up to 8 chats in this browser session. Not saved across sessions.')
    st.divider()
    st.markdown('<div class="cc-label">Workspace</div>', unsafe_allow_html=True)
    if MODE == 'demo':
        st.markdown('<div class="cc-mode"><span class="cc-dot"></span> Public demo · No API key</div>', unsafe_allow_html=True)
        st.caption('Rule-based routing with real MCP retrieval. No LLM inference in this mode.')
    else:
        st.markdown('<div class="cc-mode"><span class="cc-dot"></span> Watsonx · LLM mode</div>', unsafe_allow_html=True)
        st.caption('Configured IBM model selects MCP tools. Model usage may incur cost.')
    with st.expander('System architecture'):
        st.code('Streamlit UI\n   ↓ Python host\n   ↓ MCP (stdio)\n   ↓ FastMCP server\n   ↓ Fictional catalog', language=None)
        st.caption('Configured tools (not a health check)')
        st.markdown('`get_restaurant_info`\n\n`recommend_by_vibe`\n\n`get_review`')
        st.caption('Resource: culinary-map://california')
    if st.session_state.messages:
        st.download_button('Export conversation', transcript(st.session_state.messages), 'connoisseur-chat.md', mime='text/markdown', icon=':material/download:', use_container_width=True)
    st.link_button('View GitHub repository', REPO, icon=':material/code:', use_container_width=True)
    with st.expander('About this project'):
        st.caption('Portfolio adaptation of the IBM RAG and Agentic AI capstone. AI-assisted implementation; not an official IBM product. All included restaurants, ratings and reviews are fictional.')
        if st.button('Clear all session chats', key='clear_all', on_click=clear_chats, use_container_width=True):
            st.rerun()
    if MODE == 'watsonx' and os.getenv('ALLOW_PUBLIC_LLM') != '1':
        if st.button('Lock AI mode', use_container_width=True):
            st.session_state.ai_authorized = False
            clear_chats()
            st.rerun()

selected = None
if not st.session_state.messages:
    st.markdown('<div class="cc-hero">' + MARK + '<div class="cc-kicker">Your discovery workspace</div><h2>What are you in the mood for?</h2><p>Discover a sample restaurant, explore a cuisine or find a dining atmosphere that fits your mood.</p></div>', unsafe_allow_html=True)
    st.markdown('<div class="cc-label">Start exploring</div>', unsafe_allow_html=True)
    for row in range(2):
        for offset, col in enumerate(st.columns(2)):
            index = row * 2 + offset
            title, question, icon = SUGGESTIONS[index]
            with col:
                if st.button(f'**{title}**\n\n{question}', key=f'example_{index}', icon=icon, use_container_width=True):
                    selected = question
    st.markdown('<div class="cc-note">All restaurants, ratings and reviews are fictional. Not a real dining guide.</div>', unsafe_allow_html=True)
else:
    for message in st.session_state.messages:
        show_message(message)

# Greetings are handled as UI help, not simulated MCP responses.
question = st.chat_input('Ask about a restaurant, cuisine or vibe…', max_chars=MAX_INPUT) or selected
if question and question.strip():
    question = question.strip()[:MAX_INPUT]
    history = list(st.session_state.messages[-MAX_MESSAGES:])
    user_msg = {'role': 'user', 'content': question}
    if question.casefold().strip(' !?.') in {'hi', 'hey', 'hello', 'good morning', 'good evening', 'how are you', 'help', 'what can you do'}:
        reply = {'role': 'assistant', 'content': 'Hello! I can help you explore the **fictional restaurant catalog**. Try asking about Cinder & Coast, finding a moody restaurant, exploring Little Tokyo, or requesting a sample review.', 'trace': [], 'local_help': True}
        save_messages(history + [user_msg, reply])
        st.rerun()
    elif not request_gate().acquire(blocking=False):
        st.warning('The demo is handling another request. Please try again shortly.')
    else:
        show_message(user_msg)
        failed = False
        try:
            with st.spinner('Retrieving information through MCP…'):
                answer, trace = asyncio.run(run_agent(question, history))
                if not isinstance(answer, str) or not answer.strip():
                    raise RuntimeError('Empty response')
        except Exception as exc:
            logger.error('MCP or model request failed: %s', type(exc).__name__)
            answer = 'I could not complete this request. Please try a different restaurant name or retry. The owner can check the application logs.'
            trace = []
            failed = True
        finally:
            request_gate().release()
        reply = {'role': 'assistant', 'content': answer, 'trace': trace, 'failed': failed}
        save_messages(history + [user_msg, reply])
        st.rerun()
