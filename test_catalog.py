import json
import unittest
from types import SimpleNamespace

import catalog
from agent import demo_reply


class CatalogTests(unittest.TestCase):
    def test_named(self):
        data = json.loads(catalog.get_restaurant_info('Tell me about Cinder & Coast'))
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['price_range'], '$$$$')
    def test_empty_and_missing(self):
        self.assertEqual(json.loads(catalog.get_restaurant_info(''))['status'], 'not_found')
        self.assertEqual(json.loads(catalog.get_restaurant_info('unknown'))['count'], 0)
        self.assertEqual(json.loads(catalog.recommend_by_vibe(''))['status'], 'not_found')
    def test_vibe(self):
        data = json.loads(catalog.recommend_by_vibe('moody'))
        self.assertEqual(len(data['structured_matches']), 2)
    def test_review(self):
        self.assertEqual(json.loads(catalog.get_review('Cinder & Coast'))['status'], 'found')
    def test_resource(self):
        self.assertIn('FICTIONAL', catalog.get_culinary_map())

class FakeClient:
    async def call_tool(self, name, args):
        return SimpleNamespace(content=[SimpleNamespace(text=getattr(catalog, name)(**args))])

class RouterTests(unittest.IsolatedAsyncioTestCase):
    async def test_routes(self):
        client = FakeClient()
        self.assertIn('$$$$', await demo_reply(client, 'Tell me about Cinder & Coast'))
        self.assertIn('Ink & Olive', await demo_reply(client, 'Find moody restaurants'))
        self.assertIn('Sample review', await demo_reply(client, 'Review Cinder & Coast'))
        self.assertIn('Paper Lantern Table', await demo_reply(client, 'Zen dining in Little Tokyo?'))
        self.assertIn('No matching', await demo_reply(client, 'unknown'))

if __name__ == '__main__':
    unittest.main()
