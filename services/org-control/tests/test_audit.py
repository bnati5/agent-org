from datetime import UTC, datetime
from unittest import TestCase
from unittest.mock import MagicMock, mock_open

from org_control.audit import AuditLogger, contains_secret_like_text, redact_text, redact_value
from org_control.config import Settings
from org_control.models import AuditRecord


class AuditTests(TestCase):
    def test_text_detection_and_redaction_agree(self):
        for text in (
            '{"apiKey": "first marker"}',
            r'password="first \"marker\""',
            "Bearer marker+/=",
            "Authorization: Basic marker==",
            "Cookie: one=value; two=marker",
            "https://user:marker@example.org/",
            "X-Agent-Org-Human-Token: marker",
            "DefaultEndpointsProtocol=https;AccountName=test;AccountKey=marker==;",
            "SharedAccessSignature=sv=test&sig=marker",
            '{"type":"service_account","private_key":"marker with spaces"}',
            "eyJtest.eyJmarker.test",
            "postgresql://test:marker@example.org/db",
            "mysql://test:marker@example.org/db",
        ):
            with self.subTest(text=text):
                self.assertTrue(contains_secret_like_text(text))
                self.assertNotIn("marker", redact_text(text))

    def test_access_key_identifier(self):
        self.assertEqual(redact_text("AKIA" + "A" * 16), "[redacted]")

    def test_nested_keys_mask_entire_values_without_changing_operational_fields(self):
        for key in ("Authorization", "X-Agent-Org-Token", "clientSecret", "api_key", "password", "Cookie"):
            with self.subTest(key=key):
                data = {"items": [({key: {"value": 123}},)], "token_count": 3, "session_id": "run"}
                self.assertEqual(
                    redact_value(data),
                    {"items": [({key: "[redacted]"},)], "token_count": 3, "session_id": "run"},
                )

    def test_write_and_legacy_read_are_sanitized(self):
        logger = AuditLogger(Settings(org_control_gateway_token="marker", human_approval_token="marker-long"))
        logger.audit_dir = MagicMock()
        path = logger.audit_dir.__truediv__.return_value
        path.open = mock_open()
        record = AuditRecord(
            request_id="token=marker", timestamp=datetime.now(UTC), event_type="policy_block",
            from_agent="worker", to_agent="control", department="general", allowed=False,
            reason="marker-long", message_summary="marker", metadata={"marker": "marker", "password": 123},
        )
        safe = logger.write(record)
        self.assertEqual(safe.reason, "[redacted]")
        self.assertEqual(safe.metadata["password"], "[redacted]")
        self.assertNotIn("marker", path.open().write.call_args.args[0])
        logger.audit_dir.glob.return_value = [path]
        path.open = mock_open(read_data=record.model_dump_json() + "\n")
        self.assertEqual(logger.get_records(record.request_id), [safe])
