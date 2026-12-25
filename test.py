"""Integration smoke test, no LLM/API credentials required."""
import asyncio
import json

from agent import demo_reply
from services.mcp_service import open_mcp_client


async def main():
    async with open_mcp_client() as client:
        tools = {t.name for t in await client.list_tools()}
        assert {'get_restaurant_info', 'recommend_by_vibe', 'get_review'} <= tools
        resources = await client.list_resources()
        assert any(str(r.uri) == 'culinary-map://california' for r in resources)
        result = await client.call_tool('get_restaurant_info', {'restaurant_name': 'Cinder & Coast'})
        payload = json.loads(result.content[0].text)
        assert payload['count'] == 1 and payload['results'][0]['price_range'] == '$$$$'
        for question in ['Tell me about Cinder & Coast', 'Find moody restaurants', 'Review Cinder & Coast', 'Zen dining in Little Tokyo?']:
            print(question, '\n', await demo_reply(client, question), '\n')
        print('MCP tools, resource and demo routing verified.')

if __name__ == '__main__':
    asyncio.run(main())
