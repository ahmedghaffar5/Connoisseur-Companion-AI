# Connoisseur Companion

**Restaurant discovery assistant | Python · MCP · FastMCP · Gradio · IBM watsonx (optional)**

A portfolio adaptation of my IBM RAG and Agentic AI capstone chatbot. It demonstrates a read-only MCP server, dynamic tool discovery, structured retrieval and an optional IBM Granite agent that chooses and calls tools. The public demo uses real MCP calls with deterministic routing, without paid model inference. All included restaurant names, ratings and reviews are fictional examples created for this portfolio adaptation. It is not a directory of real businesses.

## Architecture

```mermaid
flowchart LR
    UI[Gradio UI] --> Host[Python MCP host]
    Host --> Router[Demo routing]
    Host --> LLM[Optional IBM Granite]
    Router --> Server[FastMCP stdio server]
    LLM --> Server
    Server --> Data[Original fictional JSON catalog]
    Server --> Resource[Culinary map resource]
```

| Tool | Function |
|---|---|
| `get_restaurant_info` | Search by restaurant name |
| `recommend_by_vibe` | Search atmosphere, cuisine or neighborhood |
| `get_review` | Retrieve a fictional sample review |
| `culinary-map://california` | Read the sample culinary map resource |

## Quick local start (Windows PowerShell)

Install Python 3.12, open this folder in VS Code and run:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe test.py
.\.venv\Scripts\python.exe app.py
```

Open http://localhost:7860. Try `Tell me about Cinder & Coast`, `Find moody restaurants` or `Review Cinder & Coast`.

On macOS/Linux use `python3.12 -m venv .venv`, then `source .venv/bin/activate`, `pip install -r requirements.txt`, `python test.py`, `python app.py`.

## Deploy to Render from GitHub (no API key required)

1. Create a repository named `connoisseur-companion-ai` at https://github.com/new. Do not initialize it with a README if using the commands below. Publish only material you have permission to share.
2. Open the extracted project folder in VS Code. In its terminal run:

   ```bash
   git init
   git add .
   git commit -m "Publish Connoisseur Companion portfolio demo"
   git branch -M main
   git remote add origin https://github.com/YOUR_USERNAME/connoisseur-companion-ai.git
   git push -u origin main
   ```

   Replace `YOUR_USERNAME`. Git may ask you to sign in or set your commit name/email.
3. Open https://dashboard.render.com/ and choose **New > Web Service**, connect GitHub and select your repo.
4. Runtime: Python. Build command: `pip install --no-compile -r requirements.txt`. Start command: `python app.py`. Choose Free if available. The included `.python-version` selects Python 3.12. The app uses Render's `PORT` variable. A `render.yaml` Blueprint is also included for optional automated configuration.
5. Deploy, open the provided `onrender.com` URL and test a restaurant lookup. Add that actual link to the README and pin this repo on your GitHub profile.

The free service can sleep after inactivity and may have memory/resource constraints. If it runs out of memory, use a larger instance or another Python host. See https://render.com/docs/free and https://render.com/docs/web-services. This ZIP is not a hosted service by itself.

## Optional: enable the actual IBM Granite LLM

The original capstone ran inside IBM Skills Network. Its lab credentials are not included and may not work outside the lab. Obtain your own IBM Cloud watsonx.ai API key, project and model access. Usage may cost money.

- Local: copy `.env.example` to `.env` and edit the values. Install `requirements-ai.txt` instead of `requirements.txt`. Restart `app.py`.
- Render: change the build command to `pip install --no-compile -r requirements-ai.txt` and add these environment variables in the service dashboard (never commit secrets).

| Variable | Value |
|---|---|
| `APP_MODE` | `watsonx` |
| `WATSONX_APIKEY` | Your private IBM Cloud API key |
| `WATSONX_PROJECT_ID` | Your project ID |
| `WATSONX_URL` | Your regional endpoint; default `https://us-south.ml.cloud.ibm.com` |
| `WATSONX_MODEL_ID` | An available tool-calling model; default `ibm/granite-4-h-small` |
| `APP_USERNAME` | A chosen demo login |
| `APP_PASSWORD` | A strong private demo password |

AI mode requires a login by default to protect paid inference. Only set `ALLOW_PUBLIC_LLM=1` if you explicitly accept the exposure and have configured provider quotas/budget limits. Queue size, input length, response length and tool-call iterations are bounded, but these are not substitutes for billing limits. For public recruiter access, the default no-key demo is safer. The AI mode does not silently fall back to fake AI responses when a model call fails.

## Tests and limitations

- `python -m unittest discover -s tests -v`: catalog and deterministic router checks (the router uses a test double for MCP).
- `python test.py`: real MCP transport, tool discovery, resource and demo retrieval smoke test after dependencies are installed.
- The reference architecture derives from the completed capstone, not the entire multi-module RAG pipeline. This portfolio app does not claim to deploy the vector index or multi-agent workflows from other labs.
- Review the generated response for grounding and check your hosting logs. LLM output may contain errors. No credentials, original course datasets, or official grading screenshots are shipped.

## Credits

Based on the IBM RAG and Agentic AI Professional Certificate capstone learning project, with AI-assisted portfolio adaptation. Not an official IBM product or restaurant guide.
