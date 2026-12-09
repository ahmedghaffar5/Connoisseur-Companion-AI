# Connoisseur Companion AI

**Restaurant discovery assistant | Streamlit · Python · MCP · FastMCP · IBM watsonx (optional)**

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/Streamlit-Community%20Cloud-FF4B4B)](https://streamlit.io/cloud)
[![MCP](https://img.shields.io/badge/MCP-stdio-2F855A)](https://modelcontextprotocol.io/)

A portfolio adaptation of the IBM RAG and Agentic AI capstone chatbot. This edition keeps the Python host, FastMCP server and fictional restaurant catalog, and introduces a Streamlit chat UI with per-response tool-call traces. The public demo uses real MCP calls with deterministic routing, without paid model inference. Optional IBM Granite integration enables LLM-driven tool selection. All included restaurant names, ratings and reviews are fictional portfolio examples, not a real business directory.

## Live demo

Deploy with the instructions below, then add your actual `https://...streamlit.app` URL to the repository's About > Website field and here in the README. A live link is not bundled because deployment must happen in your own account.

## Architecture

```mermaid
flowchart LR
    UI[Streamlit chat UI] --> Host[Python MCP host]
    Host --> Router[Deterministic demo routing]
    Host --> LLM[Optional IBM Granite]
    Router --> Server[FastMCP stdio server]
    LLM --> Server
    Server --> Data[Fictional JSON catalog]
    Server --> Resource[Culinary map resource]
    Server --> Host
    Host --> UI
```

| Tool | Function |
|---|---|
| `get_restaurant_info` | Search by restaurant name |
| `recommend_by_vibe` | Search atmosphere, cuisine or neighborhood |
| `get_review` | Retrieve a fictional sample review |
| `culinary-map://california` | Read the sample culinary map resource |

The UI does not generate fake tool results. Every demo answer uses an MCP client connected to the server over stdio. Expand **MCP tool calls** to see the tools called, protocol success/error status and elapsed time. Each request starts its own MCP session and closes it when done. History is session-local and bounded; server-wide concurrency is limited to one request.

## Deploy free on Streamlit Community Cloud

1. Extract the ZIP and upload the **contents** of the `connoisseur-companion-ai` folder to your existing [GitHub repository](https://github.com/ahmedghaffar5/Connoisseur-Companion-AI). Use Add file > Upload files in the browser, including `data/`, `.streamlit/`, and the updated `requirements.txt`. Commit to `main`, replacing same-named files. Do not upload the ZIP, virtual environments, or secret files. If the browser omits hidden files, the app still runs without the optional theme; you can create `.streamlit/config.toml` manually from the included file.
2. Sign in at [share.streamlit.io](https://share.streamlit.io/) with GitHub and authorize repository access.
3. Create app > Yup, I have an app. Use these settings:

   | Field | Value |
   |---|---|
   | Repository | `ahmedghaffar5/Connoisseur-Companion-AI` |
   | Branch | `main` |
   | Main file path | `streamlit_app.py` |
   | App URL | `connoisseur-companion-ai` (if available) |
   | Advanced settings: Python version | `3.12` |
   | Secrets | Empty for demo mode |

4. Deploy. Streamlit installs `requirements.txt` automatically. Use **Manage app** for logs if a build or runtime error occurs. Test a named lookup, vibe search and review; expand the tool traces. Add the actual public URL to GitHub.

Streamlit describes Community Cloud as free. Normal signup uses a GitHub account, not a credit card. The service has resource limits and can hibernate after 12 hours without traffic; visitors can wake it. See [deployment docs](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) and [app management docs](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app).

## Quick local start (Windows PowerShell)

Python 3.12 is recommended; Python 3.11 is also supported by the selected dependencies subject to pip resolution. Open the folder in VS Code and run:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe test.py
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

If only Python 3.11 is installed, replace `py -3.12` with `py -3.11`. On Linux/macOS, use `python3.12 -m venv .venv`, `source .venv/bin/activate`, then `python -m pip install -r requirements.txt`, `python test.py`, and `python -m streamlit run streamlit_app.py`. Open the local address printed by Streamlit (normally http://localhost:8501).

### Sample questions

- Tell me about Cinder & Coast
- Find moody restaurants
- Zen dining in Little Tokyo?
- Review Cinder & Coast

## Optional: actual IBM Granite LLM mode

Demo mode is the default and free of model API calls. The capstone's IBM Skills Network credentials are not included; obtain your own IBM Cloud watsonx.ai API key, project and model access. Model usage may cost money. Keep paid inference private or enforce provider quotas.

For local AI mode: install `requirements-ai.txt` instead of `requirements.txt` and copy `.env.example` to `.env`. Set the values described below. For Streamlit Cloud AI mode, copy the three additional model dependency lines from `requirements-ai.txt` into the root `requirements.txt` (do not copy its `-r requirements.txt` line), commit the change, and set the following root-level TOML entries in the app's **Settings > Secrets**. Streamlit exposes root-level secrets as environment variables; the app reads them without printing them.

```toml
APP_MODE = "watsonx"
WATSONX_APIKEY = "YOUR_PRIVATE_KEY"
WATSONX_PROJECT_ID = "YOUR_PROJECT_ID"
WATSONX_URL = "https://us-south.ml.cloud.ibm.com"
WATSONX_MODEL_ID = "ibm/granite-4-h-small"
APP_PASSWORD = "YOUR_STRONG_PRIVATE_PASSWORD"
```

Use a supported tool-calling model in your IBM account. The Streamlit interface requires a password by default in AI mode. This simple session-based gate is suitable for a personal demonstration, not a production identity or rate-limiting system. Only set `ALLOW_PUBLIC_LLM = "1"` when you intentionally accept public model usage and have provider billing/usage controls. Never commit `.env` or `.streamlit/secrets.toml`. The app does not silently substitute demo responses if AI mode fails.

## Tests and verification

- `python -m unittest discover -s tests -v`: catalog, deterministic router and trace wrapper unit tests. Router tests use a test double; these tests are not a real MCP transport check.
- `python test.py`: real MCP transport, tool discovery, resource and demo smoke test. Requires installed dependencies.
- `python -m unittest discover -s tests -p test_streamlit_ui.py -v` (or test discovery above): Streamlit AppTest initial render and example-button test with a mocked agent; requires Streamlit.
- See `VERIFICATION.txt` for checks performed when packaging. Actual cloud deployment and real MCP/Watsonx operation must be tested in your environment.

## Project structure

```
streamlit_app.py       # Streamlit entrypoint
agent.py               # MCP host, deterministic router, optional LLM, trace wrapper
server.py              # FastMCP read-only server
catalog.py             # JSON catalog tools
data/                  # Original fictional samples
tests/                 # Unit/UI tests
test.py                # Actual MCP transport smoke test
.streamlit/config.toml # Optional UI theme
requirements.txt       # Streamlit demo dependencies
requirements-ai.txt    # Optional model integration
app.py                 # Retained original Gradio UI (optional)
requirements-gradio.txt# Optional Gradio dependency set
render.yaml            # Optional alternative hosting configuration
```

For the original Gradio UI locally, install `requirements-gradio.txt` and run `python app.py`. It is not the Streamlit Cloud entrypoint.

## Scope and credits

This portfolio app demonstrates MCP retrieval and tool calling, not the entire multi-module RAG pipeline. It does not deploy the capstone's vector index or other multi-agent workflows. Sample data is fictional. LLM output may contain errors. Based on the IBM RAG and Agentic AI Professional Certificate capstone learning project, with AI-assisted portfolio adaptation. Not an official IBM product.
