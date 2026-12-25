import unittest
from types import SimpleNamespace

import catalog
from agent import TracedClient, demo_reply


class FakeClient:
    async def call_tool(self, name, arguments):
        return SimpleNamespace(content=[SimpleNamespace(text=getattr(catalog, name)(**arguments))], is_error=False)

class TraceTests(unittest.IsolatedAsyncioTestCase):
    async def test_actual_calls_recorded(self):
        client = TracedClient(FakeClient())
        answer = await demo_reply(client, 'Find moody restaurants')
        self.assertIn('Ink & Olive', answer)
        self.assertEqual([call['tool'] for call in client.trace], ['get_restaurant_info', 'recommend_by_vibe'])
        self.assertTrue(all(call['status'] == 'ok' and call['elapsed_ms'] >= 0 for call in client.trace))

    async def test_error_trace(self):
        class Broken:
            async def call_tool(self, name, arguments):
                raise RuntimeError('test failure')
        client = TracedClient(Broken())
        with self.assertRaises(RuntimeError):
            await client.call_tool('get_review', {'restaurant_name': 'Cinder & Coast'})
        self.assertEqual(client.trace[0]['status'], 'error')
