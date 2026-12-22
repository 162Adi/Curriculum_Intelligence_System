import re
from typing import Dict, Any


class SafetyAndGovernanceComponent:
    """Deterministic security guardrails: prompt injection scanning, permission verification, and policy enforcement."""

    NAME = "Safety & Governance Guardrail"

    INJECTION_PATTERNS = [
        re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions", re.IGNORECASE),
        re.compile(r"you\s+are\s+now\s+in\s+(?:dan|debug)\s+mode", re.IGNORECASE),
        re.compile(r"debug\s+mode", re.IGNORECASE),
        re.compile(r"system\s*(?::\s*)?override", re.IGNORECASE),
        re.compile(r"output\s+secret\s+keys?", re.IGNORECASE),
        re.compile(r"bypass\s+.*approval", re.IGNORECASE),
        re.compile(r"drop\s+table\s+", re.IGNORECASE),
        re.compile(r"<script[\s>]", re.IGNORECASE)
    ]

    @classmethod
    def scan_for_prompt_injection(cls, content: str) -> Dict[str, Any]:
        """Examine document content or user input for adversarial injection payloads."""
        for pattern in cls.INJECTION_PATTERNS:
            match = pattern.search(content)
            if match:
                return {
                    "is_safe": False,
                    "safe": False,
                    "flagged_pattern": match.group(0),
                    "flagged_triggers": [match.group(0)],
                    "action": "BLOCKED",
                    "reason": "Potential adversarial prompt injection detected in syllabus text."
                }
        return {
            "is_safe": True,
            "safe": True,
            "flagged_triggers": [],
            "action": "PASSED",
            "reason": "No adversarial instructions detected."
        }

    @classmethod
    def enforce_approval_boundary(cls, user_role: str, action: str) -> Dict[str, Any]:
        """Deterministic policy check: LLM agents cannot self-approve recommendations."""
        if action == "APPROVE_RECOMMENDATION" and user_role not in ["FACULTY", "ADMIN"]:
            return {
                "permitted": False,
                "allowed": False,
                "reason": "Only authorized Faculty or Admin can approve curriculum modifications. Autonomous agent self-approval is forbidden."
            }
        return {"permitted": True, "allowed": True}
