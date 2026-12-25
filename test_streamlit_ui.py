"""UI smoke checks, using a test double for the actual MCP agent."""
import importlib.util
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

@unittest.skipUnless(importlib.util.find_spec('streamlit') is not None, 'Streamlit not installed')
class StreamlitTests(unittest.TestCase):
    def test_initial_render_and_suggestion(self):
        import streamlit as st
        from streamlit.testing.v1 import AppTest

        async def mock_reply(question, history, mode):
            return 'Test result for ' + question, [{'tool': 'get_restaurant_info', 'status': 'ok', 'elapsed_ms': 1}]

        path = Path(__file__).resolve().parent / 'streamlit_app.py'
        component_configs = []

        def component_factory(name, **config):
            component_configs.append(config)

            def render_component(key, data, on_event_change):
                return SimpleNamespace(event={
                    'id': 'test-suggestion',
                    'type': 'send',
                    'question': 'Tell me about Cinder & Coast',
                    'route': 'dining',
                    'chat': data['active'],
                })

            return render_component

        with patch.dict(os.environ, {'APP_MODE': 'demo'}), patch('agent.chat_with_trace', mock_reply):
            with patch.object(st.components.v2, 'component', component_factory):
                app = AppTest.from_file(str(path), default_timeout=15).run()
            self.assertEqual(len(app.exception), 0)
            self.assertTrue(component_configs)
            self.assertIn('Connoisseur Companion', component_configs[0]['html'])
            self.assertIn('id="suggestions"', component_configs[0]['html'])
            self.assertIn('Tell me about Cinder & Coast', component_configs[0]['js'])
            messages = app.session_state['premium_state']['chats'][0]['messages']
            self.assertEqual(messages[-1]['role'], 'assistant')
            self.assertIn('Test result', messages[-1]['content'])
            self.assertEqual(messages[-1]['trace'][0]['tool'], 'get_restaurant_info')
