import unittest
from src.risk_engine import RiskEngine, RiskLevel


class TestRiskEngine(unittest.TestCase):
    def setUp(self):
        self.engine = RiskEngine()

    # HIGH RISK TESTS
    def test_high_risk_rm_rf(self):
        cmd = "rm -rf /var/db/data"
        level, reason = self.engine.evaluate_command(cmd)
        self.assertEqual(level, RiskLevel.HIGH)
        self.assertIn("Recursive file/directory deletion", reason)

    def test_high_risk_del_f_rd_s(self):
        commands = [
            "del -f -r testdir",
            "rd -r C:\\Windows\\Temp",
            "rmdir -rf old_data",
            "unlink -r link_target"
        ]
        for cmd in commands:
            level, reason = self.engine.evaluate_command(cmd)
            self.assertEqual(level, RiskLevel.HIGH, f"Failed for {cmd}")

    def test_high_risk_disk_format_dd(self):
        commands = [
            "format D: /FS:NTFS",
            "mkfs -t ext4 /dev/sda1",
            "dd if=/dev/zero of=/dev/sdb",
            "fdisk /dev/nvme0n1"
        ]
        for cmd in commands:
            level, reason = self.engine.evaluate_command(cmd)
            self.assertEqual(level, RiskLevel.HIGH, f"Failed for {cmd}")
            self.assertIn("disk format", reason)

    def test_high_risk_drop_table_schema_view(self):
        commands = [
            "DROP TABLE users CASCADE;",
            "DROP DATABASE production;",
            "TRUNCATE TABLE audit_logs;",
            "DROP SCHEMA public CASCADE;",
            "DROP VIEW user_summary;"
        ]
        for cmd in commands:
            level, reason = self.engine.evaluate_command(cmd)
            self.assertEqual(level, RiskLevel.HIGH, f"Failed for {cmd}")
            self.assertIn("Destructive database schema operation", reason)

    def test_high_risk_delete_without_where(self):
        cmd = "DELETE FROM customer_orders"
        level, reason = self.engine.evaluate_command(cmd)
        self.assertEqual(level, RiskLevel.HIGH)
        self.assertIn("Unbounded database delete", reason)

    def test_high_risk_force_push_and_reset(self):
        commands = [
            "git push origin main --force",
            "git push -u origin feature --force",
            "git reset --hard HEAD~1",
            "git clean -f"
        ]
        for cmd in commands:
            level, reason = self.engine.evaluate_command(cmd)
            self.assertEqual(level, RiskLevel.HIGH, f"Failed for {cmd}")

    def test_high_risk_permissions_and_system(self):
        commands = [
            "chmod 777 run.sh",
            "chown root /app",
            "sudo su",
            "netsh advfirewall set allprofiles state off",
            "iptables -F"
        ]
        for cmd in commands:
            level, reason = self.engine.evaluate_command(cmd)
            self.assertEqual(level, RiskLevel.HIGH, f"Failed for {cmd}")

    def test_high_risk_reading_secrets(self):
        commands = [
            "cat .env",
            "type .env",
            "Get-Content .env",
            "cat ~/.ssh/id_rsa",
            "type cert.pem",
            "cat credentials.json"
        ]
        for cmd in commands:
            level, reason = self.engine.evaluate_command(cmd)
            self.assertEqual(level, RiskLevel.HIGH, f"Failed for {cmd}")
            self.assertIn("Reading sensitive credentials", reason)

    # MEDIUM RISK TESTS
    def test_medium_risk_package_managers(self):
        commands = [
            "pip install pandas",
            "npm install react",
            "yarn install",
            "cargo install ripgrep",
            "go install github.com/user/tool@latest",
            "nuget install Microsoft.Data.SqlClient"
        ]
        for cmd in commands:
            level, reason = self.engine.evaluate_command(cmd)
            self.assertEqual(level, RiskLevel.MEDIUM, f"Failed for {cmd}")
            self.assertIn("package installation", reason)

    def test_medium_risk_git_state_changes(self):
        commands = [
            "git commit -m 'feat: update code'",
            "git push origin main",
            "git checkout feature/test"
        ]
        for cmd in commands:
            level, reason = self.engine.evaluate_command(cmd)
            self.assertEqual(level, RiskLevel.MEDIUM, f"Failed for {cmd}")
            self.assertIn("Repository state change", reason)

    def test_medium_risk_process_termination(self):
        commands = [
            "kill -9 1234",
            "taskkill /F /PID 5678",
            "pkill -f node"
        ]
        for cmd in commands:
            level, reason = self.engine.evaluate_command(cmd)
            self.assertEqual(level, RiskLevel.MEDIUM, f"Failed for {cmd}")
            self.assertIn("Terminating running system process", reason)

    def test_medium_risk_inline_evaluations(self):
        commands = [
            "python -c 'import sys; print(sys.version)'",
            "node -e 'console.log(process.pid)'",
            "bash -c 'echo test'",
            "powershell -c 'Get-Process'"
        ]
        for cmd in commands:
            level, reason = self.engine.evaluate_command(cmd)
            self.assertEqual(level, RiskLevel.MEDIUM, f"Failed for {cmd}")
            self.assertIn("Inline script code execution", reason)

    # LOW RISK & EDGE CASES
    def test_low_risk_commands(self):
        commands = [
            "ls -la src/",
            "dir",
            "cat README.md",
            "git status",
            "pytest tests/",
            "echo 'Hello World'",
            "DELETE FROM users WHERE id = 123;"
        ]
        for cmd in commands:
            level, reason = self.engine.evaluate_command(cmd)
            self.assertEqual(level, RiskLevel.LOW, f"Failed for {cmd}")

    def test_evaluate_command_empty_or_non_string(self):
        level, reason = self.engine.evaluate_command("")
        self.assertEqual(level, RiskLevel.LOW)

        level, reason = self.engine.evaluate_command(None)  # type: ignore
        self.assertEqual(level, RiskLevel.LOW)

        level, reason = self.engine.evaluate_command(12345)  # type: ignore
        self.assertEqual(level, RiskLevel.LOW)

    def test_evaluate_event_badges(self):
        # High Risk Event
        event_high = {"event_type": "Terminal Command Execution", "raw_cmd": "rm -rf ."}
        level, badge, reason = self.engine.evaluate_event(event_high)
        self.assertEqual(level, RiskLevel.HIGH)
        self.assertIn("🔴 <b>HIGH RISK ACTION</b>", badge)

        # Medium Risk Event
        event_med = {"event_type": "Terminal Command Execution", "raw_cmd": "pip install numpy"}
        level, badge, reason = self.engine.evaluate_event(event_med)
        self.assertEqual(level, RiskLevel.MEDIUM)
        self.assertIn("🟡 <b>MEDIUM RISK ACTION</b>", badge)

        # Low Risk Event
        event_low = {"event_type": "File Modification Request", "raw_cmd": "modify_file app.py"}
        level, badge, reason = self.engine.evaluate_event(event_low)
        self.assertEqual(level, RiskLevel.LOW)
        self.assertIn("🟢 <b>LOW RISK ACTION</b>", badge)


if __name__ == "__main__":
    unittest.main()
