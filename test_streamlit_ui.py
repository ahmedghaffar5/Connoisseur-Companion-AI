"""UI smoke checks, using a test double for the actual MCP agent."""
import importlib.util
import os
import unittest
from pathlib import Path
from unittest.mock import patch

@unittest.skipUnless(importlib.util.find_spec('streamlit') is not None, 'Streamlit not installed')
class StreamlitTests(unittest.TestCase):
    def test_initial_render_and_suggestion(self):
        from streamlit.testing.v1 import AppTest
        async def mock_reply(question, history, mode):
            return 'Test result for ' + question, [{'tool': 'get_restaurant_info', 'status': 'ok', 'elapsed_ms': 1}]
        path = Path(__file__).resolve().parents[1] / 'streamlit_app.py'
        with patch.dict(os.environ, {'APP_MODE': 'demo'}), patch('agent.chat_with_trace', mock_reply):
            app = AppTest.from_file(str(path), default_timeout=15).run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(app.title[0].value, 'Connoisseur Companion')
            app.button(key='example_0').click().run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(app.session_state['messages'][-1]['role'], 'assistant')
            self.assertIn('Test result', app.session_state['messages'][-1]['content'])
