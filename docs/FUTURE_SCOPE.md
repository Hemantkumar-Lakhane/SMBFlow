# Future Scope & Next Implementations

Production design specification for the next high-ROI enterprise automations built on Isolate's existing OAuth 2.0 connectors (Gmail, Google Calendar, Google Sheets, Slack), `LLMRouter`, Action Center, and multi-tenant PostgreSQL vault.

---

## 1. Scheduled Daily Morning Brief

**Pipeline:** `Cron (Tenant Timezone, e.g. 08:30 AM) -> Gmail + Google Calendar + Action Center -> AI Synthesis -> Email / Slack Digest`

**Business Value:** Eliminates 30+ minutes of daily context-switching for founders and operations leads by delivering a single, zero-click morning briefing with priority emails, today's schedule, and pending approvals.

### End-to-End Node Design

| Node | Responsibility | Real Data Source / Service |
| :--- | :--- | :--- |
| **1. Scheduler Trigger** | Fires once per day per organization at the configured local time (e.g., `08:30` in `org.timezone`). Uses a DB lease/idempotency key (`brief:{org_id}:{YYYY-MM-DD}`) to prevent duplicate sends across workers. | Background scheduler / worker + PostgreSQL `daily_briefings` |
| **2. Inbox Fetch** | Queries unread/important Gmail threads from the last 24 hours (`is:unread newer_than:1d`), excluding promotional/automated noise. | `GmailConnector` (OAuth 2.0, MultiFernet token vault) |
| **3. Calendar Fetch** | Fetches today's events from primary Google Calendar (`timeMin` = start of day, `timeMax` = end of day in tenant timezone), including attendees and Meet links. | `GoogleCalendarConnector` |
| **4. Pending Approvals Fetch** | Queries open `approval_items` for the organization in Action Center. | PostgreSQL `approval_items` |
| **5. Brief Synthesis** | Summarizes top priority threads, meeting prep notes, and pending approvals into a concise executive brief via `LLMRouter` (structured JSON output). | `core/llm_router.py` |
| **6. Multi-Channel Delivery** | Sends a branded HTML digest via SMTP (`api/mailer.py`) and/or posts a formatted block message to the configured Slack channel (`SlackConnector`). | `api/mailer.py`, `SlackConnector` |

### Enterprise Reliability & Guardrails
- **Idempotency:** Unique constraint on `(organization_id, briefing_date)` ensures at-most-once delivery per day even on worker restart.
- **Graceful Degradation:** If one connector (e.g., Slack) is disconnected or rate-limited, the brief still delivers over the remaining configured channel and logs a structured warning.
- **Data Privacy:** Email bodies are truncated and processed strictly within the tenant's request scope; OAuth tokens are decrypted in memory only.
- **Settings UI:** Per-org toggle in Profile Settings (`enabled`, `delivery_time`, `timezone`, `channels: ["email", "slack"]`, `recipient_email`).

---

## 2. Invoice & Expense Auto-Tracker

**Pipeline:** `Gmail Watch / Poll -> Attachment & Body Parser -> AI Line-Item Extraction -> Duplicate Check -> Google Sheets Append -> Action Center + Slack Gate`

**Business Value:** Eliminates manual bookkeeping and missed payment deadlines by automatically extracting vendor bills and receipts from Gmail into Google Sheets and flagging high-value or overdue invoices.

### End-to-End Node Design

| Node | Responsibility | Real Data Source / Service |
| :--- | :--- | :--- |
| **1. Invoice Detection** | Polls/watches Gmail for messages matching invoice/receipt queries (`has:attachment (invoice OR receipt OR bill) newer_than:7d`) and skips already-processed `gmail_message_id`s. | `GmailConnector` + `processed_email_events` |
| **2. Document Parsing** | Downloads PDF/image/HTML attachments and extracts raw text (PDF text layer via `pypdf`/`pdfplumber`, fallback OCR if scanned). | Attachment parser + Gmail MIME parts |
| **3. Structured Extraction** | Extracts `vendor_name`, `invoice_number`, `invoice_date`, `due_date`, `currency`, `subtotal`, `tax_amount`, `total_amount`, `category`, and `confidence_score` via `LLMRouter` strict JSON schema. | `core/llm_router.py` |
| **4. Deduplication & Validation** | Checks `(organization_id, vendor_name, invoice_number)` against PostgreSQL `tracked_invoices` to prevent duplicate ledger rows. Validates numeric totals (`subtotal + tax == total`) and flags low-confidence extractions. | PostgreSQL `tracked_invoices` |
| **5. Google Sheets Ledger Sync** | Appends a clean, standardized row to the organization's configured Google Sheet (`Vendor`, `Invoice #`, `Date`, `Due Date`, `Total`, `Currency`, `Category`, `Status`, `Source Email Link`). | `GoogleSheetsConnector` (`spreadsheets.values.append`) |
| **6. Approval & Alert Gate** | If `total_amount >= org_threshold` or `due_date <= today + 3 days` or `confidence < 0.85`, creates an `approval_item` in Action Center and sends a Slack alert with 1-click review link. | Action Center (`approval_items`) + `SlackConnector` |

### Enterprise Reliability & Guardrails
- **Zero Duplicate Ledger Entries:** Every processed Gmail message ID and `(vendor, invoice_number)` pair is recorded in PostgreSQL before/after appending to Google Sheets.
- **Auditability:** Stores the source Gmail thread link, extraction confidence, and raw parsed metadata for accounting reconciliation.
- **Safe Retry Policy:** Exponential backoff on transient Google Sheets / Gmail 429 or 5xx errors; failed items land in a dead-letter state visible in the workflow run logs.

---

## 3. Production Verification Plan (When Implemented)

1. **Unit & Contract Tests:** Mock Gmail MIME payloads (PDF + inline HTML invoices), Calendar events, and Sheets API responses; assert strict JSON extraction, deduplication, and idempotency keys.
2. **End-to-End Integration Tests:** Run against a dedicated test organization with real OAuth tokens:
   - Verify Daily Morning Brief delivers once per date and skips duplicate runs.
   - Verify Invoice Auto-Tracker parses a sample PDF bill, appends exactly 1 row to Google Sheets, and creates an Action Center item when above the approval threshold.
3. **Observability:** Emit structured logs (`structlog`) per node with `organization_id`, `run_id`, latency, and token cost, plus EPI audit records for every external write.
