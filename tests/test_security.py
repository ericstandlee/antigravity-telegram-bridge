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
    def test_redact_modern_project_keys_and_tokens(self):
        # OpenAI Project Key
        sk_proj = "sk-proj-" + "1234567890abcdefghijklmnopqrstuvwxyz1234567890ABCDEF"
        text1 = f"API Key: {sk_proj}"
        self.assertIn("[REDACTED_OPENAI_PROJECT_KEY:", self.redactor.sanitize(text1))

        # Anthropic Key
        sk_ant = "sk-ant-" + "api03-1234567890abcdefghijklmnopqrstuvwxyz"
        text2 = f"ANTHROPIC_API_KEY={sk_ant}"
        self.assertIn("[REDACTED_ANTHROPIC_KEY:", self.redactor.sanitize(text2))

        # HuggingFace Token
        hf = "hf_" + "abcdefghijklmnopqrstuvwxyz12345678"
        text3 = f"HF_TOKEN={hf}"
        self.assertIn("[REDACTED_HUGGINGFACE_TOKEN:", self.redactor.sanitize(text3))

        # JWT Token
        jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgN_dummy_signature_12345"
        text4 = f"Authorization: Bearer {jwt}"
        self.assertIn("[REDACTED_JWT_TOKEN:", self.redactor.sanitize(text4))

        # Database URI
        db_uri = "postgres://admin:SuperSecretP@ss123@db.internal.net:5432/proddb"
        text5 = f"DATABASE_URL={db_uri}"
        self.assertIn("[REDACTED_DATABASE_URI:", self.redactor.sanitize(text5))

    def test_shannon_entropy_calculation(self):
        low_entropy = "aaaaaaaaaaaaaaaa"
        high_entropy = "4f8a2b9c7e1d0f3a8b"
        self.assertAlmostEqual(SecretRedactor.calculate_shannon_entropy(low_entropy), 0.0)
        self.assertGreater(SecretRedactor.calculate_shannon_entropy(high_entropy), 3.0)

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

    def test_entropy_sanitization(self):
        # Test that high-entropy zero-day raw key is redacted
        high_entropy_token = "4f8a2b9c7e1d0f3a8b2c4d6e9f1a0b3c"
        text = f"API_SECRET={high_entropy_token}"
        redacted = self.redactor.sanitize(text)
        self.assertNotIn(high_entropy_token, redacted)
        self.assertIn("[REDACTED_ENTROPY_SECRET:", redacted)

    def test_hmac_callback_signatures(self):
        sec = SecurityManager("123456789")
        sig = sec.generate_callback_signature("approve", "evt_12345")
        self.assertTrue(sec.verify_callback_signature("approve", "evt_12345", sig))
        self.assertFalse(sec.verify_callback_signature("deny", "evt_12345", sig))
        self.assertFalse(sec.verify_callback_signature("approve", "evt_99999", sig))
        self.assertFalse(sec.verify_callback_signature("approve", "evt_12345", "invalid_sig"))
        self.assertFalse(sec.verify_callback_signature("approve", "evt_12345", ""))

    def test_hardened_hmac_with_secret(self):
        sec1 = SecurityManager(allowed_chat_id="123456789", secret_key="bot_token_secret_A")
        sec2 = SecurityManager(allowed_chat_id="123456789", secret_key="bot_token_secret_B")
        sig1 = sec1.generate_callback_signature("approve", "evt_12345")
        sig2 = sec2.generate_callback_signature("approve", "evt_12345")

        self.assertNotEqual(sig1, sig2)
        self.assertTrue(sec1.verify_callback_signature("approve", "evt_12345", sig1))
        self.assertFalse(sec2.verify_callback_signature("approve", "evt_12345", sig1))

    def test_redact_modern_ai_keys(self):
        # Pinecone
        pinecone_key = "pcsk_" + "1234567890abcdefghijklmnopqrstuvwxyz123456"
        redacted1 = self.redactor.sanitize(f"PINECONE_API_KEY={pinecone_key}")
        self.assertNotIn(pinecone_key, redacted1)
        self.assertIn("[REDACTED_PINECONE_KEY:", redacted1)

        # Replicate
        replicate_key = "r8_" + "1234567890abcdefghijklmnopqrstuv"
        redacted2 = self.redactor.sanitize(f"REPLICATE_API_TOKEN={replicate_key}")
        self.assertNotIn(replicate_key, redacted2)
        self.assertIn("[REDACTED_REPLICATE_TOKEN:", redacted2)

        # Perplexity
        pplx_key = "pplx-" + "1234567890abcdefghijklmnopqrstuvwxyz1234"
        redacted3 = self.redactor.sanitize(f"PPLX_API_KEY={pplx_key}")
        self.assertNotIn(pplx_key, redacted3)
        self.assertIn("[REDACTED_PERPLEXITY_KEY:", redacted3)

        # Cohere
        cohere_str = "co_api_key = 'abcdefghijklmnopqrstuvwxyz1234567890'"
        redacted4 = self.redactor.sanitize(cohere_str)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz1234567890", redacted4)
        self.assertIn("[REDACTED_COHERE_KEY:", redacted4)

    def test_portal_security_validators(self):
        from portal.server import is_trusted_origin, validate_policies_schema

        # Origin verification
        self.assertTrue(is_trusted_origin("http://127.0.0.1:8060"))
        self.assertTrue(is_trusted_origin("http://localhost:8060"))
        self.assertTrue(is_trusted_origin("http://[::1]:8060"))
        self.assertTrue(is_trusted_origin(None))
        self.assertTrue(is_trusted_origin(""))
        self.assertFalse(is_trusted_origin("https://evil-attacker.com"))
        self.assertFalse(is_trusted_origin("http://192.168.1.50:8060"))

        # Policy schema validation
        valid_payload = {
            "version": "1.1",
            "enabled": True,
            "global_auto_allow": {"enabled": True, "mode": "guarded"},
            "rules": [
                {"name": "Safe Git", "patterns": ["^git status\\b"], "action": "AUTO_ALLOW"}
            ]
        }
        ok, err = validate_policies_schema(valid_payload)
        self.assertTrue(ok, err)

        # Invalid payloads
        self.assertFalse(validate_policies_schema("not_a_dict")[0])
        self.assertFalse(validate_policies_schema({"enabled": "not_a_bool"})[0])
        self.assertFalse(validate_policies_schema({"rules": [{"name": "bad", "patterns": ["[unclosed_regex"]}]})[0])
        self.assertFalse(validate_policies_schema({"global_auto_allow": {"mode": "invalid_mode"}})[0])


if __name__ == "__main__":
    unittest.main()


