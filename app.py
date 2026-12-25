"""Legacy local-only Gradio entry point for the offline restaurant demo."""
import asyncio
import logging
import os

import gradio as gr
from dotenv import load_dotenv

from agent import chat_with_agent

load_dotenv()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
MODE = os.getenv('APP_MODE', 'demo').lower()
if MODE != 'demo':
    raise ValueError('The legacy Gradio entry point supports APP_MODE=demo only; use Streamlit for Gemini.')

LABEL = '**Offline Demo:** real MCP retrieval using rule-based routing; no LLM calls or API key required.'

async def handle_chat(message, history):
    history = list(history or [])
    message = (message or '').strip()
    if not message:
        yield history
        return
    if len(message) > 1500:
        yield history + [{'role': 'user', 'content': message[:1500]}, {'role': 'assistant', 'content': 'Please keep your question under 1,500 characters.'}]
        return
    pending = history + [{'role': 'user', 'content': message}, {'role': 'assistant', 'content': 'Searching the sample catalog...'}]
    yield pending
    try:
        answer = await asyncio.wait_for(chat_with_agent(message, history, MODE), timeout=100)
    except (OSError, RuntimeError, TimeoutError, ValueError) as error:
        logger.error('Request failed: %s', type(error).__name__)
        answer = 'The request could not be completed. Please retry or contact the demo owner.'
    yield history + [{'role': 'user', 'content': message}, {'role': 'assistant', 'content': answer}]

with gr.Blocks(title='Connoisseur Companion') as demo:
    gr.Markdown('# Connoisseur Companion\nExplore restaurants by name, cuisine or atmosphere.\n\n' + LABEL + '\n\n*All restaurants, ratings and reviews in this portfolio dataset are fictional.*')
    chatbot = gr.Chatbot(height=420, label='Restaurant companion')
    with gr.Row():
        message = gr.Textbox(label='Ask about restaurants', placeholder='e.g. Tell me about Cinder & Coast', scale=5)
        send = gr.Button('Send', variant='primary', scale=1)
    with gr.Row():
        suggestions = [(gr.Button('Find moody restaurants'), 'Find moody restaurants'),
                       (gr.Button('Tell me about Cinder & Coast'), 'Tell me about Cinder & Coast'),
                       (gr.Button('Zen dining in Little Tokyo?'), 'Zen dining in Little Tokyo?')]
    clear = gr.Button('Clear conversation', size='sm')
    for event in (message.submit, send.click):
        event(handle_chat, [message, chatbot], [chatbot], concurrency_limit=1).then(lambda: '', None, message)
    for button, question in suggestions:
        button.click(handle_chat, [gr.State(question), chatbot], chatbot, concurrency_limit=1)
    clear.click(lambda: ([], ''), None, [chatbot, message], queue=False)

def launch():
    username, password = os.getenv('APP_USERNAME'), os.getenv('APP_PASSWORD')
    if bool(username) != bool(password):
        raise RuntimeError('Set both APP_USERNAME and APP_PASSWORD, or neither.')
    demo.queue(max_size=8, default_concurrency_limit=1).launch(
        server_name=os.getenv('HOST', '0.0.0.0'),
        server_port=int(os.getenv('PORT', '7860')),
        share=False,
        auth=(username, password) if username else None,
        theme=gr.themes.Soft(),
    )

if __name__ == '__main__':
    launch()
