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

logger = logging.getLogger("AntigravityBridge.PolicyEngine")

DEFAULT_POLICY_JSON = {
    "version": "1.0",
    "enabled": True,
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
    """Evaluates pending actions against user-defined autonomous policies."""

    def __init__(self, policy_path: Optional[str] = None):
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.policy_json_path = os.path.join(base_dir, "policies.json")
        self.policy_yaml_path = os.path.join(base_dir, "policies.yaml")
        self.custom_path = policy_path
        self.enabled: bool = True
        self.rules: List[Dict[str, Any]] = []
        self.load_policies()

    def load_policies(self):
        """Load policy configuration from disk or create default template if missing."""
        data = None

        # Check explicit custom path if provided
        if self.custom_path and os.path.exists(self.custom_path):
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

        # Check YAML file if PyYAML is installed
        if data is None and os.path.exists(self.policy_yaml_path):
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
        logger.info(f"Loaded {len(self.rules)} AutoPilot governance rules (Enabled: {self.enabled})")

    def evaluate(self, event_details: Dict[str, Any]) -> Tuple[str, Optional[str], bool]:
        """
        Evaluate an event against loaded policies with compound command protection.
        Returns (action, matched_rule_name, should_notify).
        Actions:
          - 'AUTO_ALLOW': Automatically approved by policy
          - 'REQUIRE_APPROVAL': Standard manual Telegram confirmation required
          - 'BLOCK': Proactively denied by policy
        """
        if not self.enabled:
            return "REQUIRE_APPROVAL", None, True

        raw_cmd = (event_details.get("raw_cmd") or "").strip()
        if not raw_cmd:
            return "REQUIRE_APPROVAL", None, True

        # Anti-Chaining Sentinel: If compound shell operators or subshells are present, require manual approval
        if any(op in raw_cmd for op in COMPOUND_SHELL_OPERATORS):
            logger.warning(f"Compound shell syntax detected in '{raw_cmd[:50]}'. Forcing manual Telegram approval.")
            return "REQUIRE_APPROVAL", None, True

        for rule in self.rules:
            for pattern in rule["patterns"]:
                if pattern.search(raw_cmd):
                    action = rule["action"]
                    rule_name = rule["name"]
                    notify = rule["notify"]
                    logger.info(f"Policy match: '{raw_cmd[:50]}' -> {action} via rule '{rule_name}'")
                    return action, rule_name, notify

        return "REQUIRE_APPROVAL", None, True

