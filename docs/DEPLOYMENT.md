# Deployment guide

Three ways to run the app outside your laptop. All of them use the same code;
only where the API key lives changes.

| Option | Cost | Best for | History and templates survive restarts? |
|---|---|---|---|
| Streamlit Community Cloud | Free | Public demo with the synthetic samples | No (see note) |
| Docker (any host or VM) | Depends on host | Private/internal use | Yes, with a volume |
| Plain Python on a server | Depends on host | Simple internal server | Yes |

Before any public deployment, remember the project rule: **demo only with the
synthetic sample files**, never with real personal or company data.

---

## 1. Put the project on GitHub

```bash
cd AI-excel-data-cleaning-assistant
git init
git add .
git commit -m "AI Excel Data Cleaning Assistant v1.0.0"
git branch -M main
# create an empty repository on github.com first (no README), then:
git remote add origin https://github.com/Kajal-ctrl6/AI-excel-data-cleaning-assistant.git
git push -u origin main
```

Check before pushing: `git status` must **not** list `.env`,
`.streamlit/secrets.toml` or `data/history.db`. `.gitignore` already excludes
them. If a key was ever committed, revoke it at platform.openai.com and create
a new one: deleting the file afterwards does not remove it from git history.

The included GitHub Actions workflow (`.github/workflows/tests.yml`) runs the
full test suite on every push and pull request. It needs no secrets.

## 2. Streamlit Community Cloud (free public demo)

1. Sign in at [share.streamlit.io](https://share.streamlit.io) with GitHub.
2. Click **Create app**, then **Yup, I have an app**.
3. Repository: `Kajal-ctrl6/AI-excel-data-cleaning-assistant`, branch `main`,
   main file path `app.py`.
4. Open **Advanced settings**:
   * **Python version:** choose **3.13** (the version the project is developed
     and tested on; Community Cloud defaults to 3.12).
   * **Secrets:** paste TOML like this (leave out the key to run fully offline):

     ```toml
     OPENAI_API_KEY = "sk-..."
     OPENAI_MODEL = "gpt-6-luna"
     AI_REDACT_PERSONAL_DATA = "true"
     ```
5. Click **Deploy**. The first build installs `requirements.txt` and takes a
   few minutes.

How the key reaches the code: `app.py` copies top-level Streamlit secrets into
environment variables before `config/settings.py` is read, so the same
settings work locally (`.env`) and in the cloud (secrets). Real environment
variables are never overwritten.

**Important for a public demo**

* Anyone with the link can use your OpenAI key, and you pay for their usage.
  For a public demo either leave the key out (the app runs on its offline rule
  engine) or set `LLM_PROVIDER = "offline"` in secrets, and set a monthly
  spending limit in your OpenAI account if you do add a key.
* The container's disk is not permanent, so cleaning history and saved
  templates disappear when the app restarts or goes to sleep. Users can still
  download templates as `.json` and upload them again. For a public demo you
  may prefer `HISTORY_ENABLED = "false"`, so visitors never see each other's
  run history (it holds only file names and counts, but it is shared by
  everyone using the same app).
* `.streamlit/config.toml` sets the upload limit to 50 MB. Very large files
  can exceed the free tier's memory; keep the demo to the sample-sized files.

## 3. Docker (private or internal hosting)

```bash
docker build -t excel-cleaning-assistant .
docker run --rm -p 8501:8501 \
  -e OPENAI_API_KEY=sk-... \
  -v eca-data:/app/data \
  excel-cleaning-assistant
```

Open http://localhost:8501. The named volume `eca-data` keeps
`history.db` (run history and templates) across restarts; the sample files are
part of the image. Leave out `-e OPENAI_API_KEY` for offline mode. Any host
that runs a container (Render, Railway, Fly.io, Azure Container Apps, Cloud
Run, a VM) can run this image; give it the key as a secret environment
variable in that platform's settings, never in the image.

The image runs as a non-root user and has a health check on
`/_stcore/health`.

## 4. Plain Python on a server

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then edit .env
streamlit run app.py --server.address 0.0.0.0 --server.port 8501 --server.headless true
```

Put it behind a reverse proxy with HTTPS (nginx, Caddy) and some form of
login if the data is not public. The app itself has no user accounts.

## Configuration reference

All settings are environment variables (or Streamlit secrets in the cloud).

| Variable | Default | Meaning |
|---|---|---|
| `OPENAI_API_KEY` | empty | Enables the AI. Without it the offline rule engine is used. |
| `OPENAI_MODEL` | `gpt-6-luna` | Any model your OpenAI account can use with structured outputs. |
| `LLM_PROVIDER` | `openai` | `offline` forces the rule engine even if a key is set. |
| `AI_REDACT_PERSONAL_DATA` | `true` | Send names/emails to the AI as shapes (`Aaaa Aaa`) instead of real values. |
| `OPENAI_TIMEOUT_SECONDS` | `90` | Per-request timeout. |
| `MAX_FILE_SIZE_MB` | `50` | Upload limit enforced by the app. Keep `server.maxUploadSize` in `.streamlit/config.toml` in step. |
| `HISTORY_ENABLED` | `true` | Record run history (metadata only). |
| `HISTORY_DB_PATH` | `data/history.db` | Where history and saved templates are stored. |

## Checklist before sharing a deployed link

- [ ] Only synthetic sample data is used in the demo.
- [ ] No key in the repository (`git log -p | grep sk-` finds nothing).
- [ ] Key absent, `LLM_PROVIDER=offline`, or an OpenAI spending limit is set.
- [ ] The GitHub Actions badge in the README is green.
- [ ] You uploaded each sample file and downloaded the cleaned workbook once.
