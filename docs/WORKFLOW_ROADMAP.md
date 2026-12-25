# SMBFlow Workflow Roadmap

This roadmap separates workflows that exist as DAG files from workflows that have been run against their intended integrations and verified end to end. A catalog entry or a six-node DAG alone does not count as a tested workflow.

## Current tested baseline

The team reports testing these three workflows:

| Workflow              | Current status | Next quality step                                                                                  |
| --------------------- | -------------- | -------------------------------------------------------------------------------------------------- |
| Product Launch Sprint | Tested         | Add golden cases for incomplete briefs, conflicting dates, and approval-required publishing.       |
| Email Summarizer      | Tested         | Add cases for urgent mail, duplicate threads, and messages that must not trigger a reply.          |
| Meeting Intelligence  | Tested         | Add cases for uncertain speakers, conflicting action owners, and decisions without clear evidence. |

## Build the next portfolio

Prioritize workflows that close a measurable business loop, reuse existing integrations, and keep irreversible actions behind verification or human approval.

1. **Customer onboarding command center** — collect a new account's CRM, contract, and setup signals; check required milestones; identify blockers; assign owners and due dates; draft customer and internal updates; verify against source data; create approved tasks; track completion. Success measures: time to first value, overdue milestones, and missing setup requirements.
2. **Renewal and expansion radar** — combine usage, support, NPS, payment, and renewal timing; explain risk or expansion signals with evidence; prepare a CSM plan and account brief; create CRM follow-ups only after verification. Success measures: signal precision, useful lead time, and accepted recommendations.
3. **Support escalation and resolution coordinator** — classify new tickets, retrieve tenant-scoped policy and product documentation, gather account context, draft an evidence-linked response, and route security, billing, or low-confidence cases to a human. Success measures: routing accuracy, grounded answer rate, and time to first response.
4. **Invoice-to-pay control desk** — extract invoice fields, match vendor and purchase-order evidence, detect duplicates and policy exceptions, route approvals by amount and risk, then prepare payment only after approval. Success measures: extraction accuracy, duplicate detection, and approval trail completeness.
5. **Revenue pipeline recovery** — detect stalled deals, identify the missing next step, draft contextual outreach, create owner tasks, and measure whether deals progress. Success measures: stale-deal recovery and outreach acceptance.

The repository already contains DAGs with names related to several of these jobs. Treat them as prototypes until their prompts, tool schemas, execution behavior, approval paths, and golden cases have been checked together. In particular, do not equate the presence of `customer_onboarding.json` or `invoice_approval.json` with a production-ready implementation.

## Delivery gate for each workflow

Before calling a workflow ready, record:

- A named business owner, trigger, expected inputs, outputs, and measurable outcome.
- A DAG whose tools exist in the runtime registry and have strict argument schemas.
- Versioned prompts with explicit evidence, missing-data, and escalation rules.
- Timeouts, bounded retries, and idempotency keys for any write or send action.
- Verification before external side effects, with human approval for financial, legal, security, or customer-impacting actions where policy requires it.
- A small golden dataset containing normal cases, edge cases, and adversarial inputs, with expected classifications, actions, and escalation decisions.
- Automated checks for DAG validity, tool-call correctness, evidence grounding, policy compliance, and end-to-end completion. Store results as a release gate before publishing.
- Tenant-isolation checks for retrieval and persisted workflow data.

## RAG and agent platform work

The current RAG engine provides semantic memory and tool discovery backed by pgvector, with local `all-MiniLM-L6-v2` embeddings by default. The next RAG increment should support document ingestion as explicit chunks with source metadata, tenant-scoped retrieval, and citations in agent inputs/outputs. Add hybrid lexical and vector retrieval and a reranker only after a golden retrieval set can measure whether they improve results. Keep the embedding model configurable and migrate/re-embed data when dimensions or model behavior change; evaluate BAAI candidates against the existing model before switching.

The workflow runtime is a custom DAG orchestrator, so LangGraph is an architectural option, not a prerequisite for improving reliability. First add structured-output validation at agent boundaries, bounded retry/idempotency behavior for tools, a golden evaluation harness, and CI regression thresholds around the current orchestrator. Revisit an orchestration migration only if measured workflow needs exceed the existing runtime.

## Suggested implementation order

1. Audit the three tested workflows and the existing onboarding, renewal/churn, support, and invoice DAGs against the delivery gate.
2. Promote one next workflow at a time, starting with **Customer onboarding command center** if CRM and project/task integrations are available; otherwise start with **Renewal and expansion radar**, which can reuse the existing SaaS account signals.
3. Build the golden evaluation harness alongside that first workflow, then use it as the release gate for later workflows.
4. Add chunked document RAG and compare embedding models using the support-resolution workflow's retrieval cases.

## Status tracking

Update this document with an owner, implementation status, latest evaluation result, and missing integration for each workflow as work progresses. Keep “DAG exists”, “locally simulated”, “integration tested”, and “production verified” as distinct states.
