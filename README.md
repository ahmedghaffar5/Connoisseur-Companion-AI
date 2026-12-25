# Connoisseur Companion AI

**General-purpose Gemini assistant with read-only restaurant discovery tools**

[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/Streamlit-Community%20Cloud-FF4B4B)](https://streamlit.io/cloud)
[![MCP](https://img.shields.io/badge/MCP-stdio-2F855A)](https://modelcontextprotocol.io/)

Connoisseur Companion AI combines a general-purpose Google Gemini assistant with an optional fictional restaurant catalog accessed through read-only MCP tools. The app also includes an offline mode that needs no model key and retrieves all restaurant results from the local MCP server. Restaurant names, ratings and reviews are fictional portfolio samples, not a real business directory.

## Features

- **Auto AI:** general-purpose answers with restaurant tools available when relevant.
- **General AI:** writing, coding, explanations, summaries and other general requests, with no MCP tools attached.
- **Dining AI:** fictional restaurant lookup, atmosphere search and sample reviews through MCP.
- **Offline Demo:** deterministic routing to the same MCP catalog, without model API calls.
- Per-response MCP activity traces, bounded conversation history and tool-call limits.
- Optional password-protected live AI access; live access is disabled unless credentials and an access policy are configured.
- Responsive chat workspace with a server-side password gate, session-only conversation controls and light/dark themes.

Gemini requests use the Google Gen AI Interactions API with `store=False`. Model output is untrusted and may be inaccurate; the assistant has no web browsing or code execution. `gemini-3.1-flash-lite` is the primary model; the verified `gemini-3.5-flash-lite` is its fallback. The owner reports all three live checks passing for each model: general generation (1,592/1,767 ms), contextual follow-up (1,285/4,887 ms), and restaurant MCP calling (2,442/5,333 ms), respectively. The Gemma 4 26B general-generation check returned `InternalServerError` while contextual follow-up passed; Gemma 4 31B returned `InternalServerError` for general generation and `APITimeoutError` for contextual follow-up. Gemma MCP checks were not reported; both Gemma models remain disabled.

Both enabled Gemini models use the supplied dashboard limits of 15 RPM, 250,000 TPM, and 500 RPD, with local safety limits of 12 RPM, 225,000 TPM, and 450 RPD. These limits are enforced per model. Fallback is permitted only when the primary fails before returning any successful interaction; after an interaction or MCP tool execution begins, the service never replays the turn on another model. The 1,024-token default output cap remains configurable up to 4,096. History is trimmed using a conservative text-length token estimate, not the provider tokenizer. Quotas are process-local, reset on restart, and are not shared across Cloud replicas or a substitute for provider billing limits.

The chat UI shows progress while a response is being generated, then renders the completed answer. Token-by-token streaming is not implemented: the current custom Streamlit component processes a turn as one backend event, and streaming was not added because it would require changing that interaction architecture.

Google's free-tier terms may permit prompts and responses to be used to improve its products and to be reviewed. **Do not submit sensitive, confidential, or personal information.** Review the current provider terms, model availability, pricing and quota settings before enabling live access.

## Deploy on Streamlit Community Cloud

Streamlit Community Cloud is the only supported hosted deployment target in this repository. No deployment is performed by these instructions.

1. Push the repository to GitHub and open [share.streamlit.io](https://share.streamlit.io/).
2. Create an app using the repository, the branch you want to deploy, and `streamlit_app.py` as the main file.
3. Select Python 3.11 if prompted. Streamlit installs the pinned dependencies in `requirements.txt`.
4. Leave Secrets empty to run Offline Demo. To enable Gemini, add the following root-level settings in **Manage app > Settings > Secrets**:

   ```toml
   APP_MODE = "gemini"
   GEMINI_API_KEY = "YOUR_PRIVATE_API_KEY"
   GEMINI_MODEL = "gemini-3.1-flash-lite"
   GEMINI_FALLBACK_MODEL = "gemini-3.5-flash-lite"
   APP_PASSWORD = "YOUR_STRONG_PRIVATE_PASSWORD"
   ALLOW_PUBLIC_LLM = "0"
   ```

   `APP_PASSWORD` protects live AI with a simple session gate. For intentionally public access, omit the password and set `ALLOW_PUBLIC_LLM = "1"` instead; this is not recommended for an unmetered public app. Configure provider-side budgets and limits before allowing public access. Never commit `.env` or `.streamlit/secrets.toml`.

5. Test the deployed app using a general question and the fictional restaurant suggestions. Check Streamlit app logs if startup or requests fail.

Streamlit Community Cloud has resource and availability limits. The app's in-process concurrency and quota controls are not distributed across replicas and reset on restart.

## Local setup (Windows PowerShell)

Python 3.11 is required by the pinned Google Gen AI SDK.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check --select E4,E7,E9,F,I agent.py app.py streamlit_app.py test.py verify_live.py core providers services tests test_streamlit_ui.py test_trace.py
.\.venv\Scripts\python.exe test.py
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

For Linux or macOS, create a Python 3.11 virtual environment, install `requirements-dev.txt`, then use `python -m pytest -q`, `python -m pip check`, `python test.py`, and `python -m streamlit run streamlit_app.py`.

### Configuration

Copy `.env.example` to `.env` for local settings. Environment variables take precedence over Streamlit Secrets and `.env` values. The default is `APP_MODE=demo`. To use live Gemini locally, set `APP_MODE=gemini`, `GEMINI_MODEL=gemini-3.1-flash-lite`, `GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite`, and preserve your existing `GEMINI_API_KEY`. Set a strong, private `APP_PASSWORD`; leave `ALLOW_PUBLIC_LLM=0`. Without an application password, live AI remains locked. In PowerShell, edit only these non-secret entries in `.env`, keep the API key unchanged, and launch with `.\.venv\Scripts\python.exe -m streamlit run .\streamlit_app.py`. Enter the configured password in the app to unlock AI.

Optional bounded controls include `MAX_HISTORY_MESSAGES`, `MAX_CONTEXT_TOKENS`, `MAX_TOOL_ROUNDS`, `MAX_CONCURRENT_REQUESTS`, `AI_TIMEOUT_SECONDS`, and `AI_MAX_RETRIES`. Invalid values fail startup instead of silently falling back.

## MCP tools

| Tool | Purpose |
|---|---|
| `get_restaurant_info` | Search the sample restaurant catalog |
| `recommend_by_vibe` | Search sample restaurants by atmosphere, cuisine or neighborhood |
| `get_review` | Retrieve a fictional sample review |
| `culinary-map://california` | Read the sample culinary map resource |

Gemini tool requests are allowlisted and argument-validated before execution. Restaurant records and reviews are retrieved from the local MCP server; the model is instructed not to invent catalog results. Expand **MCP activity** beneath an answer to see the tool and protocol status. A successful protocol call does not imply that a matching restaurant was found.

## Tests and verification

- `python -m pytest -q`: mocked provider, quota, configuration, MCP validation and Streamlit UI tests.
- `python test.py`: local stdio MCP transport, tool discovery, resource and offline-demo smoke test. No model key is required.
- `python -m pip check`: installed dependency consistency.
- GitHub Actions runs tests, lint, dependency checks and the local MCP smoke test on Python 3.11.

Automated tests use mocked Gemini responses. The owner supplied successful live checks for both Gemini models listed above; these results do not validate account-wide quota aggregation or a Cloud deployment. Streamlit Community Cloud is the exclusive deployment target; no other hosted platforms are supported or configured here.

### Optional manual live verification

`verify_live.py` is opt-in; tests exercise its request cap and retry behavior with mocks, and live API checks are never run by tests or CI. Before running it, confirm the Google project has billing disabled and is eligible for free-tier access; the script cannot inspect or change billing. It makes at most 20 API attempts, retries HTTP 500/503 at most twice with backoff, disables SDK retries and automatic continuations, and does not use grounding. The owner-reported Gemini 3.1 and 3.5 verification results are documented above. Gemma results were mixed and both remain disabled.

```powershell
.\.venv\Scripts\python.exe .\verify_live.py --confirm-free-tier-only
```

To resume the restaurant tool check only:

```powershell
.\.venv\Scripts\python.exe .\verify_live.py --confirm-free-tier-only --only gemini-3.5-flash-lite:restaurant_mcp_function_call
```

For an optional model, repeat `--only MODEL:CHECK` for `general_generation`, `contextual_follow_up`, and `restaurant_mcp_function_call`. The script reports each selected check independently and reads `GEMINI_API_KEY` from the process environment or `.env` without printing it.

## Project structure

```text
streamlit_app.py       # Streamlit entry point and custom chat interface
agent.py               # Offline routing and Gemini/MCP orchestration entry points
core/                  # Configuration, routing, prompt, quota and chat logic
providers/              # Google Gen AI SDK adapter
services/               # Allowlisted MCP tool calls and traces
server.py               # Read-only FastMCP server
catalog.py              # Fictional catalog tools
tests/                  # Focused automated tests
test.py                 # Local MCP smoke test
verify_live.py          # Explicitly opt-in local Gemini verification
requirements.txt        # Streamlit Cloud runtime dependencies
requirements-dev.txt    # Runtime plus test and lint tools
app.py                  # Legacy local-only Gradio Offline Demo
```

This portfolio project adapts concepts from an IBM RAG and Agentic AI capstone learning project. It is not an official IBM or Google product.
