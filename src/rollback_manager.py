"""
Rollback & Pre-Approval Git Snapshot Sentinel
==============================================
Creates isolated pre-execution Git snapshots prior to applying file reviews
or high-risk operations, enabling 1-tap mobile rollback and undo.
"""

import os
import sys
import time
import logging
import subprocess
from typing import Dict, Any, Optional, List

logger = logging.getLogger("AntigravityBridge.RollbackManager")


class SnapshotRecord:
    def __init__(self, event_id: str, workspace_path: str, stash_hash: str, description: str = ""):
        self.event_id = event_id
        self.workspace_path = workspace_path
        self.stash_hash = stash_hash
        self.description = description
        self.timestamp = time.time()


class RollbackManager:
    """Manages workspace snapshots and rollback operations."""

    def __init__(self):
        self.snapshots: Dict[str, SnapshotRecord] = {}
        self.history: List[str] = []

    def create_snapshot(self, event_id: str, workspace_path: str, description: str = "") -> Optional[str]:
        """Create a git stash snapshot of the workspace before action execution."""
        if not workspace_path or not os.path.exists(workspace_path):
            return None

        win_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if sys.platform == "win32" else 0
        try:
            # Check if git repository
            res = subprocess.run(
                ["git", "rev-parse", "--is-inside-work-tree"],
                cwd=workspace_path,
                capture_output=True,
                text=True,
                timeout=5.0,
                creationflags=win_flags,
            )
            if res.returncode != 0:
                return None

            # Create an untracked stash commit without modifying working tree
            stash_res = subprocess.run(
                ["git", "stash", "create"],
                cwd=workspace_path,
                capture_output=True,
                text=True,
                timeout=5.0,
                creationflags=win_flags,
            )
            stash_hash = stash_res.stdout.strip()
            if not stash_hash:
                # If working tree was clean, record HEAD commit hash
                head_res = subprocess.run(
                    ["git", "rev-parse", "HEAD"],
                    cwd=workspace_path,
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                    creationflags=win_flags,
                )
                stash_hash = head_res.stdout.strip()

            if stash_hash:
                record = SnapshotRecord(
                    event_id=event_id,
                    workspace_path=workspace_path,
                    stash_hash=stash_hash,
                    description=description,
                )
                self.snapshots[event_id] = record
                self.history.append(event_id)
                logger.info(f"Created pre-execution snapshot [{event_id}] for {workspace_path} (Hash: {stash_hash[:8]})")
                return stash_hash

        except Exception as e:
            logger.warning(f"Failed to create rollback snapshot for {workspace_path}: {e}")

        return None

    def rollback(self, event_id: Optional[str] = None, workspace_path: Optional[str] = None) -> tuple[bool, str]:
        """Restore workspace to pre-action snapshot."""
        target_id = event_id
        if not target_id and self.history:
            target_id = self.history[-1]

        if not target_id or target_id not in self.snapshots:
            return False, "No snapshot found to restore."

        record = self.snapshots[target_id]
        ws_path = workspace_path or record.workspace_path

        if not ws_path or not os.path.exists(ws_path):
            return False, f"Workspace path does not exist: {ws_path}"

        win_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if sys.platform == "win32" else 0
        try:
            # Revert tracked files using git checkout
            logger.info(f"Executing rollback to snapshot [{target_id}] ({record.stash_hash[:8]}) in {ws_path}")
            res = subprocess.run(
                ["git", "checkout", record.stash_hash, "--", "."],
                cwd=ws_path,
                capture_output=True,
                text=True,
                timeout=10.0,
                creationflags=win_flags,
            )
            if res.returncode == 0:
                # Also clean any newly created untracked files
                try:
                    subprocess.run(
                        ["git", "clean", "-fd"],
                        cwd=ws_path,
                        capture_output=True,
                        text=True,
                        timeout=5.0,
                        creationflags=win_flags,
                    )
                except Exception:
                    pass
                return True, f"Successfully restored workspace to pre-action snapshot [{target_id}]."
            else:
                return False, f"Git restore error: {res.stderr.strip()}"
        except Exception as e:
            return False, f"Rollback exception: {e}"


