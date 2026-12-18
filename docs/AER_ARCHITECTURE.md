# Automated Execution Reporting (AER) — Repository Audit & Architecture Design

> **Phase 1 Deliverable** — Strict source-code audit and architecture specification.
> No application code, database migrations, workflow DAGs, dependencies, or frontend components were modified in this phase.

---

## 1. Existing Architecture Findings

All findings below are derived from direct inspection of the SMBFlow codebase. Each subsection separates **Verified Implementation Details** from **Observed Gaps / Discrepancies**.

### 1.1 Execution & Orchestration Core
* **Verified (`core/orchestrator.py`)**:
  * `WorkflowOrchestrator` is a stateless per-run orchestrator whose state lives in PostgreSQL via `StateManager`.
  * Entry methods: `run_workflow()` (fresh run from node 0), `resume_workflow()` (loads `_suspension` envelope from DB and resumes at `resume_from_node`), `fork_workflow()` (replays from `resume_from_node` using reconstructed context).
  * All three methods delegate to the shared execution loop `_run_segment()`.
  * `AGENT_MAP` registers 16 agent classes (`research_agent`, `reasoning_agent`, `drafting_agent`, `verification_agent`, `execution_agent`, `memory_agent`, `consensus_agent`, `customer_outreach_agent`, `customer_support_agent`, `marketing_outreach_agent`, `summarizer_agent`, `humanizer_agent`, `recommendation_agent`, `comparison_agent`, `hr_agent`, `operations_agent`), plus lazy-loaded `discovery_agent`.
  * Secret scrubbing (`_redact_secrets`) and size capping (`_prepare_output_for_persistence` at 512 KB, `_prune_context_for_storage` at 200 KB) run inside `core/orchestrator.py` before writing node outputs (`AgentRunRecord.output_data`) or `WorkflowInstance.context`.
* **Verified (`api/main.py`)**:
  * Standard DAG runs are launched in FastAPI `BackgroundTasks` via `_execute_workflow_background()`, `_resume_workflow_background()`, and `_fork_workflow_background()`.
  * Process-local maps `_active_orchestrators` and `_ws_connections` exist only for live pause/stop signaling and local WebSocket delivery.
  * `_write_evidence_summary()` asynchronously writes a JSON summary file (`{safe_workflow}_{run_id[:8]}_{ts}.json`) to `EPI_EVIDENCE_DIR` (`./evidence`) on non-suspended completion in all three background runners.
* **Observed Gaps / Discrepancies**:
  * **Dual `WorkflowInstance` ORM classes**: Both `core/state_manager.py` (line 81) and `db/models/core.py` (line 72) define a `WorkflowInstance` class targeting `workflow_instances`. `core/state_manager.py` maps `tenant_id = Column("organization_id", ...)` and `trigger_signal = Column("trigger_payload", ...)` plus `agent_runs = Column(JSONB)`, whereas `db/models/core.py` maps `organization_id` and `trigger_payload` directly.
  * **Dedicated vertical routers bypass `WorkflowOrchestrator`**:
    * `api/routers/meeting_intelligence.py` writes `WorkflowInstance` directly (e.g., lines 779, 6032, 7613) with custom statuses like `"capture_completed"` or `"completed"` and a display string `"Meeting Intelligence & Follow-up"` as `workflow_name` in `/google-meet/run` (line 7616).
    * `api/routers/product_launch.py` writes `WorkflowInstance` directly (lines 277, 436) in `"pending"` or `"escalated"` status for campaign drafts and HITL post approvals.
    * `api/routers/industry_workflows.py` (`/football-agent/execute`, `/legal-injury/process-claim`, `/meeting-intelligence/process-session`) invokes `LLMRouter` and creates `ApprovalItem` rows, **but does not create `WorkflowInstance` rows**.
    * `api/routers/admin_qa.py` (`/workflows/{workflow_key}/test-run`) persists `WorkflowTestRun` records rather than `WorkflowInstance` records.

### 1.2 State Persistence & Database Models
* **Verified (`core/state_manager.py`, `db/models/core.py`, `db/migrations/001_core.sql`, `db/init.sql`)**:
  * `WorkflowStatus` enum (`core/state_manager.py:28-36`): `pending`, `running`, `paused`, `escalated`, `pending_a2a`, `completed`, `failed`, `stopped`.
  * `AgentRunRecord` (`agent_run_records` table) stores normalized per-node results: `instance_id`, `node_id`, `agent_capability` (aliased as `agent_type` in `state_manager.py`), `status`, `cost_usd`, `tokens_in`, `tokens_out`, `model_used`, `confidence`, `duration_ms`, `error`, `tools_used`, `output_data` (JSONB), `completed_at`.
  * `WorkflowInstance.agent_runs` (JSONB) holds a denormalized last-10-node summary trimmed by a DB trigger (`db/init.sql:576`).
  * `WorkflowInstance.outcome` (JSONB) stores final run summary metrics (`nodes_completed`, `total_tokens_in/out`, `total_cost_usd`, `situation_summary`, `actions_summary`, `verification_summary`, `_epi_steps`, etc.).
  * `EvidenceRecord` (`evidence_records` table) exists in `db/models/core.py:130` and `001_core.sql:118` (`organization_id`, `instance_id`, `evidence_json_path`, `checksum`).
  * `AuditEvent` (`audit_events` table) logs `organization_id`, `actor_id`, `action`, `entity_type`, `entity_id`, `metadata`.
* **Observed Gap — Missing Initiator Columns**:
  * `db/init.sql:89` declared `triggered_by UUID REFERENCES users(id)`, **but** `db/migrations/001_core.sql:60-76`, `core/state_manager.py:81`, and `db/models/core.py:72` do **not** define `triggered_by` or `initiated_by_email` columns on `workflow_instances`.
  * Currently, `api/crud.py:create_workflow_instance()` stores `"triggered_by": triggered_by` only inside `WorkflowInstance.context` JSONB (line 294). See Section 3 for why this is fragile across suspensions.

### 1.3 EPI & LLM Router
* **Verified (`epi/epi_manager.py`)**:
  * `EPIManager.record_workflow(workflow_name, tenant_id)` wraps `_run_segment()` in `epi_recorder.record(...)`, attaching `EPICallback` to `litellm.callbacks`.
  * Produces `.epi` artifacts in `EPI_EVIDENCE_DIR` (`./evidence`, filename `{workflow_name}_{tenant_id[:8]}_{timestamp}.epi`) and runs `epi verify`.
  * Note: `EPIManager` currently keys `_artifacts` by `workflow_name` (`self._artifacts[workflow_name]`), not `run_id`, and does not store `run_id` in the `.epi` filename itself (unlike `_write_evidence_summary`, which embeds `run_id[:8]`).
* **Verified (`core/llm_router.py`)**:
  * Multi-provider LiteLLM router with 4-level Budget Governor (`0`=Max Accuracy, `1`=Balanced, `2`=Aggressive, `3`=Budget First), `AgentSecurityFirewall` pre-call check, Redis semantic caching, and `get_live_stats()` token/cost tracking.

### 1.4 Email Queue, Transactional Mailer & Connectors
* **Verified (`api/mailer.py`)**:
  * Uses Python stdlib `smtplib` + `email.message.EmailMessage` (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS`).
  * Currently implements only `send_password_reset_email(to_email, reset_url)` synchronously (blocking I/O) with plain-text body, no attachments, and no retry logic.
  * Explicit architectural comment in `api/mailer.py:15-18`: platform/system transactional email is intentionally separated from tenant business outreach (`GmailConnector`).
* **Verified (`core/state_manager.py:330`, `api/main.py:3533`, `integrations/connectors.py:548`)**:
  * `EmailQueue` (`email_queue` table) + `/api/v1/tenants/{tenant_id}/email-queue` holds **tenant-facing outbound email drafts** (`pending` -> `approved` -> `rejected` -> `sent`) produced by agents (e.g., CSM outreach, inbox triage) for HITL review.
  * `GmailConnector.send_email()` sends via Google Gmail REST API (`POST .../users/me/messages/send`) using `MIMEText` (plain text only, no attachment support currently) and tenant OAuth credentials.

### 1.5 Redis & Background Worker Infrastructure
* **Verified (`docker-compose.yml`, `requirements.txt`, `core/redis_cache.py`, `core/redis_pubsub.py`)**:
  * Redis 7 (`redis:7-alpine`) is running for two purposes only:
    1. `RedisCache` (`core/redis_cache.py`): JSON key-value cache and `incr()` rate limiter with in-memory fallback.
    2. `RedisPubSub` (`core/redis_pubsub.py`): Topic-based Pub/Sub (`opsgrid:events:admin`, `opsgrid:events:tenant:{tid}`, `opsgrid:events:run:{run_id}`) relaying real-time events to WebSocket clients.
  * **No distributed job worker** (no Celery, RQ, ARQ, or Dramatiq) exists in `requirements.txt` or `docker-compose.yml`. All async background work currently uses FastAPI `BackgroundTasks` or `asyncio.create_task` (as in `core/event_detector.py`).
  * `tenacity` is already installed in `requirements.txt`.

### 1.6 Document / File Storage & Document Generation
* **Verified**:
  * Local filesystem only: `uploads/audio/` (audio files in `meeting_intelligence.py`), `./evidence/` (`.epi` and JSON evidence summaries), `./evidence/generated_videos/` (`docker-compose.yml`).
  * No object storage client (`boto3`, `supabase.storage`) is used anywhere in `api/` or `core/`.
  * No PDF or DOCX libraries (`reportlab`, `weasyprint`, `fpdf2`, `python-docx`) are currently listed in `requirements.txt`.

### 1.7 Frontend Routing, Sidebar & Workflow Catalog
* **Verified (`frontend/src/App.jsx`, `frontend/src/components/shell/Sidebar.jsx`)**:
  * `App.jsx` routes workspace owners (`/copilot`, `/dashboard`, `/escalations`, `/workflows`, `/workflows/run/:runId`, `/workflow-library`, `/integrations`, `/budget`, `/evidence`, `/settings/general`, `/medical/cases`) and platform admins (`/admin/*`, `/workflows/builder`).
  * `UniversalWorkflowRunner.jsx` renders live execution pipelines, step timelines, and specialized views (`MeetingIntelligenceWorkspace`, `EmailInboxTriageView`, `ProductLaunchDeliverablesView`).
  * `EvidencePage.jsx` displays evidence artifacts from `GET /api/v1/evidence` and `/api/v1/evidence/{filename}/content`.
* **Verified (`core/workflow_manifest.py`, `core/workflow_catalog_sync.py`, `workflows/dags/*.json`)**:
  * `workflows/dags/` currently contains **56 JSON DAG files** (despite the docstring in `workflow_manifest.py` referencing 53).
  * `workflow_catalog_sync.py` classifies workflows as `scope = 'GLOBAL' | 'INDUSTRY'`, filters deprecated/duplicate keys (`demo_workflow`, `demo_meeting_summery`, `email_summerizor_demo`, `workflow_for_summerizing_the_emails`, `demo`, `demo_counsil_connect`), syncs into `workflow_catalog`, and provisions `PlanWorkflowEntitlement` entries.
  * Discrepancy noted on disk: `workflows/dags/product_launch_sprint.json` currently contains an AI-synthesized 6-node onboarding DAG (`Customer Onboarding Workflow With Email`), while `workflow_manifest.py` and `api/routers/product_launch.py` implement the canonical Product Launch Campaign Sprint.

---

## 2. Workflow Execution Paths & Lifecycle

SMBFlow does **not** route every workflow through a single engine or lifecycle. AER must account for five distinct execution paths observed in the codebase, rather than assuming every execution creates a `WorkflowInstance` or follows the same terminal transitions.

### 2.1 Five Execution Paths in SMBFlow

| Execution Path | Code Location | Creates `WorkflowInstance`? | Lifecycle & Terminal Behavior |
| :--- | :--- | :--- | :--- |
| **1. Standard DAG Execution** | `api/main.py` + `core/orchestrator.py` | **Yes** (`crud.create_workflow_instance`) | Full `WorkflowStatus` state machine (`pending` → `running` → `paused`/`escalated`/`pending_a2a` → `completed`/`failed`/`stopped`). |
| **2. Meeting Intelligence Custom Execution** | `api/routers/meeting_intelligence.py` | **Partial / Custom** | Multi-endpoint pipeline (`/capture`, `/process-conversation`, `/google-meet/run`, `/summarize`, `/ingest`). Uses custom statuses such as `"capture_completed"` on Node 1 capture, and `/google-meet/run` inserts `"completed"` synchronously with display title `"Meeting Intelligence & Follow-up"` as `workflow_name`. |
| **3. Product Launch Custom Execution** | `api/routers/product_launch.py` | **Yes (Stateful HITL)** | `/draft` creates `"pending"` instance; `/create-campaign` creates `"escalated"` instance with per-post/per-visual `ApprovalItem` records and calendar/YouTube scheduling endpoints—no `WorkflowOrchestrator` loop. |
| **4. Industry Workflow Endpoints** | `api/routers/industry_workflows.py` | **No** | `/football-agent/execute`, `/legal-injury/process-claim`, and `/meeting-intelligence/process-session` invoke `LLMRouter` synchronously, stage an `ApprovalItem`, and return JSON directly without creating a `WorkflowInstance`. |
| **5. Workflow QA / Test Executions** | `api/routers/admin_qa.py` & `api/routers/admin.py` | **No** (`WorkflowTestRun`) | `/workflows/{workflow_key}/test-run` runs `unit`, `integration`, or `real_provider` QA suites and persists `WorkflowTestRun` records; must **not** trigger production user AER emails by default. |

### 2.2 Standard DAG Lifecycle (`WorkflowOrchestrator`)

```text
Initiation (API / Webhook / EventDetector / Fork)
   │
   ▼  create_workflow_instance() -> status = "pending"
Background Runner (_execute_workflow_background / _resume_ / _fork_)
   │
   ▼  update_workflow_status(..., "running")
WorkflowOrchestrator._run_segment()
   ├── Admin Stop Flag ──────────────────────► status = "stopped"
   ├── Admin Pause Flag ──► status = "paused" (waits in-memory asyncio.Event) ──► resumes "running" (or "escalated" on budget exceed)
   ├── Edge Condition False ─────────────────► node skipped in context
   ├── A2A Request (if a2a_enabled) ─────────► suspend_workflow() -> status = "pending_a2a" (exits loop)
   ├── Escalation (output.escalate) ─────────► suspend_workflow() -> status = "escalated" (exits loop)
   ├── Node Failure + 3x Reflexion Fail ─────► status = "failed"
   ├── Unhandled Exception ──────────────────► status = "failed"
   └── All Nodes Finished ───────────────────► status = "completed"
   │
   ▼  Returns {status, outcome, llm_stats} to Background Runner
Background Runner Post-Processing
   ├── If final_status not in ("escalated", "pending_a2a"):
   │      update_workflow_status(db, run_id, final_status, outcome=...)
   │      cost reconciliation (in _execute_workflow_background)
   │      _write_evidence_summary(...)
   ├── record_usage(...)
   └── broadcast_event("workflow_<final_status>", ...)
```

### Detailed Lifecycle Mechanics
1. **Execution Start**:
   * `POST /api/v1/workflows/trigger` (`api/main.py:1912`) validates auth & entitlements, calls `crud.create_workflow_instance()` (status `pending`), and schedules `_execute_workflow_background()` in FastAPI `BackgroundTasks`.
   * Autonomous triggers: `EmailEventDetector.poll_and_dispatch()` (`core/event_detector.py:90`), `POST /api/v1/webhooks/{tenant_id}` (`api/main.py:4609`), and `POST /internal/startup-demo` (`api/main.py:1200`).
2. **Node Execution & Outputs**:
   * Each node runs `agent.receive(agent_input)`, writes `AgentRunRecord` via `StateManager.write_agent_run_record()`, updates `WorkflowInstance.agent_runs` and token/cost totals via `crud.update_workflow_status()` (using `SELECT ... FOR UPDATE` row locking), and assigns `accumulated_context[node_id] = output.output_data`.
3. **Completion, Failure & Stop Persistence**:
   * When `_run_segment()` completes normally, `workflow_status = WorkflowStatus.COMPLETED`, `StateManager.update_context()` saves pruned `accumulated_context`, and `_run_segment()` returns `outcome` to the background runner, which persists `status`, `outcome`, and `completed_at` via `crud.update_workflow_status()`.
   * On failure (unhandled exception, `AI_PROVIDER_UNAVAILABLE`, `INPUT_CONTEXT_MISSING`, or 3 failed Reflexion retries), `workflow_status = WorkflowStatus.FAILED` (or `err_db` catch block in `_execute_workflow_background` sets `"failed"`).
   * On admin stop (`POST /api/v1/workflows/{run_id}/stop`), `api/main.py:2687` immediately writes `status = "stopped"` in DB AND calls `orch.signal_stop(run_id)`. At the next node boundary, `_run_segment()` detects `should_stop(run_id)` and breaks with `WorkflowStatus.STOPPED`.
4. **Pause & Resume (In-Memory)**:
   * `POST /api/v1/workflows/{run_id}/pause` calls `orch.signal_pause(run_id)` (clears `asyncio.Event`) and sets DB `status = "paused"`. The coroutine stays alive waiting on `await self._pause_events[run_id].wait()`. `POST /api/v1/workflows/{run_id}/resume` sets the event and updates DB `status = "running"`.
5. **Escalation & A2A Suspension (Event-Driven DB Suspension)**:
   * On `output.escalate` or `a2a_request`, `_run_segment()` calls `StateManager.suspend_workflow()`, storing `_suspension: {resume_from_node, ...}` inside `WorkflowInstance.context` and transitioning DB status to `escalated` or `pending_a2a`, then **exits the coroutine**.
   * When resolved via `POST /api/v1/escalations/{id}/decide` or `POST /api/v1/a2a/{id}/decide`, `BackgroundTasks` launches `_resume_workflow_background()`, which calls `WorkflowOrchestrator.resume_workflow()` from `resume_from_node`.
6. **Workflow Forking (Time-Travel)**:
   * `POST /api/v1/workflows/{run_id}/fork` creates a **brand-new** `WorkflowInstance` (`new_run_id`) with `_forked_from` and `_fork_node` in `trigger_signal`, and schedules `_fork_workflow_background()` which loads `orig_inst.context` (restoring `_fork_research_full`) and executes from `from_node_id`.
7. **Duplicate Completion Event Analysis**:
   * **Yes, duplicate completion events are currently possible in three ways**:
     1. `_run_segment()` broadcasts `"workflow_completed"` (`core/orchestrator.py:1432`) AND `_execute_workflow_background()` broadcasts `"workflow_completed"` (`api/main.py:5112`).
     2. `stop_workflow()` writes `status="stopped"` immediately (`api/main.py:2687`), and `_execute_workflow_background()` subsequently calls `crud.update_workflow_status(db, run_id, "stopped", ...)` when the loop exits (`api/main.py:5063`).
     3. Concurrent calls to `decide_escalation()` or `decide_a2a()` before status transitions out of `escalated`/`pending_a2a` could enqueue duplicate `_resume_workflow_background()` tasks.

---

## 3. Recommended Integration Points & User Identity Resolution

### 3.1 Safest Integration Point & Durable Outbox Trigger
**Recommendation**: Trigger AER by **atomically enqueuing a durable PostgreSQL reporting outbox job (`report_jobs` + `execution_reports`) at the terminal state boundary**, rather than executing report rendering/delivery solely inside FastAPI `BackgroundTasks` or subscribing to Redis Pub/Sub events.

* **Why a PostgreSQL Outbox Instead of `BackgroundTasks` / Redis Pub/Sub Alone**:
  * SMBFlow has no Celery/RQ/ARQ worker process (`requirements.txt`, `docker-compose.yml`). FastAPI `BackgroundTasks` is process-local and lost on crash, deploy, or restart; Redis Pub/Sub is fire-and-forget and drops messages if subscribers are offline.
  * Recording the report claim + pending job inside PostgreSQL guarantees durability and crash recovery. In-process async wake-up (or an optional Redis signal) provides low-latency execution, while a startup/periodic DB sweeper using `SELECT ... FOR UPDATE SKIP LOCKED` recovers any unfinished jobs after restarts.
* **Why Not Inside `WorkflowOrchestrator._run_segment()`?**
  * Keeps core agent orchestration decoupled from document rendering, storage, and SMTP I/O.
  * Captures unhandled exceptions caught in `api/main.py` outer `try/except` blocks (e.g., `api/main.py:5118`, `5229`, `5335`) and runs **after** final cost reconciliation (`api/main.py:5068-5084`) and `crud.update_workflow_status()` commit.
* **Handling Dedicated Workflow Routers**:
  * **Meeting Intelligence (`meeting_intelligence.py`)**: Do **not** trigger AER on intermediate `"capture_completed"` steps; enqueue only when the end-to-end run reaches a terminal outcome (e.g., `/google-meet/run` completion or final pipeline step completion) and normalize `workflow_name` to canonical key `meeting_intelligence_followup`.
  * **Product Launch (`product_launch.py`)**: Campaign creation intentionally stops in `"escalated"` awaiting post/visual approvals; trigger AER only when the campaign reaches a defined terminal completion/closure transition (or explicit report request), not on `"pending"` draft saves.
  * **Industry Workflow Endpoints (`industry_workflows.py`)**: Because these currently do not persist a `WorkflowInstance`, Phase 5 integration must either persist an execution record (`WorkflowInstance` or lightweight execution envelope) before enqueuing AER, or explicitly scope Phase 5 onboarding for these synchronous endpoints.
  * **QA / Test Runs (`admin_qa.py`, `admin.py`)**: Excluded from automatic AER email delivery to prevent QA test noise from emailing users.
* **Idempotency Guarantee**:
  * Enforce uniqueness in PostgreSQL via `UNIQUE (instance_id, report_cycle)` on `execution_reports` (`INSERT ... ON CONFLICT DO NOTHING`), guaranteeing that duplicate `stop_workflow` / `_execute_workflow_background` completions or double-resumes never generate or email duplicate reports.

### 3.2 User Identity, Initiation Categories & Email Delivery Rules
* **Current Auth Mapping (`api/auth.py` & `api/deps/auth.py`)**:
  * Every authenticated API request resolves `TokenData(user_id, email, role, organization_id, tenant_id, full_name)` via `decode_token()` (verifying Supabase JWKS ES256/RS256, HS256 `SECRET_KEY`/`SUPABASE_JWT_SECRET`, or online `/auth/v1/user`) plus `_resolve_org_context(user_id, email)` against `organization_users`.
* **Verified Gap in Email Trustworthiness**:
  * `api/auth.py` lines `335`, `439`, and `461` synthesize a fallback `email = f"{user_id}@smbflow.com"` if a JWT/user payload lacks an `email` field.
  * `core/orchestrator.py:run_workflow()` creates a fresh `accumulated_context` without `triggered_by`, and `StateManager.suspend_workflow()` overwrites `WorkflowInstance.context` with `{**accumulated_context, "_suspension": ...}`, **erasing `context["triggered_by"]` on suspended-and-resumed runs**.
* **Four Distinct Initiator Identity Cases**:
  1. **Authenticated Human Initiator** (`initiation_source = "manual_ui"` or dedicated user endpoint):
     * Capture `TokenData.user_id` and verified email at trigger time into dedicated `workflow_instances` columns (`initiated_by_user_id`, `initiated_by_email`).
     * Validate that the email exists on the authenticated user record (`organization_users` / `users` / confirmed Supabase user) and is **not** a synthetic `*@smbflow.com` fallback. Eligible for automatic AER email delivery.
  2. **Autonomous / System-Triggered Execution** (`initiation_source` in `"webhook"`, `"event_detector"`, `"startup_demo"`, `"scheduled"`):
     * `initiated_by_user_id = NULL`, `initiated_by_email = NULL`.
     * Generate and store the execution report in the organization's report archive, but **do not** send automatic user email (unless an explicit opt-in org-level admin notification policy is later configured).
  3. **Fork Initiator** (`initiation_source = "fork"` via `POST /api/v1/workflows/{run_id}/fork`):
     * Creates a **new** `WorkflowInstance` (`new_run_id`) with `parent_instance_id = run_id`.
     * Captures the **forking user's** verified `user_id` and `email` as `initiated_by_user_id` / `initiated_by_email` (never silently emailing the original parent run's initiator).
  4. **Unverified or Unavailable Email Identity**:
     * If `initiated_by_email` is `NULL`, malformed, belongs to a synthetic fallback (`f"{user_id}@smbflow.com"` not backed by a real DB/Supabase user), or is unconfirmed in Supabase Auth: still generate and store the report for in-app download, **never** send an email, and record `delivery_status = "skipped"` with reason `"unverified_or_unavailable_email"`.
* **Zero Trust for Agent / Workflow Inputs**:
  * Never resolve AER recipients from `trigger_signal`, `accumulated_context`, `EmailQueue`, or any `AgentOutput`.

---

## 4. Proposed Reporting Architecture (AER Subsystem)

Aligning with existing `core/` and `api/` module conventions, introduce a dedicated `core/reporting/` package:

```text
core/reporting/
├── __init__.py
├── service.py          # ReportService — orchestration, idempotency, policy checks, audit/EPI hooks
├── registry.py         # ReportRegistry — maps workflow_key -> specialized template vs generic fallback
├── builder.py          # ReportBuilder — normalizes WorkflowInstance + AgentRunRecords + Context into ReportData
├── renderers/
│   ├── __init__.py
│   ├── base.py         # BaseRenderer interface
│   ├── html_renderer.py
│   ├── pdf_renderer.py
│   ├── docx_renderer.py
│   └── txt_renderer.py
├── templates/
│   ├── __init__.py
│   ├── base_template.py        # GenericReportTemplate (universal fallback for all 56+ & dynamic DAGs)
│   ├── meeting_intelligence.py # Dedicated layout: summary, commitments (Ours vs Contact), actions, draft
│   ├── product_launch.py       # Dedicated layout: brief, channel copy, visual prompts, schedule status
│   ├── email_summarizer.py     # Dedicated layout: triage stats, urgent threads, drafted replies
│   ├── football_agent_os.py    # Dedicated layout: player profile, club tactical matches, dossier/pitch
│   ├── legal_personal_injury.py# Dedicated layout: chronology, itemized damages, demand summary
│   └── vertical_templates.py   # Structured templates for SaaS, Finance, Healthcare/MedTourism, Real Estate, Retail
├── storage.py          # ReportStorage — tenant-scoped encrypted/access-controlled file persistence
└── delivery.py         # ReportDelivery — async SMTP delivery with attachments, retries, and delivery log
```

### Component Responsibilities & Format Policy
1. **`ReportService` (`service.py`)**:
   * Entry points: `enqueue_report_job(db, instance_id, terminal_status, ...)` (transactional DB outbox insert) and `process_job(job_id)` / `recover_pending_jobs()` (durable worker loop).
   * Evaluates **Lifecycle Reporting Policy** (Section 6).
   * Atomically claims report generation via DB constraints (`UNIQUE(instance_id, report_cycle)` + `SELECT ... FOR UPDATE SKIP LOCKED` on `report_jobs`), preventing duplicates across retries or concurrent workers.
   * Coordinates `ReportBuilder` -> `ReportRegistry` -> Format Renderers -> `ReportStorage` -> `ReportDelivery`.
   * Records `AuditEvent` and links existing `.epi` artifact paths without modifying `EPIManager`.
2. **`ReportRegistry` (`registry.py`)**:
   * Maps canonical `workflow_key` (normalized through `core/workflow_manifest.py` alias resolution plus display-name normalization) to a `ReportTemplate` class.
   * Any unknown, newly created (`WorkflowBuilder`), or AI-synthesized (`workflow_ai_generator.py`) workflow automatically resolves to `GenericReportTemplate` without requiring code changes.
3. **`ReportBuilder` (`builder.py`)**:
   * Loads `WorkflowInstance`, normalized `AgentRunRecord` rows (not just the truncated 10-item `agent_runs` JSONB), `WorkflowCatalog` metadata, `Escalation` / `ApprovalItem` decisions, and `EvidenceRecord` / `.epi` path.
   * Runs `_redact_secrets()` across all extracted fields before building the canonical `ReportContext` DTO.
   * Computes run metrics: duration, total tokens in/out, cost USD, per-node status, confidence scores, verification/prosecutor verdicts, and degraded-node warnings.
4. **Renderers (`renderers/`) & Selective Format Policy**:
   * Avoid generating every format unnecessarily for every execution. Default generation follows this tiered policy:
     * **PDF** (`pdf_renderer.py`): **Primary downloadable report** — generated by default for every eligible terminal execution.
     * **HTML** (`html_renderer.py`): **Email content and browser preview** — generated by default (inline-styled safe HTML for email body and in-app preview).
     * **DOCX** (`docx_renderer.py`): **Optional** — generated automatically only when configured by workflow template policy or organization preference, or generated lazily on demand when a user requests `?format=docx`.
     * **TXT** (`txt_renderer.py`): **Lightweight fallback** — plain-text email alternative part and guaranteed fallback artifact if rich PDF/DOCX rendering fails.
5. **`ReportStorage` (`storage.py`)**:
   * Stores artifacts under an isolated root (`AER_STORAGE_DIR`, default `./reports/{organization_id}/{instance_id}/{report_id}/report.{pdf,html,txt,docx}`), computes SHA-256 checksums per stored file, and strictly enforces path-traversal prevention (`Path.resolve().is_relative_to(...)`).
   * **Integrity Clarification**: Recorded SHA-256 checksums verify file integrity against stored database metadata (detecting corruption or post-storage modification), **but do not independently establish cryptographic provenance or tamper-proof origin**. Tamper-evident execution provenance continues to rely exclusively on the existing unchanged EPI system (`epi/epi_manager.py`).
   * Designed behind a `StorageBackend` interface so local disk in dev can swap cleanly to Supabase Storage / S3 in production without changing `ReportService`.
6. **`ReportDelivery` (`delivery.py`)**:
   * Reuses `api/mailer.py` SMTP configuration (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS`), extending transactional mail capability (without touching `EmailQueue` or `GmailConnector`) to support `MIMEMultipart` with HTML body, TXT fallback, and primary PDF attachment (plus optional DOCX only when generated/configured), dispatched off the event loop via `asyncio.to_thread()` and tracked via the durable PostgreSQL job/outbox retry state.

---

## 5. Data Flow Diagram

```text
┌───────────────────────────┐
│ User Triggers Workflow    │ (JWT validated in api/auth.py / api/deps/auth.py)
│ POST /workflows/trigger   │ Captures verified user_id, email, organization_id
└─────────────┬─────────────┘
              ▼
┌───────────────────────────┐
│ WorkflowInstance Created  │ Persists initiated_by_user_id, initiated_by_email,
│                           │ initiation_source (nullable for autonomous runs)
└─────────────┬─────────────┘
              ▼
┌───────────────────────────┐
│ Execution Engine          │ Standard DAG Orchestrator OR Dedicated Router
│                           │ Runs nodes -> writes AgentRunRecords & EPI artifact
└─────────────┬─────────────┘
              ▼  Terminal transition committed (completed | failed | stopped)
┌───────────────────────────┐
│ Durable Outbox Enqueue    │ Atomic INSERT into execution_reports + report_jobs
│ (PostgreSQL Transaction)  │ (Idempotent UNIQUE(instance_id, report_cycle);
│                           │  skipped for paused | escalated | pending_a2a)
└─────────────┬─────────────┘
              ▼  Async wake-up (or startup/periodic DB sweeper via SKIP LOCKED)
┌───────────────────────────┐
│ ReportBuilder + Registry  │ Queries WorkflowInstance + AgentRunRecords + Approvals
│ + Secret Redaction        │ Selects Workflow Template or GenericReportTemplate
└─────────────┬─────────────┘
              ▼
┌───────────────────────────┐
│ Selective Renderers       │ Default: PDF (primary) + HTML (email/preview) + TXT
│                           │ Optional: DOCX (only if configured/requested)
└─────────────┬─────────────┘
              ▼
┌───────────────────────────┐
│ ReportStorage             │ Saves under ./reports/{org_id}/{instance_id}/ + SHA-256
└─────────────┬─────────────┘
              ▼
┌───────────────────────────┐
│ ReportDelivery (SMTP)     │ Sends HTML+TXT+PDF to verified initiated_by_email
│ (Outbox Backoff Retries)  │ Skips unverified/synthetic/autonomous runs honestly
└─────────────┬─────────────┘
              ▼
┌───────────────────────────┐
│ Audit & Realtime UI       │ Writes AuditEvent; optional Redis Pub/Sub "report_ready"
└───────────────────────────┘
```

---

## 6. Lifecycle Reporting Policy & Edge Cases

| Workflow Status | Generate Report? | Email Initiator? | Report Type & Behavior |
| :--- | :--- | :--- | :--- |
| **`completed`** | **Yes** | **Yes** (if verified user email) | **Final Execution Report** with full node outputs, deliverables, cost/tokens, approvals, and EPI reference. |
| **`failed`** | **Yes** | **Yes** | **Failure Report** with failed node ID, classified error, Reflexion attempts, partial outputs from prior succeeded nodes, and cost incurred. |
| **`stopped`** | **Yes** | **Yes** | **Partial Execution Report** noting admin/user termination, node stopped at, and outputs from completed nodes so far. |
| **`paused`** | **No** | **No** | Temporary in-memory suspension; execution is expected to resume. |
| **`escalated`** | **No** | **No** | Suspended awaiting HITL decision (`Escalation` / `ApprovalItem`). Final report triggers only after decision resumes and reaches a terminal state. |
| **`pending_a2a`** | **No** | **No** | Suspended awaiting A2A permission. Final report triggers only after resume reaches a terminal state. |

### Edge-Case Rules
* **Resumed Workflows (`escalated` / `pending_a2a` -> `completed` / `failed` / `stopped`)**: Because no report is generated during suspension, when `_resume_workflow_background()` reaches a terminal state, `ReportService` generates a single comprehensive report covering **all** `AgentRunRecord` steps across the initial and resumed segments (including escalation/A2A decision metadata).
* **Duplicate Events / Stop Race Condition**: If `stop_workflow()` sets `stopped` and `_execute_workflow_background()` also reaches `stopped`, the DB unique constraint on `execution_reports` (`UNIQUE(instance_id, report_cycle)` where `report_cycle` increments only on explicit admin re-run/retry, defaulting to `1`) ensures only the first terminal claim builds and emails the report. Note: for `stop_workflow()`, if the background loop is still exiting, delay `ReportService` trigger until `_execute_workflow_background()` finishes its `finally` / status update (or have `stop_workflow()` defer to the active orchestrator when present in `_active_orchestrators`, triggering directly only if no active orchestrator exists in-process).
* **Retries (Node-Level Reflexion vs Run-Level)**: Node-level Reflexion retries (`MAX_REFLEXION = 3` inside `_run_segment()`) happen before terminal status and do **not** trigger intermediate reports.
* **Forked Executions (`fork_workflow`)**: A fork creates a **new** `WorkflowInstance` (`new_run_id`) with its own `initiated_by_user_id` (the user who triggered the fork) and `parent_instance_id`. It produces its own report for `new_run_id`, annotated with `"Forked from run <parent_id> at node <from_node>"`, including reconstructed upstream context and newly executed nodes.

---

## 7. Database Design Proposal

Introduce a new migration (in Phase 2) adding initiator tracking on `workflow_instances` and two normalized AER tables:

### 7.1 Additive Columns on `workflow_instances`
* `initiated_by_user_id UUID NULL` — Verified user ID from JWT (`TokenData.user_id`), independent of `context` JSONB pruning/overwrites.
* `initiated_by_email VARCHAR(255) NULL` — Verified initiator email snapshot at trigger time.
* `initiation_source VARCHAR(50) NOT NULL DEFAULT 'manual_ui'` — `manual_ui | fork | webhook | event_detector | startup_demo | cli`.

### 7.2 New Table: `execution_reports`
| Column | Type | Notes |
| :--- | :--- | :--- |
| `id` | `UUID PK` | Primary key |
| `organization_id` | `UUID NOT NULL FK -> organizations(id) ON DELETE CASCADE` | Tenant isolation + RLS policy |
| `instance_id` | `UUID NOT NULL FK -> workflow_instances(id) ON DELETE CASCADE` | Run reference |
| `workflow_key` | `VARCHAR(255) NOT NULL` | Canonical key |
| `report_cycle` | `INTEGER NOT NULL DEFAULT 1` | Increments only on explicit regeneration |
| `terminal_status` | `VARCHAR(50) NOT NULL` | `completed \| failed \| stopped` |
| `report_kind` | `VARCHAR(50) NOT NULL` | `final \| failure \| partial` |
| `template_used` | `VARCHAR(100) NOT NULL` | e.g., `meeting_intelligence` or `generic` |
| `initiated_by_user_id` | `UUID NULL` | Owning user for user-level access checks |
| `recipient_email` | `VARCHAR(255) NULL` | Verified email used for delivery |
| `generation_status` | `VARCHAR(50) NOT NULL DEFAULT 'pending'` | `pending \| generating \| ready \| failed` |
| `delivery_status` | `VARCHAR(50) NOT NULL DEFAULT 'pending'` | `pending \| queued \| sent \| skipped \| failed` |
| `delivery_attempts` | `INTEGER NOT NULL DEFAULT 0` | Retry counter |
| `last_error` | `TEXT NULL` | Sanitized error detail |
| `artifacts` | `JSONB NOT NULL DEFAULT '{}'::jsonb` | Format map: `{pdf: {path, size_bytes, sha256}, docx: ..., html: ..., txt: ...}` |
| `summary_json` | `JSONB NOT NULL DEFAULT '{}'::jsonb` | Redacted structured summary for fast UI preview |
| `epi_artifact_path` | `VARCHAR(500) NULL` | Link to `.epi` file if generated |
| `generated_at` | `TIMESTAMPTZ NULL` | Generation timestamp |
| `sent_at` | `TIMESTAMPTZ NULL` | SMTP handoff timestamp |
| `created_at` | `TIMESTAMPTZ DEFAULT NOW()` | |
| **Constraint** | `UNIQUE (instance_id, report_cycle)` | Enforces single report per terminal run cycle |

### 7.3 New Table: `report_jobs` (Durable PostgreSQL Outbox)
Because SMBFlow does not run Celery or RQ workers, `report_jobs` preserves authoritative background job state in PostgreSQL across process restarts:
* `id UUID PK`, `report_id UUID NOT NULL FK -> execution_reports(id) ON DELETE CASCADE`, `organization_id UUID NOT NULL`, `job_type VARCHAR(50) NOT NULL DEFAULT 'generate_and_deliver'` (`generate_and_deliver` | `deliver_only` | `render_docx`), `status VARCHAR(50) NOT NULL DEFAULT 'queued'` (`queued` | `processing` | `completed` | `retry_scheduled` | `dead_letter`), `attempts INT NOT NULL DEFAULT 0`, `max_attempts INT NOT NULL DEFAULT 5`, `next_run_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`, `locked_by VARCHAR(100) NULL`, `locked_at TIMESTAMPTZ NULL`, `last_error TEXT NULL`, `created_at TIMESTAMPTZ DEFAULT NOW()`, `updated_at TIMESTAMPTZ DEFAULT NOW()`.
* Workers claim jobs atomically using `SELECT ... FROM report_jobs WHERE status IN ('queued', 'retry_scheduled') AND next_run_at <= NOW() ORDER BY next_run_at ASC FOR UPDATE SKIP LOCKED`.
* Stale locks (`locked_at < NOW() - INTERVAL '5 minutes'`) are automatically reclaimed on startup and during periodic sweeps.

### 7.4 New Table: `report_delivery_logs`
* `id UUID PK`, `report_id UUID FK -> execution_reports(id) ON DELETE CASCADE`, `organization_id UUID NOT NULL`, `attempt_number INT`, `channel VARCHAR(50) DEFAULT 'smtp'`, `recipient_email VARCHAR(255)`, `status VARCHAR(50)` (`sent | failed | skipped`), `smtp_message_id VARCHAR(255) NULL`, `error_message TEXT NULL`, `created_at TIMESTAMPTZ DEFAULT NOW()`.

---

## 8. Email Delivery Design

* **Reuse System Mailer (`api/mailer.py`)**: Keep `EmailQueue` and `GmailConnector` strictly isolated for tenant business outreach. Extend `api/mailer.py` with a generalized `send_transactional_email(to_email, subject, text_body, html_body=None, attachments=None) -> DeliveryResult` helper.
* **Async Dispatch**: Because `smtplib` is blocking, execute SMTP calls inside `await asyncio.to_thread(...)` from the durable `ReportDelivery` worker.
* **Message Structure**:
  * `MIMEMultipart("mixed")` outer container -> `MIMEMultipart("alternative")` (`text/plain` from TXT fallback renderer + `text/html` from HTML renderer) + `MIMEApplication` attachment for the primary **PDF** report (and optional DOCX only when configured for that workflow/organization).
  * Size guard: If combined attachments exceed an SMTP-safe threshold (e.g., `10 MB`, configurable via `AER_MAX_ATTACHMENT_BYTES`), omit binary attachments and include a secure authenticated download link (`{APP_BASE_URL}/workflows/run/{instance_id}?tab=report`).
* **Durable Retry Mechanism**: Schedule transient SMTP retries (`SMTPServerDisconnected`, timeouts, 4xx temporary failures) back into PostgreSQL `report_jobs` (`status = 'retry_scheduled'`, exponential `next_run_at` backoff: e.g., 30s, 2m, 10m, 30m, 2h) rather than blocking in-memory with `tenacity` sleeps that would vanish on restart. Short in-attempt jitter may still use `tenacity` for immediate socket hiccups, while durable multi-minute retries live in `report_jobs`. Never retry 5xx permanent recipient rejections (`dead_letter` / `failed`).
* **Honest Unconfigured & Unverified Mode**: Mirror `api/mailer.py` policy — if `SMTP_HOST`/`SMTP_FROM` are unset, or if the initiator email is missing/unverified/synthetic, mark `delivery_status = "skipped"` with an explicit reason while marking `generation_status = "ready"` so reports remain downloadable in the UI.

---

## 9. Frontend Integration Proposal

Minimal, additive UI integration (Phase 2+):
1. **API Endpoints (`api/routers/reports.py`)**:
   * `GET /api/v1/reports` (org/user scoped list)
   * `GET /api/v1/workflows/{run_id}/report` (metadata + `summary_json` + available formats)
   * `GET /api/v1/workflows/{run_id}/report/download?format=pdf|docx|html|txt` (`FileResponse` with `Content-Disposition: attachment` and strict tenant/user authorization)
   * `POST /api/v1/workflows/{run_id}/report/resend` (re-sends existing ready report only to the verified initiator email)
2. **UI Views**:
   * **`UniversalWorkflowRunner.jsx`**: Add a **"Execution Report"** panel/tab on terminal runs showing generation status, SMTP delivery badge (`Sent to <email>` / `Skipped` / `Failed`), inline HTML preview, and 1-click download buttons (`PDF`, `DOCX`, `HTML`, `TXT`).
   * **`EvidencePage.jsx` / `WorkflowsPage.jsx`**: Display report status badge and quick-download links alongside each run/evidence row.
   * **WebSocket (`WSContext.jsx`)**: Handle `report_ready` and `report_delivery_failed` events pushed via `RedisPubSub`.

---

## 10. Security Considerations

1. **Organization-Level Isolation**: Every `execution_reports` query and download endpoint must enforce `assert_tenant_access(current_user, str(report.organization_id))` plus PostgreSQL RLS (`organization_id = current_organization_id()`), matching `001_core.sql`.
2. **User-Level Report Access**: For `org_user` role, enforce `report.initiated_by_user_id == current_user.user_id` (while `org_admin` and `platform_admin` may view all reports within their authorized scope, or per org policy).
3. **Email Recipient Validation**:
   * Deliver **only** to `WorkflowInstance.initiated_by_email` resolved from verified auth (`TokenData` backed by `organization_users` / `users` / Supabase Auth).
   * Explicitly block synthetic fallback emails (`{user_id}@smbflow.com` generated by `api/auth.py` when email claims are absent) and validate RFC-5322 syntax before SMTP handoff.
4. **Secret Redaction & Sensitive Data Handling**:
   * Apply `core/orchestrator.py:_redact_secrets()` (and expand markers to cover `bearer`, `cookie`, `ssn`, `tax_id`, raw OAuth tokens) on all report inputs/outputs before rendering or storing `summary_json`.
   * For healthcare/medical tourism (`patient_intake_triage`, `case_brief_summarization`, etc.) and legal (`legal_personal_injury`), include non-clinical / attorney-review disclaimers and optionally allow an org-level setting `aer_redact_email_body_pii` (sending a summary notification + authenticated portal download link instead of raw sensitive attachments).
5. **Secure Document Storage & Integrity Scope**: Store artifacts outside any static-served web root, sanitize `organization_id`/`instance_id` as strict UUIDs in file paths, and verify SHA-256 checksums before serving downloads. Note that SHA-256 checksums establish file integrity against the stored checksum only (not cryptographic origin/provenance).
6. **EPI Audit Integration (Unchanged)**: Keep `epi/epi_manager.py` and `.epi` verification completely unchanged. Link `epi_artifact_path` in `execution_reports` when available, and log `report_generated` / `report_emailed` / `report_downloaded` to `audit_events`.

---

## 11. Failure Handling

* **Report generation must never fail or roll back a workflow run**: Enqueue `report_jobs` atomically after terminal persistence (or in an isolated session if the workflow itself raised an outer exception).
* **Durable recovery after restarts**: Because `report_jobs` lives in PostgreSQL, FastAPI `BackgroundTasks` (or an in-process async wake-up) acts only as an immediate fast path. On startup (`api/main.py` lifespan) and on a lightweight periodic sweeper, reclaim expired locks (`locked_at` timeout) and re-run `queued` / `retry_scheduled` jobs with `next_run_at <= NOW()`. Redis may optionally cache/notify wake-ups, never as the source of truth.
* **Renderer fallback**: If PDF rendering fails for a malformed output payload, preserve TXT and HTML artifacts, record partial errors in `last_error`, and deliver the fallback formats. Optional DOCX failures do not block PDF/HTML/TXT delivery.
* **SMTP failure isolation**: SMTP outage or rate-limiting reschedules the outbox job in `report_jobs` with backoff and updates `delivery_status` without deleting stored report files; users can still download reports in-app or trigger `/report/resend`.

---

## 12. Implementation Sequence (Subsequent Phases)

* **Phase 1 — Repository Audit & Architecture Design** *(Completed)*:
  * Codebase inspection, lifecycle/identity/mailer/storage audit, and approval of `docs/AER_ARCHITECTURE.md`.
* **Phase 2 — Database Schema & Initiator Identity Foundation**:
  * Migration adding `initiated_by_user_id`, `initiated_by_email`, `initiation_source`, and `parent_instance_id` to `workflow_instances`, plus `execution_reports`, `report_jobs`, and `report_delivery_logs` tables with RLS policies.
  * Update both `WorkflowInstance` ORM definitions (`db/models/core.py`, `core/state_manager.py`) and `api/crud.py:create_workflow_instance()` + auth validation to reject synthetic `@smbflow.com` fallback emails.
* **Phase 3 — Core Reporting Engine & Generic Fallback**:
  * Implement `ReportService` (outbox claim + sweeper skeleton), `ReportBuilder`, `ReportRegistry`, `GenericReportTemplate`, and canonical `ReportData` DTO with secret redaction.
* **Phase 4 — Workflow-Specific Report Templates**:
  * Implement dedicated templates for flagship & industry workflows (`meeting_intelligence_followup`, `product_launch_sprint`, `email_summarizer`, `football_agent_os`, `legal_personal_injury`, and vertical packs for SaaS, Finance, Healthcare/MedTourism, Real Estate, Retail) with display-name normalization.
* **Phase 5 — Workflow Lifecycle Integration & Idempotency**:
  * Enqueue durable `report_jobs` from `_execute_workflow_background`, `_resume_workflow_background`, `_fork_workflow_background`, and explicit terminal transitions in dedicated routers (`meeting_intelligence.py`, `product_launch.py`, and scoped handling for `industry_workflows.py`); exclude `admin_qa.py` test runs.
  * Verify `UNIQUE(instance_id, report_cycle)` and `stop_workflow` race idempotency.
* **Phase 6 — Document Rendering & Secure Storage**:
  * Implement `PDF` (primary), `HTML` (email/preview), `TXT` (fallback), and optional `DOCX` renderers plus `ReportStorage` with UUID path isolation and SHA-256 integrity checks.
* **Phase 7 — Reliable Asynchronous Email Delivery**:
  * Extend `api/mailer.py` for async-safe `MIMEMultipart` + attachments (`asyncio.to_thread()`), implement `ReportDelivery` backed by `report_jobs` backoff retries and `report_delivery_logs`, and enforce recipient validation.
* **Phase 8 — Reports & History Frontend**:
  * Add `api/routers/reports.py` (`/api/v1/reports`, `/workflows/{run_id}/report`, `/download`, `/resend`) and integrate UI preview/download/delivery status into `UniversalWorkflowRunner.jsx`, `EvidencePage.jsx`, and `WSContext.jsx`.
* **Phase 9 — End-to-End Testing & Production Readiness**:
  * Comprehensive unit, integration, and security tests (outbox recovery after restart, idempotency, tenant/user isolation, synthetic email rejection, multi-format rendering, SMTP mock/live verification, and operational runbook checks).

---

## 13. Architecture Decisions and Risks

### Key Architecture Decisions
1. **PostgreSQL Outbox Over Ephemeral Task Queues**: Without Celery/RQ in the stack, `report_jobs` in PostgreSQL (`FOR UPDATE SKIP LOCKED` + startup/periodic sweeper) is the authoritative job queue. FastAPI `BackgroundTasks` and Redis are strictly latency optimizations, never durability guarantees.
2. **Selective Format Rendering**: Generate **PDF** (primary download), **HTML** (email + browser preview), and **TXT** (lightweight fallback) by default; generate **DOCX** only when configured per workflow/organization or requested on demand.
3. **Strict Initiator-Only Email Delivery**: Resolve recipients exclusively from server-verified initiator columns (`initiated_by_email`), never from workflow inputs, `EmailQueue`, or agent outputs. Distinguish authenticated human, autonomous/system, fork, and unverified/synthetic identities explicitly.
4. **Checksum Integrity vs. EPI Provenance**: SHA-256 checksums on stored report files verify storage integrity only; tamper-evident execution provenance stays untouched inside the existing EPI subsystem (`epi/epi_manager.py`).
5. **Explicit Non-Uniform Router Handling**: Treat Standard DAG, Meeting Intelligence, Product Launch, Industry Workflows, and QA Test Runs as distinct execution paths rather than assuming uniform `WorkflowInstance` lifecycles.

### Compatibility & Operational Risks
1. **PDF Rendering on Windows & Linux Docker**: `weasyprint` requires native GTK/Pango dependencies that commonly fail on Windows (`start.ps1`). Use pure-Python `reportlab` (or `fpdf2`) for zero-OS-dependency PDF output.
2. **Dual `WorkflowInstance` ORM Definitions (`state_manager.py` vs `db/models/core.py`)**: New initiator columns must be mirrored in both ORM classes to prevent SQLAlchemy mapper errors.
3. **`stop_workflow` Completion Race**: `POST /api/v1/workflows/{run_id}/stop` writes `"stopped"` before `_run_segment()` exits; the `UNIQUE(instance_id, report_cycle)` claim plus deferring to the active orchestrator when present in `_active_orchestrators` prevents duplicate partial reports.
4. **Display-Name Drift in Dedicated Routers**: `meeting_intelligence.py:/google-meet/run` records `"Meeting Intelligence & Follow-up"` instead of `"meeting_intelligence_followup"`; `ReportRegistry` must normalize both keys and titles.
5. **Multi-Worker Sweeper Contention**: If multiple `uvicorn` workers run concurrently, `SELECT ... FOR UPDATE SKIP LOCKED` on `report_jobs` is mandatory to prevent two workers from picking up the same report job.

### Unresolved Questions (To Confirm Before / During Phase 2)
1. **Industry Workflow Endpoints (`api/routers/industry_workflows.py`)**: Should `/football-agent/execute`, `/legal-injury/process-claim`, and `/meeting-intelligence/process-session` be updated in Phase 5 to create `WorkflowInstance` rows so they participate in AER, or remain outside AER until migrated onto `WorkflowOrchestrator`?
2. **Autonomous Runs Notification Policy**: For webhook- and `EmailEventDetector`-triggered runs (`initiated_by_user_id = NULL`), should AER strictly store reports in-app only, or allow an opt-in org setting to notify `org_admin` emails?
3. **Product Launch Terminal Trigger**: Since `product_launch_sprint` campaigns stay in `"escalated"` while posts are individually approved/scheduled, what exact user/system action defines campaign completion for sending the final AER email (e.g., all scheduled posts approved/dispatched, or an explicit "Finalize Campaign" action)?
4. **PII Redaction in Email Attachments**: For `healthcare` / `medical_tourism` and `legal` organizations, should email delivery default to link-only notifications (`aer_redact_email_body_pii = true`) instead of attaching full PDF reports?
5. **DOCX Opt-In Scope**: Which specific workflows or plans should enable automatic DOCX generation vs. lazy on-demand generation?

---

## 14. File Inventory Summary (For Future Phases)

### Existing Files That Would Need Modification
* [db/models/core.py](file:///c:/Users/Khushi/Desktop/New%20folder%20(5)/SMBFlow/db/models/core.py) — Add initiator columns to `WorkflowInstance`; add `ExecutionReport`, `ReportJob`, and `ReportDeliveryLog` models.
* [core/state_manager.py](file:///c:/Users/Khushi/Desktop/New%20folder%20(5)/SMBFlow/core/state_manager.py) — Mirror new `WorkflowInstance` columns on its `WorkflowInstance` model.
* [api/crud.py](file:///c:/Users/Khushi/Desktop/New%20folder%20(5)/SMBFlow/api/crud.py) — Persist `initiated_by_user_id`, `initiated_by_email`, `initiation_source` in `create_workflow_instance()`; add report & outbox job CRUD helpers.
* [api/mailer.py](file:///c:/Users/Khushi/Desktop/New%20folder%20(5)/SMBFlow/api/mailer.py) — Generalize SMTP sender to support HTML+TXT multipart bodies and binary attachments without breaking `send_password_reset_email()`.
* [api/main.py](file:///c:/Users/Khushi/Desktop/New%20folder%20(5)/SMBFlow/api/main.py) — Pass verified initiator identity at trigger/fork, mount `reports` router, enqueue durable `report_jobs` at terminal points in `_execute_workflow_background`, `_resume_workflow_background`, `_fork_workflow_background`, and start the outbox recovery sweeper in lifespan.
* [api/routers/meeting_intelligence.py](file:///c:/Users/Khushi/Desktop/New%20folder%20(5)/SMBFlow/api/routers/meeting_intelligence.py) & [api/routers/product_launch.py](file:///c:/Users/Khushi/Desktop/New%20folder%20(5)/SMBFlow/api/routers/product_launch.py) — Persist initiator fields and enqueue durable `report_jobs` on terminal states.
* [requirements.txt](file:///c:/Users/Khushi/Desktop/New%20folder%20(5)/SMBFlow/requirements.txt) & [.env.example](file:///c:/Users/Khushi/Desktop/New%20folder%20(5)/SMBFlow/.env.example) — Add PDF/DOCX packages and optional `AER_STORAGE_DIR` / `AER_MAX_ATTACHMENT_BYTES` env vars.
* [frontend/src/pages/client/UniversalWorkflowRunner.jsx](file:///c:/Users/Khushi/Desktop/New%20folder%20(5)/SMBFlow/frontend/src/pages/client/UniversalWorkflowRunner.jsx) & [frontend/src/pages/client/EvidencePage.jsx](file:///c:/Users/Khushi/Desktop/New%20folder%20(5)/SMBFlow/frontend/src/pages/client/EvidencePage.jsx) — Surface report status, preview, and download/resend actions.

### New Files That Would Be Introduced
* `db/migrations/009_automated_execution_reporting.sql`
* `core/reporting/` (`__init__.py`, `service.py`, `registry.py`, `builder.py`, `storage.py`, `delivery.py`, `renderers/*`, `templates/*`)
* `api/routers/reports.py`
* `frontend/src/api/services/reports.service.js` and `frontend/src/components/workflow/ExecutionReportCard.jsx`
* `tests/test_aer_reporting.py`

### Dependencies That Might Be Needed
* `reportlab` (or `fpdf2`) — Pure-Python PDF generation (cross-platform on Windows & Linux Docker).
* `python-docx` — Optional DOCX generation (for workflows/orgs that enable DOCX).
* *(Already installed in `requirements.txt`: `tenacity`, `aiofiles`, `structlog`, `pydantic`, `sqlalchemy[asyncio]`.)*

### Existing Functionality That Must Remain Untouched
* `core/orchestrator.py` DAG execution & agent chain logic (`WorkflowOrchestrator._run_segment`, agent prompts, edge conditions, Reflexion, Consensus Gate, A2A, Time-Travel context).
* `integrations/connectors.py` (`GmailConnector`) and `EmailQueue` (`/api/v1/email-queue`) — Tenant customer outreach must stay strictly separated from system AER delivery.
* `workflows/dags/*.json` and `workflows/prompts/**` — All 56 workflow DAG definitions and prompt templates remain untouched.
* `epi/epi_manager.py` — Tamper-evident `.epi` recording and verification continue unaltered.
* `core/llm_router.py` & `core/security_firewall.py` — Model routing, budget governor, and prompt firewall remain unaltered.

---

## 15. Phase 6 Implementation Summary: Document Rendering & Secure Storage

### Rendering Architecture (`core/reporting/rendering/`)
- **`RenderingService`** (`renderer_service.py`): Orchestrates multi-format rendering strictly from normalized DTOs (`NormalizedExecutionReport`, `RenderedReportContent`) produced by Phase 3/4 builders and templates. Never queries workflow tables or raw execution logs directly.
- **Renderers**:
  - `PDFReportRenderer` (`pdf_renderer.py`, pure-Python `reportlab` with bundled/system Unicode TTF registration): primary downloadable format with repeated headers/footers, page numbers (`Page X of Y`), long-text Paragraph wrapping, compact metric grids, and XML escaping.
  - `HTMLReportRenderer` (`html_renderer.py`): standalone responsive HTML5 with inline CSS, zero external scripts/assets, and strict `html.escape(..., quote=True)` on all untrusted data to block stored HTML/script injection.
  - `TXTReportRenderer` (`txt_renderer.py`): dependency-free UTF-8 plain text fallback preserving section hierarchy without HTML markup.
  - `DOCXReportRenderer` (`docx_renderer.py`, `python-docx`): optional Word output preserving headings/tables and stripping invalid XML control characters.
- **Default Formats & PDF-to-TXT Fallback**: Default render set is `("pdf", "html", "txt")` with `docx` generated when explicitly requested. If `pdf` rendering fails when `txt` was not yet produced, `RenderingService` automatically invokes `TXTReportRenderer` so a readable UTF-8 artifact remains available (`rendering_status="partial"` when other formats succeeded alongside failures, `"completed"` when all succeed, `"failed"` if all formats fail). Zero numeric values (`0`) stay distinct from missing values (`Unavailable`).

### Secure Local Storage (`core/reporting/storage/local_storage.py`)
- **`LocalReportStorage` / `ReportStorage`**: Resolves `AER_STORAGE_DIR` (default `./data/reports`) deterministically relative to the SMBFlow repository root (never `os.getcwd()`), and strictly rejects storage roots inside `frontend/`, `uploads/`, `static/`, or `public/`. Artifacts use relative UUID paths `{organization_id}/{instance_id}/{report_id}/report[.<version>].{ext}`.
- **Security Controls & Permissions**: Rejects empty/invalid tenant IDs, path traversal (`..`, `\`, `:`, null bytes, leading `/`), unsupported extensions, and symlinks; opens stored files with `O_NOFOLLOW` on POSIX where supported; applies owner-only POSIX modes (`0o700` dirs, `0o600` files); writes atomically via `tempfile.NamedTemporaryFile` + `flush` + `os.fsync` + `os.replace` with temporary file cleanup on failure. Note: on Windows or without kernel `openat` directory-descriptor pinning across every ancestor, user-space Python checks narrow rather than mathematically eliminate every ancestor-swap TOCTOU race.
- **Integrity Scope**: Computes and stores lowercase hex SHA-256 checksums (`StoredArtifactMeta.sha256`) verified via `hmac.compare_digest` in `verify_artifact_integrity()`. SHA-256 establishes file integrity against the stored metadata checksum; tamper-evident provenance remains inside `epi/`.
- **Storage Limitation**: Local filesystem storage (`LocalReportStorage`) is single-host / shared-volume scoped in Phase 6; multi-node object storage (S3/Supabase Storage) behind the same interface is deferred to later infrastructure hardening.

### Rendering Ownership, Crash Recovery, Commit & Retry Semantics
- **Atomic Rendering Ownership & Fencing**: `ReportService.render_and_store_report()` acquires an atomic database lease on `execution_reports` (`UPDATE ... WHERE rendering_status IN ('pending','completed','partial','failed') OR (rendering_status = 'rendering' AND (rendering_lease_expires_at IS NULL OR rendering_lease_expires_at <= now))`) setting a unique `rendering_owner_token` and `rendering_lease_expires_at` (`AER_RENDERING_LEASE_SECONDS`, default `120s`). Concurrent workers failing the claim raise `ReportRenderingOwnershipError` without touching disk.
- **Versioned Artifact Commits & Stale-Worker Fencing**: Each claimed render writes immutable versioned paths (`report.<claim_nonce>.<ext>`) and finalizes DB metadata via a fenced update (`WHERE rendering_owner_token = :owner_token AND rendering_status = 'rendering'`). If ownership was lost or DB commit fails, the attempt's uncommitted files are deleted immediately so DB checksums never diverge from disk; after a winning commit, superseded older version files and stale `.tmp_aer_*` files in that report folder are cleaned best-effort.
- **Crash Recovery**: `ReportService.recover_stale_rendering_reports()` inspects expired `rendering` rows, retains any verified intact prior artifacts (`"partial"`) or resets empty/corrupt ones (`"failed"`), clears the expired lease atomically with an `owner_token` check, and removes orphaned uncommitted files.
- **Partial Retry Semantics**: When re-rendering a subset of formats (e.g., adding `docx` after `pdf`/`html`/`txt` succeeded), surviving un-requested artifacts are re-verified via SHA-256; if valid prior formats remain intact while the new format fails, `rendering_status` is persisted as `"partial"` (never `"failed"`).

### Database, Migration 012 & Schema Readiness
- **Migration 012 (`db/migrations/012_aer_rendering_and_storage.sql`)** + `db/models/core.py:ExecutionReport`: Adds `rendering_status` (`pending | rendering | completed | partial | failed`), `rendered_formats` (`JSONB`), `rendering_error`, `rendered_at`, `rendering_owner_token`, `rendering_started_at`, and `rendering_lease_expires_at` plus `chk_execution_reports_rendering_status` and indexes (`idx_execution_reports_rendering_status`, `idx_execution_reports_rendering_lease`). Artifact files stay outside PostgreSQL, and `generation_status` / `summary_json` remain untouched on rendering failures.
- **Backward Compatibility & Readiness**: Phase 6 columns on `ExecutionReport` are `deferred()` with SQL `server_default`s so Phase 3/5 `select`/`INSERT` operations continue working against Migrations 009–011 before Migration 012 is applied. `api/main.py:check_aer_schema_readiness()` inspects both Migration 009 and Migration 012 (`migration_012_ready` / `phase6_ready`), and Phase 6 `ReportService` methods fail cleanly with `ReportPersistenceError` when Migration 012 is absent.
- **Dependencies**: Added `reportlab` and `python-docx` to `requirements.txt` and `AER_STORAGE_DIR=./data/reports` to `.env.example`.

---

## 16. Phase 7 Implementation Summary: Reliable Asynchronous Email Delivery

### Worker Architecture & Startup
- **Dedicated Durable Outbox Worker (`core/reporting/delivery/worker.py`)**: Polls PostgreSQL `report_jobs`, claims batches atomically, spawns bounded concurrent tasks (`AER_WORKER_CONCURRENCY`, default `3`), renews leases in background heartbeats, schedules periodic Phase 6 stale-render recovery (`ReportService.recover_stale_rendering_reports()`) and stale delivery-job recovery (`ReportDeliveryService.recover_stale_delivery_jobs()`), and handles graceful shutdown without accepting new claims.
- **Semaphore Safety**: `_run_job_guarded()` acquires `async with self._semaphore:` inside the spawned task coroutine rather than before `asyncio.create_task()`, ensuring tasks cancelled before starting never leak concurrency permits.
- **Starting the Worker**:
  - **Local Development / Dedicated Process**: `python main.py worker` (or `python -m core.reporting.delivery.worker`).
  - **Production**: Run the worker as its own container/service alongside the API (`command: python main.py worker`) sharing PostgreSQL and `AER_STORAGE_DIR` (or future object storage). Multi-worker `uvicorn` deployments must keep `AER_RUN_EMBEDDED_WORKER=false` (the default) unless single-process deployment explicitly opts in.
- **Health Snapshot**: `ReportDeliveryWorker.get_health_status()` exposes worker ID, running state, active job count, last poll/recovery timestamps, counters, and non-secret config (`to_safe_dict()` never exposes SMTP credentials).

### SMTP Configuration, Error Classification & Email Construction (`core/reporting/delivery/smtp_sender.py`)
- **Reused Configuration**: Honors existing `api/mailer.py` env vars without modifying password-reset email behavior (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS`, plus `SMTP_TIMEOUT_SECONDS`). Port `465` uses `SMTP_SSL`; other ports use `SMTP` + `STARTTLS` when `SMTP_STARTTLS != "false"`.
- **MIME & Content Safety**: Sends `EmailMessage` (`text/plain` + escaped `text/html` alternative + verified `application/pdf` attachment named `smbflow-report-{workflow_key}-{short_id}.pdf`). Never leaks `storage_ref`, local filesystem paths, credentials, or raw logs.
- **Attachment Size Policy**: Rejects PDFs larger than `AER_MAX_ATTACHMENT_BYTES` (default `10485760` = 10 MiB) with permanent error category `attachment_too_large` — never silently omits PDFs or invents Phase 8 download links.
- **Unverified / Disabled Policy**: Autonomous executions, missing/synthetic/unverified recipients, and `AER_EMAIL_ENABLED=false` are suppressed cleanly (`report_jobs.status = 'suppressed'`, `execution_reports.delivery_status = 'skipped'`, log `attempt_status = 'skipped'`). Missing SMTP configuration fails visibly (`smtp_not_configured`) without infinite retries.
- **SMTP Response & Enhanced Status Classification Policy**:
  - Inspects numeric SMTP reply codes AND RFC 3463 enhanced status codes (`extract_enhanced_status_code()`) via `classify_smtp_response()` and `classify_recipients_refused_map()`, preserving the actual numeric `smtp_response_code` (never hardcoding `550`).
  - `SMTPRecipientsRefused` (`exc.recipients`) and non-empty `send_message()` `refused` dictionaries inspect each `(code, resp)` tuple: `4xx` recipient deferrals (`450`/`451`/`452`) or `4.x.y` enhanced codes classify as retryable `temporary_recipient_failure` (never misclassified as `invalid_recipient`); genuine permanent address failures (`550 5.1.1`, `551`/`553`, `5.1.x` / `5.2.1` / `5.2.2`) classify as permanent `invalid_recipient`. In multi-recipient rejections, if any entry is a permanent rejection, permanent classification takes precedence so invalid addresses do not retry needlessly; when all refused entries are temporary deferrals or transient failures, the attempt retries cleanly.
  - `SMTPSenderRefused`, `SMTPDataError`, and `SMTPResponseException`: `4xx` replies retry as `smtp_temporary_failure`; `535`/auth failures fail permanently as `smtp_auth_failed`; `5xx` replies with transient server/relay/throttling evidence (`521`, enhanced `4.x.y`, `5.3.2` system not accepting network messages, `5.4.x` network/routing/congestion) retry as `smtp_temporary_failure`; policy/content/other permanent `5xx` replies (`554`, `5.7.x`, unknown `5xx` without transient evidence) fail permanently as `smtp_permanent_rejection`.
  - Unknown/malformed SMTP errors fall back conservatively to `unknown_smtp_error` (`retryable=True` up to `AER_DELIVERY_MAX_ATTEMPTS`), connection/SSL failures to `smtp_connection_failure` (`retryable=True`), and post-DATA/read timeouts (`TimeoutError`/`socket.timeout`/`SMTPServerDisconnected` after connect) to `smtp_timeout_ambiguous` (`retryable=True`, `ambiguous_acceptance=True`).

### Job Lifecycle, Atomic Leases, Retries & Idempotency
- **Consistent Status Vocabulary**:
  - `report_jobs.status`: `queued` -> `processing` -> `completed` | `retry_scheduled` -> `failed` | `suppressed` | `cancelled`.
  - `execution_reports.delivery_status`: `pending` -> `processing` -> `delivered` | `retry_scheduled` | `failed` | `skipped`.
  - `report_delivery_logs.attempt_status`: `delivered` | `delivered_idempotent` | `retry_scheduled` | `failed` | `skipped`.
- **Atomic Claiming & Fencing**: PostgreSQL claims via `SELECT ... FOR UPDATE OF rj SKIP LOCKED` followed by conditional `UPDATE ... RETURNING`; SQLite uses conditional atomic `UPDATE ... WHERE ... RETURNING`. Each claim increments `attempts`, sets a unique `owner_token`, sets `lease_expires_at` (`AER_JOB_LEASE_SECONDS`, default `120s`), and commits **before** PDF rendering or SMTP network I/O. Heartbeats (`AER_JOB_HEARTBEAT_SECONDS`, default `30s`) renew the lease or fence/cancel the task on ownership loss; final outcome writes are fenced by `(id, organization_id, status='processing', owner_token)`.
- **Pre-SMTP Shutdown & Error Consistency**: When a job is cleanly cancelled or loses fencing before SMTP dispatch (`release_job_before_smtp()`), both `report_jobs.status` and `execution_reports.delivery_status` (when still `'processing'`) revert atomically to `'retry_scheduled'` so the execution report never appears stuck in `'processing'`. In `_execute_job_steps()`, once recipient validation succeeds, `validated_recipient` is preserved in subsequent artifact/DB failure logs (while unvalidated recipients are never logged), `ReportNotFoundError` fails permanently as `missing_pdf`, `ReportStorageSecurityError` fails permanently as `artifact_security_error`, `ReportRenderingError` fails permanently as `artifact_error`, and transient `ReportStorageError` / `ReportPersistenceError` schedule bounded retries as `transient_storage_or_db_error`.
- **Retry / Backoff Policy**: Permanent errors (`smtp_not_configured`, `smtp_auth_failed`, `invalid_recipient`, `attachment_too_large`, `checksum_mismatch`, `missing_pdf`, `artifact_security_error`, `artifact_error`, `smtp_permanent_rejection`) transition immediately to `failed`. Transient network/4xx/5xx-transient/timeout/storage errors schedule exponential backoff with jitter (`AER_RETRY_BASE_SECONDS=30s`, `AER_RETRY_MAX_SECONDS=3600s`) up to `AER_DELIVERY_MAX_ATTEMPTS=5`, persisting `next_run_at` in PostgreSQL without holding transactions open.
- **Idempotency & Honest SMTP Limitation**: `Migration 013` enforces `UNIQUE (report_id, job_type)` (`uq_report_jobs_report_job_type`) and records stable `idempotency_key` + deterministic RFC-5322 `message_id`. Because SMTP lacks distributed two-phase commit, a process crash or network timeout after SMTP acceptance (`250 OK`) and before DB commit results in **at-least-once** delivery on retry with the identical `Message-ID` (`ambiguous_acceptance=True` logged on timeouts).

### Stale Rendering Recovery & Migration 013
- **Recovery Cadence & Lock Scope**: `ReportDeliveryWorker.run_maintenance_sweep()` runs `recover_stale_rendering_reports()` and `recover_stale_delivery_jobs()` at startup and every `AER_STALE_RENDER_RECOVERY_INTERVAL_SECONDS` (default `60s`). On PostgreSQL, it acquires a session-level advisory lock (`pg_try_advisory_lock`) on a dedicated `lock_db` session, executes both recovery sweeps on a separate `work_db` session so internal batch commits never prematurely drop the lock, and always releases the lock via `pg_advisory_unlock` in a `finally` block (closing `lock_db` as cleanup safety).
- **Migration 013 (`db/migrations/013_aer_email_delivery.sql`)**: Apply migrations `009`, `010`, `011`, `012` (re-applying or extracting `013` if an external DB previously applied an earlier draft of `012`), and `013` in order. New columns on `ReportJob` and `ReportDeliveryLog` use SQLAlchemy `deferred()` so Phase 2–6 paths degrade safely, while `check_aer_schema_readiness()` explicitly reports `migration_013_ready` / `phase7_ready`.

### Operational Troubleshooting & Monitoring
- Watch `check_aer_schema_readiness()` startup logs (`migration_013_ready`), worker logs for `smtp_not_configured` / `smtp_auth_failed`, and query `report_jobs` where `status IN ('retry_scheduled', 'failed')` plus `report_delivery_logs.error_category`. Live PostgreSQL verification of Migration 013, `SKIP LOCKED`, and RLS remains required before production cutover.



