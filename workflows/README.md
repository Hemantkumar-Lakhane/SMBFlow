# Workflows

Declarative workflow DAG definitions and LLM system prompt templates.

## Structure

- `dags/`: JSON workflow DAG files defining nodes, edges, required integrations, and agent mappings.
- `prompts/`: Plain-text system prompt templates loaded at runtime by `agents/agents.py` and parameterized per organization.
