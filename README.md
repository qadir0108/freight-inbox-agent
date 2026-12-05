# Freight Inbox Agent

Turn freight booking emails into validated, priced bookings. An **n8n** workflow picks up the email from **Gmail**, a **Python / FastAPI** service has **Claude** read it into a structured booking, checks it against business rules, prices it from a rate card, retrieves the operations policies that apply, and drafts the reply. Clean bookings are posted to a **Slack** bookings channel; anything risky or incomplete goes to a Slack review channel with the reasons, the quote and the policies that apply.

Built for road carriers, 3PLs and freight forwarders whose bookings still arrive as free-text emails.

![Architecture](docs/architecture.png)

![n8n workflow: Gmail trigger, Python API, Slack](docs/n8n-workflow.png)

```mermaid
flowchart LR
    M["Booking email<br/>(Gmail trigger / webhook)"] --> W["n8n workflow"]
    W -- "POST /process" --> API["FastAPI service (Python)"]
    subgraph API_steps["Inside /process"]
      E["1. Extract<br/>Claude + structured outputs<br/>(offline rules fallback)"] --> V["2. Validate<br/>required fields, limits,<br/>service area, DG"]
      V --> Q["3. Quote<br/>rate card: lane, weight,<br/>service, surcharges, fuel levy"]
      Q --> P["4. Policies<br/>BM25 retrieval over<br/>operations policies"]
      P --> R["5. Reply draft"]
    end
    API --> API_steps
    API -- "decision" --> W
    W -- "auto_accept" --> T["Slack #freight-bookings<br/>(or your TMS API)"]
    W -- "needs_review" --> H["Slack #freight-review<br/>reasons, quote, policies"]
```

## Why it is built this way
- **AI only where it helps.** Claude reads messy human email. Prices, limits and decisions are plain code that you can test and audit. The model never sets a price.
- **Structured outputs, not string parsing.** `client.messages.parse()` validates Claude's answer against a Pydantic `Booking` model, and missing values stay `null` instead of being guessed.
- **Fails safe.** If the Claude call fails (rate limit, outage, refusal), the email still goes through the rule-based extractor and is flagged for review. Nothing is lost.
- **Runs without a key.** With no `ANTHROPIC_API_KEY` the service uses the offline extractor, so the demo, the tests and CI cost nothing.
- **Explainable retrieval.** Policy retrieval is BM25 over a small markdown file. It's exact, cheap and shows its scores. Swap in a vector store when the corpus grows; the interface stays the same.

## Run it

### Python only
```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q
uvicorn app.main:app --port 8000
```
On Windows PowerShell:
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1   # if blocked: Set-ExecutionPolicy -Scope Process Bypass
pip install -r requirements-dev.txt
pytest -q
uvicorn app.main:app --port 8000
```
Then:
```bash
curl -s -X POST "http://localhost:8000/process?today=2026-11-20" \
  -H "Content-Type: application/json" -d @samples/01-clean-booking.json
```
PowerShell: `curl.exe -s -X POST "http://localhost:8000/process?today=2026-11-20" -H "Content-Type: application/json" -d "@samples/01-clean-booking.json"`
API docs: http://localhost:8000/docs

### With n8n (Docker)
```bash
cp .env.example .env          # optionally add ANTHROPIC_API_KEY
docker compose up -d --build
docker compose exec n8n n8n import:workflow --input=/workflows/freight-inbox-selftest.workflow.json
docker compose exec n8n n8n execute --id=FreightInboxSelfTst --rawOutput
```
The self-test runs the whole n8n pipeline (sample email -> API -> review branch) from the command line: no account, no credentials. Expect the dangerous-goods sample to end in **Review queue** with `status: queued_for_review`.

## n8n workflows (`n8n/`)
| File | Trigger -> output | Needs |
|---|---|---|
| `freight-inbox-gmail-slack.workflow.json` | **Gmail** (unread booking emails, polled every minute) -> API -> **Slack** `#freight-bookings` (accepted) or `#freight-review` (issues, quote, policies) | Gmail OAuth2 + Slack credentials |
| `freight-inbox-webhook.workflow.json` | **Webhook** `POST /webhook/freight-inbox` -> API -> JSON response | nothing |
| `freight-inbox-selftest.workflow.json` | **Manual** (CLI) with a built-in sample email -> API -> review branch | nothing |

**Gmail + Slack setup:**
1. Open http://localhost:5678 and create your n8n owner account.
2. Import `freight-inbox-gmail-slack.workflow.json` (Workflows > Import from file, or the CLI above).
3. Add a **Gmail OAuth2** credential and a **Slack** credential (bot token with `chat:write`; invite the bot to `#freight-bookings` and `#freight-review`), and select them on the Gmail trigger and both Slack nodes.
4. Activate. Send yourself an email with "booking" in the subject: it shows up in Slack within a minute.

To try the webhook version, import `freight-inbox-webhook.workflow.json`, activate it, then:
```bash
curl -s -X POST http://localhost:5678/webhook/freight-inbox   -H "Content-Type: application/json" -d @samples/02-dangerous-goods.json
```

## Use Claude
Set `ANTHROPIC_API_KEY` (and optionally `CLAUDE_MODEL`, default `claude-opus-5-5`). `EXTRACTOR=auto` uses Claude when a key is present; `claude` or `rules` forces one engine. Each request can also pass `?extractor=rules|claude`.

## Samples (`samples/`)
| File | What it shows | Result |
|---|---|---|
| `01-clean-booking.json` | Labelled booking, Melbourne to Newcastle, 2,400 kg | `auto_accept`, quoted |
| `02-dangerous-goods.json` | Express, pounds, "tomorrow", UN 1791, no forklift | `needs_review`, quoted with DG and tailgate surcharges, DG and tailgate policies retrieved |
| `03-incomplete.json` | Free-text "2 pallets from Adelaide to Perth asap" | `needs_review` (the rules can't read it; Claude extracts what's there and the person sees what's missing) |

## API
| Method | Path | Purpose |
|---|---|---|
| `POST` | `/process` | Email in, full result out: booking, issues, quote, policies, decision, reply draft |
| `POST` | `/extract` | Extraction only |
| `GET` | `/rate-card` | The rate card in use |
| `GET` | `/health` | Status and the active extractor |

## Project layout
```
app/          FastAPI app, extractors (Claude + rules), validation, quoting, policy retrieval
data/         rate_card.json and policies.md (fictional demo carrier)
n8n/          importable n8n workflows (Gmail + Slack, webhook, self-test)
samples/      demo booking emails
tests/        pytest suite (no API calls)
```

## Adapting it
- **Your rates:** edit `data/rate_card.json` (zones by postcode range, lanes, service multipliers, surcharges, fuel levy).
- **Your rules:** `app/pipeline.py` → `validate()`.
- **Your systems:** in n8n, swap Gmail for Outlook or IMAP, and add your TMS or ERP API call next to the Slack bookings message.

All company names, rates and policies in this repository are fictional.

## License
MIT

---

## About the author

**Kamran Qadir** is a software, AI and data consultant and the founder of [Transynq](https://transynq.io), a transport management system.

- [Case study: freight booking emails to priced bookings](https://kamranqadir.com/projects/freight-inbox-agent)
- [AI integration and AI agent consulting](https://kamranqadir.com/consulting/ai-automation/ai-integration-agents)

[kamranqadir.com](https://kamranqadir.com) · [More repositories](https://qadir0108.github.io/open-source/) · [LinkedIn](https://www.linkedin.com/in/kamranqadir)
