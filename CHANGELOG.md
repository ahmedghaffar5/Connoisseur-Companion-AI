# Changelog

## Unreleased

- Replaced optional Watsonx support with a protected, general-purpose Gemini assistant and kept Offline Demo as the no-key path.
- Added allowlisted read-only MCP tool calling, per-response traces, bounded history, retries, timeouts and process-local quotas.
- Promoted live-verified Gemini 3.1 Flash Lite to primary and Gemini 3.5 Flash Lite to guarded fallback; both use per-model dashboard quotas with conservative local buffers.
- Kept Gemma models disabled after owner-reported generation errors/timeouts; documented observed live verification results.
- Added mocked tests, Python 3.11 CI, Streamlit Community Cloud setup documentation, and an opt-in live verifier with bounded 500/503 retries and selective reruns.
- Kept progress indicators; token-by-token streaming is not supported by the current one-event UI flow.
- Stabilized the responsive Streamlit chat shell, server-side password gate, conversation controls and theme switching; added UI authentication regression coverage.
- Handled Google Interactions API timeouts, connection failures and transient statuses with bounded retries, per-attempt quota reservations and sanitized chat errors; verified failed-turn recovery and no replay after MCP execution.
- Streamlit Community Cloud is the exclusive supported hosted target; deployment itself has not been performed.
