"""
integrations/google_mcp.py
==========================
Client for Google's official managed remote MCP servers (Streamable HTTP JSON-RPC 2.0).
Uses the user's OAuth 2.0 access token stored in MultiFernet Vault.

Supported Google MCP Endpoints:
- workspacemcp.googleapis.com/mcp/v1  (Workspace Cross-Corpus Search)
- gmailmcp.googleapis.com/mcp/v1      (Gmail MCP)
- drivemcp.googleapis.com/mcp/v1      (Google Drive MCP)
- calendarmcp.googleapis.com/mcp/v1   (Google Calendar MCP)
- docsmcp.googleapis.com/mcp/v1       (Google Docs MCP)
- sheetsmcp.googleapis.com/mcp/v1     (Google Sheets MCP)
- slidesmcp.googleapis.com/mcp/v1     (Google Slides MCP)
"""

from __future__ import annotations

from typing import Any, Optional
import httpx
import structlog

log = structlog.get_logger()

GOOGLE_MCP_ENDPOINTS: dict[str, str] = {
    "google_workspace": "https://workspacemcp.googleapis.com/mcp/v1",
    "gmail": "https://gmailmcp.googleapis.com/mcp/v1",
    "google_drive": "https://drivemcp.googleapis.com/mcp/v1",
    "google_calendar": "https://calendarmcp.googleapis.com/mcp/v1",
    "google_docs": "https://docsmcp.googleapis.com/mcp/v1",
    "google_sheets": "https://sheetsmcp.googleapis.com/mcp/v1",
    "google_slides": "https://slidesmcp.googleapis.com/mcp/v1",
}


class GoogleMCPClient:
    """Lightweight async JSON-RPC 2.0 client for Google managed MCP endpoints."""

    def __init__(self, tool_name: str, access_token: str, timeout: float = 8.0):
        self.tool_name = (tool_name or "").lower().strip()
        self.endpoint = GOOGLE_MCP_ENDPOINTS.get(self.tool_name)
        self.access_token = access_token
        self.timeout = timeout

    @property
    def is_supported(self) -> bool:
        return bool(self.endpoint)

    async def _rpc(self, method: str, params: Optional[dict[str, Any]] = None, req_id: int = 1) -> dict[str, Any]:
        if not self.endpoint:
            raise ValueError(f"No Google MCP endpoint registered for '{self.tool_name}'")
        if not self.access_token:
            raise ValueError("Missing OAuth access token for Google MCP call")

        payload = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
            "params": params or {},
        }
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(self.endpoint, json=payload, headers=headers)
            if resp.status_code != 200:
                raise RuntimeError(f"MCP HTTP {resp.status_code}")
            data = resp.json()
            if "error" in data and data["error"]:
                err = data["error"]
                raise RuntimeError(err.get("message") or str(err))
            return data.get("result") or {}

    async def list_tools(self) -> list[dict[str, Any]]:
        """Discover available MCP tools on the Google managed MCP server."""
        result = await self._rpc("tools/list", {})
        return result.get("tools", [])

    async def call_tool(self, name: str, arguments: Optional[dict[str, Any]] = None) -> Any:
        """Invoke a tool on the Google managed MCP server."""
        return await self._rpc("tools/call", {"name": name, "arguments": arguments or {}}, req_id=2)

    async def probe(self) -> dict[str, Any]:
        """Non-throwing capability probe for health & UI diagnostics."""
        if not self.endpoint:
            return {"mcp_supported": False, "mcp_ready": False, "mcp_tools": []}
        try:
            tools = await self.list_tools()
            return {
                "mcp_supported": True,
                "mcp_ready": True,
                "mcp_endpoint": self.endpoint,
                "mcp_tools": [t.get("name") for t in tools[:8] if isinstance(t, dict) and t.get("name")],
            }
        except Exception as e:
            return {
                "mcp_supported": True,
                "mcp_ready": False,
                "mcp_endpoint": self.endpoint,
                "mcp_tools": [],
                "mcp_note": str(e)[:120],
            }
