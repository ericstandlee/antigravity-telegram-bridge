"""
Unit tests for RollbackManager
"""

import os
import subprocess
import pytest
from src.rollback_manager import RollbackManager


def test_rollback_manager_initialization():
    manager = RollbackManager()
    assert manager.snapshots == {}
    assert manager.history == []


def test_rollback_manager_git_repo(tmp_path):
    repo_dir = tmp_path / "test_repo"
    repo_dir.mkdir()
    
    # Initialize a git repo
    subprocess.run(["git", "init"], cwd=str(repo_dir), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(repo_dir), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Test Agent"], cwd=str(repo_dir), capture_output=True, check=True)
    
    # Create an initial file and commit
    f1 = repo_dir / "file.txt"
    f1.write_text("initial content", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=str(repo_dir), capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "initial commit"], cwd=str(repo_dir), capture_output=True, check=True)
    
    manager = RollbackManager()
    snapshot_hash = manager.create_snapshot("evt_123", str(repo_dir), "pre-test snapshot")
    assert snapshot_hash is not None
    assert "evt_123" in manager.snapshots
    
    # Modify file
    f1.write_text("modified content", encoding="utf-8")
    assert f1.read_text(encoding="utf-8") == "modified content"
    
    # Rollback
    success, msg = manager.rollback("evt_123", str(repo_dir))
    assert success is True
    assert f1.read_text(encoding="utf-8") == "initial content"
