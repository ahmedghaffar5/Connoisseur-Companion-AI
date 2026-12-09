"""Community Cloud UI for the existing Connoisseur Companion MCP backend."""
import asyncio
import hmac
import logging
import os
import threading

import streamlit as st
from dotenv import load_dotenv
from agent import chat_with_trace

st.set_page_config(page_title='Connoisseur Companion', page_icon='\U0001f374', layout='wide')
load_dotenv()
logger = logging.getLogger(__name__)
MODE = os.getenv('APP_MODE', 'demo').strip().lower()
MAX_INPUT = 1500
MAX_MESSAGES = 24
SUGGESTIONS = (
    'Tell me about Cinder & Coast',
    'Find moody restaurants',
    'Zen dining in Little Tokyo?',
    'Review Cinder & Coast',
)

@st.cache_resource(show_spinner=False)
def request_gate():
    # Bound subprocess and model concurrency across browser sessions.
    return threading.BoundedSemaphore(1)

async def run_agent(question, history):
    return await asyncio.wait_for(chat_with_trace(question, history, MODE), timeout=90)

def show_message(message):
    with st.chat_message(message['role']):
        st.markdown(message['content'])
        if message.get('trace'):
            with st.expander('MCP tool calls', expanded=False):
                for call in message['trace']:
                    st.code(f"{call['tool']}  |  {call['status']}  |  {call['elapsed_ms']} ms", language=None)

def require_ai_access():
    """Protect optional metered model usage; no public AI opt-in by default."""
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
    with st.form('ai_login'):
        attempt = st.text_input('Portfolio owner access', type='password')
        submitted = st.form_submit_button('Unlock AI mode')
    if submitted:
        if hmac.compare_digest(attempt.encode('utf-8'), password.encode('utf-8')):
            st.session_state.ai_authorized = True
            st.rerun()
        st.error('Access denied.')
    st.stop()

st.title('Connoisseur Companion')
st.caption('RESTAURANT DISCOVERY  /  MODEL CONTEXT PROTOCOL  /  PYTHON')
st.write('Explore a curated fictional California dining catalog by name, cuisine, atmosphere or neighborhood.')
require_ai_access()

if 'messages' not in st.session_state:
    st.session_state.messages = []

with st.sidebar:
    st.header('Connoisseur / AI lab')
    st.markdown('**Runtime mode**')
    if MODE == 'demo':
        st.success('Public demo · No API key')
        st.caption('Rule-based routing. Restaurant information is retrieved through actual MCP tool calls; no LLM inference is performed.')
    else:
        st.info('Watsonx · LLM tool calling')
        st.caption('IBM Granite or another configured model selects MCP tools.')
    st.divider()
    st.markdown('**MCP architecture**')
    st.code('Streamlit UI\n  -> Python host\n  -> MCP (stdio)\n  -> FastMCP server\n  -> Fictional JSON data', language=None)
    st.markdown('**Configured tools**')
    st.markdown('- `get_restaurant_info`\n- `recommend_by_vibe`\n- `get_review`')
    st.caption('Resource: culinary-map://california')
    st.divider()
    st.link_button('Source code on GitHub', 'https://github.com/ahmedghaffar5/Connoisseur-Companion-AI')
    st.caption('Portfolio adaptation of the IBM RAG and Agentic AI capstone. AI-assisted implementation. Not an official IBM product.')
    if st.button('Clear conversation', use_container_width=True):
        st.session_state.messages = []
        st.rerun()
    if MODE == 'watsonx' and os.getenv('ALLOW_PUBLIC_LLM') != '1':
        if st.button('Lock AI mode', use_container_width=True):
            st.session_state.ai_authorized = False
            st.session_state.messages = []
            st.rerun()

st.info('All restaurant names, ratings and reviews in this demo are fictional. Not a real dining guide.')
st.markdown('**Try an example**')
selected = None
for index, (col, question) in enumerate(zip(st.columns(4), SUGGESTIONS)):
    with col:
        if st.button(question, key=f'example_{index}', use_container_width=True):
            selected = question
st.divider()

if not st.session_state.messages:
    with st.chat_message('assistant'):
        st.markdown('Welcome! Ask me about a sample restaurant, discover a dining atmosphere, or retrieve a fictional review. Expand the tool trace after an answer to see the actual MCP calls.')

for message in st.session_state.messages:
    show_message(message)

question = st.chat_input('Ask about a fictional restaurant…', max_chars=MAX_INPUT) or selected
if question and question.strip():
    question = question.strip()[:MAX_INPUT]
    history = list(st.session_state.messages[-MAX_MESSAGES:])
    user_msg = {'role': 'user', 'content': question}
    show_message(user_msg)
    if not request_gate().acquire(blocking=False):
        st.warning('The demo is handling another request. Please try again shortly.')
    else:
        try:
            with st.spinner('Calling MCP tools…'):
                answer, trace = asyncio.run(run_agent(question, history))
                if not answer.strip():
                    raise RuntimeError('Empty response')
        except Exception as exc:
            logger.error('MCP or model request failed: %s', type(exc).__name__)
            answer = 'The MCP or model request could not be completed. Please retry. The owner can check the application logs.'
            trace = []
        finally:
            request_gate().release()
        reply = {'role': 'assistant', 'content': answer, 'trace': trace}
        st.session_state.messages = (history + [user_msg, reply])[-MAX_MESSAGES:]
        show_message(reply)
