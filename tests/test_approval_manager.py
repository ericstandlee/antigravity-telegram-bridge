import os
import time
import tempfile
import unittest
from src.approval_manager import ApprovalManager, ApprovalStatus, PendingApproval


class TestApprovalManager(unittest.TestCase):
    def setUp(self):
        self.temp_file = os.path.join(tempfile.gettempdir(), f"test_approvals_{time.time()}.json")
        self.mgr = ApprovalManager(default_ttl_seconds=2, state_file=self.temp_file)

    def tearDown(self):
        if os.path.exists(self.temp_file):
            try:
                os.remove(self.temp_file)
            except Exception:
                pass

    def test_create_and_resolve_approval(self):
        msg = {"id": 42, "method": "Antigravity.requestApproval"}
        details = {"event_type": "Test", "context_details": "Test context"}
        approval = self.mgr.create_approval(msg, details)

        self.assertEqual(approval.status, ApprovalStatus.PENDING)
        self.assertEqual(self.mgr.active_pending_count(), 1)
        self.assertFalse(approval.is_expired)
        self.assertGreater(approval.remaining_ttl, 0)
        self.assertEqual(approval.cdp_id, 42)

        resolved = self.mgr.resolve_approval(approval.event_id, approved=True)
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.status, ApprovalStatus.APPROVED)
        self.assertEqual(self.mgr.active_pending_count(), 0)
        self.assertFalse(resolved.is_expired)

    def test_infinite_ttl_never_expires(self):
        # When ttl is 0, approval should be infinite and never expire
        msg = {"id": 202}
        details = {"event_type": "Infinite TTL Test"}
        infinite_mgr = ApprovalManager(default_ttl_seconds=0, state_file=self.temp_file)
        approval = infinite_mgr.create_approval(msg, details)

        self.assertFalse(approval.is_expired)
        self.assertEqual(approval.remaining_ttl, 999999)
        self.assertEqual(infinite_mgr.active_pending_count(), 1)

    def test_approval_persistence_across_instances(self):
        msg = {"id": 303}
        details = {"event_type": "Persisted Test", "action": "allow_edit"}
        app1 = self.mgr.create_approval(msg, details, ttl_seconds=0)

        # Create a second manager instance reading the same state file
        mgr2 = ApprovalManager(default_ttl_seconds=0, state_file=self.temp_file)
        app2 = mgr2.get_approval(app1.event_id)

        self.assertIsNotNone(app2)
        self.assertEqual(app2.event_id, app1.event_id)
        self.assertEqual(app2.details.get("action"), "allow_edit")
        self.assertEqual(app2.status, ApprovalStatus.PENDING)

    def test_approval_ttl_expiration(self):
        msg = {"id": 101}
        details = {"event_type": "Expiring Test"}
        approval = self.mgr.create_approval(msg, details, ttl_seconds=1)

        self.assertLessEqual(approval.remaining_ttl, 1)
        time.sleep(1.1)

        self.assertTrue(approval.is_expired)
        self.assertEqual(approval.remaining_ttl, 0)

        fetched = self.mgr.get_approval(approval.event_id)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.status, ApprovalStatus.EXPIRED)
        self.assertEqual(self.mgr.active_pending_count(), 0)

    def test_resolve_with_feedback(self):
        msg = {"id": 55}
        details = {"event_type": "Feedback Test"}
        approval = self.mgr.create_approval(msg, details)

        resolved = self.mgr.resolve_approval(approval.event_id, approved=False, feedback="Use flag --force")
        self.assertEqual(resolved.status, ApprovalStatus.DENIED)
        self.assertEqual(resolved.feedback, "Use flag --force")

    def test_resolve_nonexistent_approval(self):
        result = self.mgr.resolve_approval("non-existent-id", approved=True)
        self.assertIsNone(result)

    def test_get_nonexistent_approval(self):
        result = self.mgr.get_approval("unknown-id")
        self.assertIsNone(result)

    def test_resolve_already_resolved_approval(self):
        msg = {"id": 88}
        details = {"event_type": "Double Resolve Test"}
        approval = self.mgr.create_approval(msg, details)

        # First resolution: Approve
        res1 = self.mgr.resolve_approval(approval.event_id, approved=True)
        self.assertEqual(res1.status, ApprovalStatus.APPROVED)

        # Second resolution attempt: Should not change status
        res2 = self.mgr.resolve_approval(approval.event_id, approved=False, feedback="Too late")
        self.assertEqual(res2.status, ApprovalStatus.APPROVED)
        self.assertIsNone(res2.feedback)

    def test_clean_expired(self):
        msg1 = {"id": 1}
        msg2 = {"id": 2}
        app1 = self.mgr.create_approval(msg1, {"name": "app1"}, ttl_seconds=1)
        app2 = self.mgr.create_approval(msg2, {"name": "app2"}, ttl_seconds=10)

        time.sleep(1.1)

        expired_list = self.mgr.clean_expired()
        self.assertEqual(len(expired_list), 1)
        self.assertEqual(expired_list[0].event_id, app1.event_id)
        self.assertEqual(expired_list[0].status, ApprovalStatus.EXPIRED)
        self.assertEqual(self.mgr.active_pending_count(), 1)

    def test_clear_all(self):
        self.mgr.create_approval({"id": 1}, {})
        self.mgr.create_approval({"id": 2}, {})
        self.mgr.create_approval({"id": 3}, {})
        self.assertEqual(len(self.mgr.pending_approvals), 3)

        self.mgr.clear_all()
        self.assertEqual(len(self.mgr.pending_approvals), 0)
        self.assertEqual(self.mgr.active_pending_count(), 0)


if __name__ == "__main__":
    unittest.main()

