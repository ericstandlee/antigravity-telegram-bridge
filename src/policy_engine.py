"""
Policy-as-Code Autonomous Governance Engine for Antigravity Telegram Bridge
=============================================================================
Enables configurable, rule-based autonomous auto-approvals and safety boundaries
for routine low-risk commands (e.g., git status, pytest, npm test).
Supports both policies.json (native) and policies.yaml (if PyYAML is installed).
"""

import os
import re
import json
import logging
from typing import Dict, Any, List, Optional, Tuple

from src.risk_engine import RiskEngine, RiskLevel

logger = logging.getLogger("AntigravityBridge.PolicyEngine")

DEFAULT_POLICY_JSON = {
    "version": "1.1",
    "enabled": True,
    "global_auto_allow": {
        "enabled": False,
        "mode": "guarded",
        "notify_on_auto_allow": True,
        "auto_select_always_allow": True,
        "auto_allow_plans_and_proposals": False,
    },
    "rules": [
        {
            "name": "Safe Repository Status",
            "patterns": [
                "^git (?:status|branch|log|diff|show)\\b"
            ],
            "action": "AUTO_ALLOW",
            "notify": True
        },
        {
            "name": "Standard Test Suites",
            "patterns": [
                "^pytest\\b",
                "^npm test\\b",
                "^cargo test\\b",
                "^go test\\b"
            ],
            "action": "AUTO_ALLOW",
            "notify": True
        },
        {
            "name": "Read-Only Diagnostics",
            "patterns": [
                "^(?:dir|ls|pwd|echo)\\b"
            ],
            "action": "AUTO_ALLOW",
            "notify": False
        }
    ]
}


COMPOUND_SHELL_OPERATORS = (";", "&&", "||", "|", "&", "`", "$(", "\n", "\r")


class PolicyEngine:
    """Evaluates pending actions against user-defined autonomous policies and Global Auto-Allow switch."""

    def __init__(self, policy_path: Optional[str] = None):
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.policy_json_path = os.path.join(base_dir, "policies.json")
        self.policy_yaml_path = os.path.join(base_dir, "policies.yaml")
        self.custom_path = policy_path
        self.enabled: bool = True
        self.rules: List[Dict[str, Any]] = []
        self.risk_engine = RiskEngine()
        self.global_auto_allow: Dict[str, Any] = {
            "enabled": False,
            "mode": "guarded",
            "notify_on_auto_allow": True,
            "auto_select_always_allow": True,
        }
        self.load_policies()

    def load_policies(self):
        """Load policy configuration from disk or create default template if missing."""
        data = None

        # Check explicit custom path if provided
        if self.custom_path:
            if os.path.exists(self.custom_path):
                try:
                    with open(self.custom_path, "r", encoding="utf-8") as f:
                        content = f.read()
                        if self.custom_path.endswith(".yaml") or self.custom_path.endswith(".yml"):
                            try:
                                import yaml
                                data = yaml.safe_load(content)
                            except ImportError:
                                pass
                        if data is None:
                            data = json.loads(content)
                except Exception as e:
                    logger.warning(f"Error loading custom policy {self.custom_path}: {e}")
            if data is None:
                data = DEFAULT_POLICY_JSON
                try:
                    with open(self.custom_path, "w", encoding="utf-8") as f:
                        json.dump(DEFAULT_POLICY_JSON, f, indent=2)
                except Exception as e:
                    logger.warning(f"Could not write default custom policy file: {e}")
        else:
            # Check YAML file if PyYAML is installed
            if os.path.exists(self.policy_yaml_path):
                try:
                    import yaml
                    with open(self.policy_yaml_path, "r", encoding="utf-8") as f:
                        data = yaml.safe_load(f)
                except Exception:
                    pass

            # Check JSON file (built-in standard)
            if data is None and os.path.exists(self.policy_json_path):
                try:
                    with open(self.policy_json_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except Exception as e:
                    logger.warning(f"Error loading policies.json: {e}")

            # If no file exists, initialize default policies.json
            if data is None:
                data = DEFAULT_POLICY_JSON
                try:
                    with open(self.policy_json_path, "w", encoding="utf-8") as f:
                        json.dump(DEFAULT_POLICY_JSON, f, indent=2)
                    logger.info(f"Generated default AutoPilot policy file at {self.policy_json_path}")
                except Exception as e:
                    logger.warning(f"Could not write default policy file: {e}")

        self.enabled = bool(data.get("enabled", True))
        
        gaa = data.get("global_auto_allow") or {}
        self.global_auto_allow = {
            "enabled": bool(gaa.get("enabled", False)),
            "mode": str(gaa.get("mode", "guarded")).lower(),
            "notify_on_auto_allow": bool(gaa.get("notify_on_auto_allow", True)),
            "auto_select_always_allow": bool(gaa.get("auto_select_always_allow", True)),
            "auto_allow_plans_and_proposals": bool(gaa.get("auto_allow_plans_and_proposals", False)),
        }

        raw_rules = data.get("rules", [])
        compiled_rules = []
        for r in raw_rules:
            patterns = [re.compile(p, re.IGNORECASE) for p in r.get("patterns", [])]
            compiled_rules.append({
                "name": r.get("name", "Unnamed Rule"),
                "patterns": patterns,
                "action": r.get("action", "REQUIRE_APPROVAL").upper(),
                "notify": bool(r.get("notify", True)),
            })
        self.rules = compiled_rules
        logger.info(f"Loaded {len(self.rules)} AutoPilot governance rules (Enabled: {self.enabled}, Global Auto-Allow: {self.global_auto_allow['enabled']} [{self.global_auto_allow['mode']}])")

    def load_rules(self):
        """Alias for load_policies for backwards compatibility."""
        self.load_policies()

    def _is_plan_or_proposal(self, event_details: Dict[str, Any]) -> bool:
        """Detect whether an approval event represents an interactive plan, learning proposal, or artifact review."""
        if event_details.get("is_artifact_proposal") or event_details.get("is_plan"):
            return True

        text_to_scan = " ".join([
            str(event_details.get("raw_cmd", "")),
            str(event_details.get("context_details", "")),
            str(event_details.get("context_text", "")),
            str(event_details.get("title", "")),
            str(event_details.get("event_type", "")),
        ]).lower()

        proposal_markers = [
            "learning_proposal",
            "learning proposal",
            "implementation_plan",
            "implementation plan",
            "proceed with plan",
            "proceed-button",
            "comments on artifact",
            "approved this document",
            "user has approved",
            "requestfeedback",
            "artifact review",
            "proposal review",
        ]
        return any(marker in text_to_scan for marker in proposal_markers)

    def set_global_auto_allow(self, enabled: bool, mode: Optional[str] = None) -> Dict[str, Any]:
        """Update Global Auto-Allow switch state and persist to policies.json."""
        self.global_auto_allow["enabled"] = bool(enabled)
        if mode:
            valid_mode = mode.lower().strip()
            if valid_mode in ["guarded", "all", "unrestricted", "safe"]:
                self.global_auto_allow["mode"] = "all" if valid_mode in ["all", "unrestricted"] else "guarded"
        self._persist_policies()
        logger.info(f"Global Auto-Allow switch updated: enabled={self.global_auto_allow['enabled']}, mode={self.global_auto_allow['mode']}")
        return self.get_global_auto_allow()

    def get_global_auto_allow(self) -> Dict[str, Any]:
        """Return a copy of the current Global Auto-Allow state dictionary."""
        return dict(self.global_auto_allow)

    def _persist_policies(self):
        """Save in-memory policy and global_auto_allow state to JSON file."""
        target_path = self.custom_path or self.policy_json_path
        if not target_path or not target_path.endswith(".json"):
            target_path = self.policy_json_path
        try:
            current_data = {}
            if os.path.exists(target_path):
                with open(target_path, "r", encoding="utf-8") as f:
                    current_data = json.load(f)
            current_data["enabled"] = self.enabled
            current_data["global_auto_allow"] = self.global_auto_allow
            with open(target_path, "w", encoding="utf-8") as f:
                json.dump(current_data, f, indent=2)
        except Exception as e:
            logger.warning(f"Could not persist policies to {target_path}: {e}")

    def evaluate(self, event_details: Dict[str, Any]) -> Tuple[str, Optional[str], bool]:
        """
        Evaluate an event against loaded policies and Global Auto-Allow state.
        Returns (action, matched_rule_name, should_notify).
        Actions:
          - 'AUTO_ALLOW': Automatically approved by policy
          - 'REQUIRE_APPROVAL': Standard manual confirmation required
          - 'BLOCK': Proactively denied by policy
        """
        if not self.enabled:
            return "REQUIRE_APPROVAL", None, True

        # CRITICAL SAFETY GUARD: Learning Proposals, Implementation Plans, and Artifact Reviews
        # require deliberate human decision. Auto-Allow is strictly bypassed to protect the user.
        if self._is_plan_or_proposal(event_details):
            if not self.global_auto_allow.get("auto_allow_plans_and_proposals", False):
                logger.warning(
                    f"Plan / Learning Proposal detected ({str(event_details.get('raw_cmd', ''))[:60]}). "
                    "Auto-Allow strictly BYPASSED to ensure human decision."
                )
                return "REQUIRE_APPROVAL", "Human Decision Required (Plan/Proposal)", True

        raw_cmd = (event_details.get("raw_cmd") or "").strip()
        is_compound = any(op in raw_cmd for op in COMPOUND_SHELL_OPERATORS)

        # 1. Evaluate explicit whitelist rules first (with compound operator protection)
        if raw_cmd and not is_compound:
            for rule in self.rules:
                for pattern in rule["patterns"]:
                    if pattern.search(raw_cmd):
                        action = rule["action"]
                        rule_name = rule["name"]
                        notify = rule["notify"]
                        logger.info(f"Policy match: '{raw_cmd[:50]}' -> {action} via rule '{rule_name}'")
                        return action, rule_name, notify

        # 2. Evaluate Global Auto-Allow Switch
        if self.global_auto_allow.get("enabled"):
            mode = self.global_auto_allow.get("mode", "guarded")
            notify = bool(self.global_auto_allow.get("notify_on_auto_allow", True))

            if mode in ["all", "unrestricted"]:
                logger.info(f"Global Auto-Allow (Unrestricted): Auto-approving '{raw_cmd[:50] or 'UI/File Action'}'")
                return "AUTO_ALLOW", "Global Auto-Allow (Unrestricted)", notify

            # Guarded Mode: evaluate risk & block compound shell commands
            if is_compound:
                logger.warning(f"Compound shell syntax detected in Guarded Auto-Allow mode: '{raw_cmd[:50]}'. Requiring manual Telegram approval.")
                return "REQUIRE_APPROVAL", "Compound Shell Syntax Detected", True

            if raw_cmd:
                risk_level, risk_reason = self.risk_engine.evaluate_command(raw_cmd)
                if risk_level == RiskLevel.HIGH:
                    logger.warning(f"High-Risk action detected in Guarded Auto-Allow mode: '{raw_cmd[:50]}' ({risk_reason}). Requiring manual Telegram approval.")
                    return "REQUIRE_APPROVAL", f"High Risk: {risk_reason}", True
                else:
                    logger.info(f"Global Auto-Allow (Guarded): Auto-approving {risk_level.value} risk action '{raw_cmd[:50]}'")
                    return "AUTO_ALLOW", f"Global Auto-Allow ({risk_level.value.title()} Risk)", notify
            else:
                # File review or UI prompt without shell command: safe in guarded mode
                logger.info("Global Auto-Allow (Guarded): Auto-approving UI prompt / File Review")
                return "AUTO_ALLOW", "Global Auto-Allow (File/UI Prompt)", notify

        # Anti-Chaining Sentinel: Compound shell syntax defaults to manual approval
        if is_compound:
            logger.warning(f"Compound shell syntax detected in '{raw_cmd[:50]}'. Forcing manual Telegram approval.")
            return "REQUIRE_APPROVAL", None, True

        return "REQUIRE_APPROVAL", None, True

