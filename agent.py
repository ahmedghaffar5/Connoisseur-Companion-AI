"""MCP-backed restaurant demo and Google Gemini chat entry points."""
import json
import os
import re
from pathlib import Path

from services.mcp_service import TracedMCPClient, open_mcp_client

KEYWORDS = ('little tokyo', 'arts district', 'pasadena', 'oakland', 'san diego', 'zen', 'moody', 'romantic', 'casual', 'family', 'vegetarian', 'vegan', 'italian', 'japanese', 'mexican', 'steakhouse', 'seafood', 'cozy', 'sunny', 'quiet')
SERVER_SCRIPT = str(Path(__file__).resolve().parent / 'server.py')
TracedClient = TracedMCPClient

async def fetch(client, name, arguments):
    result = await client.call_tool(name, arguments)
    if getattr(result, 'is_error', False):
        raise RuntimeError('MCP tool returned an error')
    return json.loads(result.content[0].text)

def format_restaurant(r):
    return (f"**{r['name']}** — {r['neighborhood']}\n\n"
            f"- Cuisine: {r['cuisine']}\n"
            f"- Sample rating: {r['rating']}/5 | Price: `{r['price_range']}`\n"
            f"- Signature dish: {r['signature_dish']}\n"
            f"- Vibe: {', '.join(r['vibes'])}\n\n{r['description']}")

async def demo_reply(client, question, history=()):
    """Rule-based routing, but all restaurant results come through real MCP calls."""
    q = question.casefold()
    if re.search(r'\b(review|reviews|feedback)\b', q):
        name = re.sub(r'\b(show|me|the|a|review|reviews|feedback|for|of|about|please|what|is|give|tell)\b', ' ', question, flags=re.IGNORECASE).strip(' ?.,')
        if not name:
            for msg in reversed(history):
                if msg.get('role') == 'user':
                    name = str(msg.get('content', ''))
                    break
        result = await fetch(client, 'get_review', {'restaurant_name': name})
        if result['status'] == 'found':
            return f"**Sample review — {result['restaurant_name']}**\n\nRating: {result['rating']}/5\n\n{result['review_text']}\n\n*Fictional review for demonstration.*"
        return 'No sample review matched. Try “Review Cinder & Coast”.'
    # Match a whole name embedded in a natural-language question, or a partial name.
    result = await fetch(client, 'get_restaurant_info', {'restaurant_name': question})
    if result['status'] == 'found':
        return '\n\n---\n\n'.join(format_restaurant(r) for r in result['results'][:3])
    for keyword in KEYWORDS:
        if re.search(r'(?<!\w)' + re.escape(keyword) + r'(?!\w)', q):
            result = await fetch(client, 'recommend_by_vibe', {'vibe': keyword})
            if result['status'] == 'found':
                return '\n\n---\n\n'.join(format_restaurant(r) for r in result['structured_matches'][:3])
    return 'No matching sample restaurant. Try a restaurant name, such as Cinder & Coast, or a keyword such as moody, romantic, Japanese, or Little Tokyo.'

async def chat_with_trace(
    question,
    history,
    mode,
    route='auto',
    settings=None,
    session_id=None,
):
    from core.chat_service import answer_with_gemini
    from core.config import Settings

    settings = settings or Settings.from_sources(os.environ)
    if route == 'demo' or mode == 'demo':
        async with open_mcp_client() as client:
            traced = TracedMCPClient(client)
            answer = await demo_reply(traced, question, history)
            return answer, traced.trace
    if mode != 'gemini':
        raise ValueError('Unknown application mode')
    if route == 'general':
        return await answer_with_gemini(
            question, history, route, settings, session_id=session_id
        )
    async with open_mcp_client() as client:
        traced = TracedMCPClient(client)
        answer, trace = await answer_with_gemini(
            question,
            history,
            route,
            settings,
            session_id=session_id,
            mcp_client=traced,
        )
        return answer, trace


async def chat_with_agent(question, history, mode, route='auto'):
    answer, _ = await chat_with_trace(question, history, mode, route)
    return answer
