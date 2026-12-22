"""
Integration Health and Diagnostics Service for external services and adapters.
"""

from typing import Dict, Any
import httpx
from app.core.config import settings


class IntegrationHealthService:
    """Verifies live availability and credential status for all integrated services."""

    @classmethod
    async def check_all(cls) -> Dict[str, Any]:
        """Perform non-blocking health check of all integrated providers."""
        results = {}

        # 1. Adzuna Job Market API
        if settings.ADZUNA_APP_ID and settings.ADZUNA_APP_KEY:
            results["adzuna"] = {
                "name": "Adzuna Job Market API",
                "status": "CONFIGURED",
                "is_live": False,
                "details": f"Credentials configured for App ID: {settings.ADZUNA_APP_ID[:4]}****"
            }
        else:
            results["adzuna"] = {
                "name": "Adzuna Job Market API",
                "status": "NOT_CONFIGURED",
                "is_live": False,
                "details": "Live job lookup is unavailable. Agents disclose the provenance of any stored snapshot they use."
            }

        # 2. ESCO Skills Taxonomy
        results["esco"] = {
            "name": "ESCO Skills & Occupations Taxonomy",
            "status": "LOCAL",
            "is_live": False,
            "details": "Local taxonomy mapping; not a live ESCO connection."
        }

        # 3. Academic Standards Corpus (ACM / IEEE / AAAI)
        results["academic_corpus"] = {
            "name": "Academic Curriculum Standards Corpus",
            "status": "LOCAL",
            "is_live": False,
            "details": "Stored academic references. Agents disclose missing evidence and unverified citations."
        }

        # 4. LLM Provider
        if settings.LLM_API_KEY or (settings.LLM_PROVIDER == "local" and settings.LLM_BASE_URL):
            results["llm_provider"] = {
                "name": f"LLM Provider ({settings.LLM_PROVIDER.upper()})",
                "status": "CONFIGURED",
                "is_live": False,
                "details": f"Model: {settings.LLM_MODEL}. Credentials configured; availability is verified during execution."
            }
        else:
            results["llm_provider"] = {
                "name": f"LLM Provider ({settings.LLM_PROVIDER.upper()})",
                "status": "NOT_CONFIGURED",
                "is_live": False,
                "details": "Configure LLM_API_KEY and LLM_MODEL. Autonomous analysis will not silently fall back to templates."
            }

        # 5. MCP Server
        try:
            async with httpx.AsyncClient(timeout=1.5) as client:
                resp = await client.get(f"{settings.MCP_SERVER_URL}/health")
                results["mcp_server"] = {
                    "name": "Official Python MCP Server",
                    "status": "CONNECTED" if resp.status_code == 200 else "DEGRADED",
                    "is_live": resp.status_code == 200,
                    "details": f"Endpoint: {settings.MCP_SERVER_URL}"
                }
        except Exception:
            results["mcp_server"] = {
                "name": "Official Python MCP Server",
                "status": "DISCONNECTED",
                "is_live": False,
                "details": f"Server offline at {settings.MCP_SERVER_URL}. Start via: python mcp_server/server.py"
            }

        # 6. OpenClaw Gateway Service
        try:
            async with httpx.AsyncClient(timeout=1.5) as client:
                resp = await client.get(f"{settings.OPENCLAW_GATEWAY_URL}/health")
                results["openclaw_gateway"] = {
                    "name": "OpenClaw Gateway Runtime",
                    "status": "CONNECTED" if resp.status_code == 200 else "DEGRADED",
                    "is_live": resp.status_code == 200,
                    "details": f"Endpoint: {settings.OPENCLAW_GATEWAY_URL}"
                }
        except Exception:
            results["openclaw_gateway"] = {
                "name": "OpenClaw Gateway Runtime",
                "status": "DISCONNECTED",
                "is_live": False,
                "details": f"Gateway service offline at {settings.OPENCLAW_GATEWAY_URL}. Dedicated adapter ready."
            }

        return results
