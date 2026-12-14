# Invoice Agent Workflow: AI that processes supplier invoices, with a human in control

> Accounts-payable teams key in every invoice by hand, check it against the PO, chase approvals by email, then re-type it into the ERP. This multi-agent workflow **reads the invoice, checks it against the vendor master and purchase order, auto-approves the safe ones, sends the rest to an approver inbox, and posts the result to the ERP**, with a full audit trail.

[Live demo](#) · [90-second video](#) · [Blog post](#)  ← *add your links after deploying*

## Results

From `python -m scripts.demo` on the four sample invoices, plus the test suite:

| Sample | What the agents found | Route | Outcome |
|---|---|---|---|
| `01-small-clean.txt` (PHP 17,920) | All checks passed | Auto-approve | Posted to ERP, no human time |
| `02-large-needs-approval.txt` (PHP 191,520) | Clean, but above the PHP 50,000 limit | Human review | Waits in inbox until approved |
| `03-math-error.txt` (PHP 23,520) | Line 2: 2 × 4,000 ≠ 9,000 | Human review | Approver sees the exact error |
| `04-unknown-vendor.txt` (PHP 50,400) | Vendor not in master, no PO, 1-day terms | Reject | Rejected with reasons, nothing paid |

| Quality signal | Value |
|---|---|
| Automated tests | 14 passing (rules, every graph route, resume after restart, duplicate detection, API) |
| Duplicate invoices paid | 0 (second submission is rejected) |
| Pending approvals after a server restart | Kept (SQLite checkpoints) |

**Make it client-ready:** run 30–50 real-looking invoices (varied layouts, scanned PDFs) with `LLM_PROVIDER=azure`, then report extraction accuracy per field, % auto-approved, and minutes saved per invoice.

## Architecture

```mermaid
flowchart TD
    A[Invoice in<br/>upload / email / API] --> B[Intake<br/>normalize + hash]
    B --> C[Extraction agent<br/>LLM structured output]
    C --> D[Validation agent<br/>vendor master, PO match,<br/>math, VAT, duplicates]
    D --> E{Supervisor<br/>routing policy}
    E -- clean and under limit --> F[Auto-approve]
    E -- warnings or over limit --> G[Human review<br/>interrupt + inbox]
    E -- hard errors --> H[Reject]
    G -- approve --> I[Post to ERP]
    G -- reject --> H
    F --> I
    I --> J[(ERP)]
    H --> J
    C & D & G & I -.-> K[(Checkpoints +<br/>audit trail)]
```

- **Extraction agent**: an LLM (Azure OpenAI / Microsoft Foundry) returns a typed `Invoice` via structured output. Invoice text is treated as untrusted data.
- **Validation agent**: deterministic rules in code (vendor master, 3-way-match-style PO checks, line/subtotal/total math, 12% VAT, duplicates, payment terms). Rules are exact, explainable and testable; no prompt can talk its way past them.
- **Supervisor**: a clear policy decides the route: any *error* → reject; no *warnings* and ≤ PHP 50,000 → auto-approve; otherwise → human.
- **Human-in-the-loop**: LangGraph `interrupt()` pauses the run; state is checkpointed to SQLite, so approvals can come hours later, even after a restart.
- **ERP agent**: writes approved or rejected invoices (idempotent per workflow). The demo ERP is SQLite; swap `app/erp.py` for your real system.

## Key features

- LangGraph state machine with conditional routing and durable checkpoints
- Approval inbox UI (`/`) and REST API
- Append-only audit trail on every workflow (who, what, when)
- Duplicate-payment protection
- Graceful failure: if extraction fails, the invoice goes to a human instead of crashing
- Runs fully offline with a rule-based extractor, so tests and CI need no API key
- Keyless Azure auth (Entra ID / managed identity) supported

## Tech stack

Python 3.11+, LangGraph, LangChain OpenAI (Azure OpenAI / Microsoft Foundry), FastAPI, Pydantic, SQLite (demo ERP + checkpoints), Docker, GitHub Actions.

## Quick start

```bash
pip install -e ".[dev]"
cp .env.example .env                 # LLM_PROVIDER=fake works with no API key
python -m scripts.demo               # run all sample invoices from the terminal
uvicorn app.main:app --reload        # then open http://localhost:8000 for the approval inbox
```

**Docker:** `docker build -t invoice-agent . && docker run -p 8000:8000 --env-file .env -v $PWD/data:/app/data invoice-agent`

**Use Azure OpenAI / Microsoft Foundry:** set `LLM_PROVIDER=azure`, `AZURE_OPENAI_ENDPOINT` and `CHAT_MODEL` (your deployment name). Leave the key empty to use `az login` or a managed identity. The LLM extractor handles any invoice layout; the rule extractor only parses the sample format.

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/invoices` | Multipart `file` (.txt/.pdf) or form field `text`; runs the workflow |
| GET | `/invoices/{workflow_id}` | Current state, issues, route, audit trail |
| GET | `/approvals` | Invoices waiting for a human, with the review summary |
| POST | `/approvals/{workflow_id}` | `{"decision": "approve" \| "reject", "approver": "Ana", "comment": "..."}` |
| GET | `/erp/invoices` | What was posted to the ERP |
| GET | `/` | Approval inbox UI |

## Tests

```bash
pytest -q
```

Covers each validation rule, every route through the graph, approve and reject after an interrupt, resuming with a fresh graph instance (restart), duplicate rejection, extraction failure, and the full API.

## Design decisions

- **Rules in code, judgment by people, reading by the LLM.** The LLM does what it is best at (reading messy documents); money decisions stay deterministic or human.
- **Interrupt + checkpoint over polling queues.** LangGraph pauses exactly where approval is needed and resumes with the approver's decision; no custom state tables.
- **Errors vs warnings.** Errors (unknown vendor, duplicate, wrong PO vendor) are never payable, so they reject automatically; warnings (math, PO overrun) need human judgment.
- **Idempotent ERP writes** keyed on the workflow id, so retries never double-post.

## Roadmap

- [ ] Email intake (Microsoft Graph / Outlook) and Teams approval cards (Power Automate)
- [ ] Azure AI Document Intelligence for scanned invoices; per-field confidence scores
- [ ] Extraction eval set with field-level accuracy in CI
- [ ] PostgreSQL checkpointer and a real ERP connector (Dynamics 365 Business Central, NetSuite, QuickBooks, Odoo)
- [ ] Approval limits by role (PHP 50k manager, PHP 500k finance head)

## Work with me

I automate document-heavy workflows (invoices, claims, onboarding, purchase requests) with AI agents that keep humans in control. **[Contact me](#)**: add your portfolio, LinkedIn or email.

## License

MIT
