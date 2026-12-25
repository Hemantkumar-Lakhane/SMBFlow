# Integrations

External OAuth 2.0 service connectors and encrypted credential storage.

## Structure

- `connectors.py`: Live connectors for Google Workspace (Gmail, Calendar, Meet, Drive, Docs, Sheets), Slack, LinkedIn, HubSpot, and Recall.ai.
- `key_vault.py`: MultiFernet encryption/decryption for per-organization OAuth tokens and API secrets.
- `audit_service.py`: Structured audit logging for integration access and token operations.
- `tool_registry_builder.py`: Builds tool schemas exposed to workflow agents.
