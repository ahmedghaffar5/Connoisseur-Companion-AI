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

        async def mock_reply(question, history, mode, route='auto', settings=None, session_id=None):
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
                    'route': 'demo',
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
            self.assertIn('How can I help you today?', component_configs[0]['html'])
            self.assertNotIn('Application password', component_configs[0]['html'])
            self.assertIn('Tell me about Cinder & Coast', component_configs[0]['js'])
            messages = app.session_state['premium_state']['chats'][0]['messages']
            self.assertEqual(messages[-1]['role'], 'assistant')
            self.assertIn('Test result', messages[-1]['content'])
            self.assertEqual(messages[-1]['trace'][0]['tool'], 'get_restaurant_info')

    def test_password_authentication_stays_server_side_and_is_cleared(self):
        import streamlit as st
        from streamlit.testing.v1 import AppTest

        component_data = []

        def component_factory(_name, **_config):
            def render_component(key, data, on_event_change):
                component_data.append(data)
                return SimpleNamespace(event=None)

            return render_component

        env = {
            'APP_MODE': 'gemini',
            'GEMINI_API_KEY': 'ui-test-key-only',
            'GEMINI_MODEL': 'gemini-3.1-flash-lite',
            'GEMINI_FALLBACK_MODEL': 'gemini-3.5-flash-lite',
            'APP_PASSWORD': 'ui-test-password-only',
            'ALLOW_PUBLIC_LLM': '0',
        }
        with patch.dict(os.environ, env), patch.object(
            st.components.v2, 'component', component_factory
        ):
            app = AppTest.from_file(
                str(Path(__file__).resolve().parent / 'streamlit_app.py'),
                default_timeout=15,
            ).run()

            self.assertEqual(len(app.exception), 0)
            self.assertEqual(len(app.sidebar.text_input), 1)
            self.assertIn('**Unlock live AI**', [item.value for item in app.sidebar.markdown])
            self.assertFalse(component_data[-1]['liveEnabled'])
            self.assertNotIn('GEMINI_API_KEY', component_data[-1])
            self.assertNotIn('APP_PASSWORD', component_data[-1])

            app.sidebar.text_input[0].set_value('incorrect-test-password')
            app.sidebar.form_submit_button[0].click().run()
            self.assertTrue(app.session_state['cc_login_error'])
            self.assertEqual(app.session_state['cc_password_input'], '')
            self.assertFalse(component_data[-1]['liveEnabled'])

            app.sidebar.text_input[0].set_value('ui-test-password-only')
            app.sidebar.form_submit_button[0].click().run()
            self.assertTrue(app.session_state['premium_authorized'])
            self.assertEqual(app.session_state['cc_password_input'], '')
            self.assertTrue(component_data[-1]['liveEnabled'])
