"""Gradio entry point for local, Render and other Python hosting."""
import asyncio
import logging
import os
from dotenv import load_dotenv
import gradio as gr
from agent import chat_with_agent

load_dotenv()
logging.basicConfig(level=logging.INFO)
MODE = os.getenv('APP_MODE', 'demo').lower()
if MODE not in ('demo', 'watsonx'):
    raise ValueError('APP_MODE must be demo or watsonx')
if MODE == 'watsonx' and not all(os.getenv(k) for k in ('WATSONX_APIKEY', 'WATSONX_PROJECT_ID')):
    raise RuntimeError('Watsonx mode requires WATSONX_APIKEY and WATSONX_PROJECT_ID')

LABEL = ('**AI mode:** IBM Granite + MCP tool calling.' if MODE == 'watsonx' else
         '**Public demo mode:** real MCP retrieval using rule-based routing; no LLM calls or API key required.')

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
    except Exception as error:
        logging.error('Request failed: %s', type(error).__name__)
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
    if MODE == 'watsonx' and not username and os.getenv('ALLOW_PUBLIC_LLM') != '1':
        raise RuntimeError('Protect paid inference with APP_USERNAME and APP_PASSWORD. Explicit opt-in: ALLOW_PUBLIC_LLM=1.')
    demo.queue(max_size=8, default_concurrency_limit=1).launch(
        server_name=os.getenv('HOST', '0.0.0.0'),
        server_port=int(os.getenv('PORT', '7860')),
        share=False,
        auth=(username, password) if username else None,
        theme=gr.themes.Soft(),
    )

if __name__ == '__main__':
    launch()
