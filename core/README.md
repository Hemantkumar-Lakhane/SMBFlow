# Core Engine

Workflow orchestration, LLM/image routing, state management, and execution reporting.

## Key Modules

- `orchestrator.py` & `dag_validator.py`: DAG execution runtime and schema validation.
- `workflow_manifest.py` & `workflow_catalog_sync.py`: Discovers workflow manifests from `workflows/dags/` and syncs them with the database catalog.
- `llm_router.py`: Multi-provider LiteLLM router with budget tracking, caching, and automatic fallback.
- `image_router.py` & `visual_brief_builder.py`: Campaign visual brief construction and image generation.
- `state_manager.py`, `redis_cache.py`, `redis_pubsub.py`: Distributed state, caching, and WebSocket event relay (with in-memory fallback).
- `reporting/`: Automated Execution Reporting (AER) builder, HTML/PDF/DOCX/TXT renderers, storage, and SMTP delivery worker.
