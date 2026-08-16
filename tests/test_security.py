import re
import unittest
from src.security import SecretRedactor, SecurityManager


class TestSecurity(unittest.TestCase):
    def setUp(self):
        self.redactor = SecretRedactor()

    def test_redact_openai_key(self):
        text = "Run command with key sk-1234567890abcdef1234567890"
        redacted = self.redactor.sanitize(text)
        self.assertNotIn("sk-1234567890abcdef1234567890", redacted)
        self.assertIn("[REDACTED_API_KEY:", redacted)

    def test_redact_telegram_token(self):
        text = "Bot token is 123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ123456"
        redacted = self.redactor.sanitize(text)
        self.assertNotIn("123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ123456", redacted)
        self.assertIn("[REDACTED_TELEGRAM_TOKEN:", redacted)

    def test_redact_generic_key_and_token(self):
        samples = [
            'api_key="abcdef1234567890xyz"',
            'access_token: "abcdef1234567890xyz"',
            'secret_key = "abcdef1234567890xyz"',
            'secret-key: \'abcdef1234567890xyz\''
        ]
        for s in samples:
            redacted = self.redactor.sanitize(s)
            self.assertNotIn("abcdef1234567890xyz", redacted)
            self.assertIn("[REDACTED_GENERIC_KEY:", redacted)

    def test_redact_bearer_token(self):
        text = "Authorization: Bearer abcdef1234567890.xyz9876543210"
        redacted = self.redactor.sanitize(text)
        self.assertNotIn("abcdef1234567890.xyz9876543210", redacted)
        self.assertIn("[REDACTED_BEARER_TOKEN:", redacted)

    def test_redact_private_key(self):
        text = "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA0...\n-----END RSA PRIVATE KEY-----"
        redacted = self.redactor.sanitize(text)
        self.assertNotIn("MIIEowIBAAKCAQEA0", redacted)
        self.assertIn("[REDACTED_PRIVATE_KEY:", redacted)

    def test_redact_password_flags(self):
        samples = [
            "gcloud auth login --password='MySecretPassWord123'",
            "mysql -u root -p SuperSecret456",
            "connect password=SecretPassword789"
        ]
        for s in samples:
            redacted = self.redactor.sanitize(s)
            self.assertNotIn("SecretPassWord123", redacted)
            self.assertNotIn("SuperSecret456", redacted)
            self.assertNotIn("SecretPassword789", redacted)
            self.assertIn("[REDACTED_PASSWORD_FLAG:", redacted)

    def test_redact_gemini_and_cloud_keys(self):
        sample_key = "AIza" + "SyD1234567890abcdefghijklmnopqrstuv"
        text = f"Key is {sample_key}"
        redacted = self.redactor.sanitize(text)
        self.assertNotIn(sample_key, redacted)
        self.assertIn("[REDACTED_GEMINI_KEY:", redacted)

    def test_redact_github_pat(self):
        sample_pat = "ghp_" + "1234567890abcdefghijklmnopqrstuvwxyzAB"
        text = f"Token: {sample_pat}"
        redacted = self.redactor.sanitize(text)
        self.assertNotIn(sample_pat, redacted)
        self.assertIn("[REDACTED_GITHUB_PAT:", redacted)

    def test_redact_aws_and_slack_tokens(self):
        sample_aws = "AKIA" + "IOSFODNN7EXAMPLE"
        text1 = f"AWS_ACCESS_KEY_ID={sample_aws}"
        self.assertIn("[REDACTED_AWS_KEY:", self.redactor.sanitize(text1))

        sample_slack = "xoxb-" + "123456789012" + "-" + "1234567890123" + "-" + "abcdefghijklmnopqrstuvwx"
        text2 = f"SLACK_BOT_TOKEN={sample_slack}"
        self.assertIn("[REDACTED_SLACK_TOKEN:", self.redactor.sanitize(text2))

    def test_redact_custom_pattern(self):
        custom = [("my_custom_ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"))]
        custom_redactor = SecretRedactor(custom_patterns=custom)
        text = "User SSN is 123-45-6789"
        redacted = custom_redactor.sanitize(text)
        self.assertNotIn("123-45-6789", redacted)
        self.assertIn("[REDACTED_MY_CUSTOM_SSN:", redacted)

    def test_sanitize_empty_and_non_string(self):
        self.assertEqual(self.redactor.sanitize(""), "")
        self.assertIsNone(self.redactor.sanitize(None))  # type: ignore
        self.assertEqual(self.redactor.sanitize(12345), 12345)  # type: ignore

    def test_security_manager_authorization(self):
        sec = SecurityManager("987654321")
        self.assertTrue(sec.is_authorized("987654321"))
        self.assertTrue(sec.is_authorized(987654321))
        self.assertTrue(sec.is_authorized(" 987654321 "))
        self.assertFalse(sec.is_authorized("111111111"))
        self.assertFalse(sec.is_authorized(111111111))
        self.assertFalse(sec.is_authorized(None))

    def test_security_manager_empty_chat_id(self):
        sec = SecurityManager("")
        self.assertTrue(sec.is_authorized("anything"))
        self.assertTrue(sec.is_authorized(12345))
        self.assertTrue(sec.is_authorized(None))


if __name__ == "__main__":
    unittest.main()
