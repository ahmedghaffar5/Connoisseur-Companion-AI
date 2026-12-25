# Repository guidance

- Target Streamlit Community Cloud only; do not add alternate hosting configuration.
- Keep Offline Demo backed by the fictional, read-only MCP catalog.
- Python runtime: 3.11. Gemini 3.5 Flash Lite is the only production-enabled model; keep alternatives disabled until manually verified.
- Never print or commit credentials. Live API checks are opt-in and must not run in CI.
- Validate changes with `python -m pytest -q`, `python -m pip check`, the Ruff command in `README.md`, and `python test.py`.
- Do not commit, push, or deploy unless explicitly requested.
