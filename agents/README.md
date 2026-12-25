# Agents

Multi-agent execution classes for Isolate workflows.

## Structure

- `base_agent.py`: Shared agent base class handling `LLMRouter` calls, structured JSON parsing, tool invocations, and error handling.
- `agents.py`: Specialized workflow agents (`ResearchAgent`, `ReasoningAgent`, `DraftingAgent`, `VerificationAgent`, `ExecutionAgent`, `MemoryAgent`) that load system prompts from `workflows/prompts/`.
