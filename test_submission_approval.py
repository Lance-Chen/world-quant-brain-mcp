import os
import unittest
from unittest.mock import patch

from submission_approval import required_confirmation, validate_submission_approval


class SubmissionApprovalTests(unittest.TestCase):
    def test_disabled_server_rejects_even_matching_confirmation(self):
        alpha_id = "abc123"
        with patch.dict(os.environ, {"BRAIN_ENABLE_SUBMIT_ALPHA": "false"}, clear=False):
            result = validate_submission_approval(alpha_id, required_confirmation(alpha_id))
        self.assertFalse(result["allowed"])
        self.assertEqual(result["code"], "SUBMISSION_DISABLED")

    def test_missing_confirmation_is_rejected(self):
        with patch.dict(os.environ, {"BRAIN_ENABLE_SUBMIT_ALPHA": "true"}, clear=False):
            result = validate_submission_approval("abc123", "")
        self.assertFalse(result["allowed"])
        self.assertEqual(result["code"], "USER_CONFIRMATION_REQUIRED")

    def test_confirmation_for_another_alpha_is_rejected(self):
        with patch.dict(os.environ, {"BRAIN_ENABLE_SUBMIT_ALPHA": "true"}, clear=False):
            result = validate_submission_approval("abc123", required_confirmation("other456"))
        self.assertFalse(result["allowed"])
        self.assertEqual(result["code"], "USER_CONFIRMATION_MISMATCH")

    def test_exact_confirmation_for_enabled_server_is_allowed(self):
        alpha_id = "abc123"
        with patch.dict(os.environ, {"BRAIN_ENABLE_SUBMIT_ALPHA": "true"}, clear=False):
            result = validate_submission_approval(alpha_id, required_confirmation(alpha_id))
        self.assertTrue(result["allowed"])
        self.assertEqual(result["code"], "USER_CONFIRMED")


if __name__ == "__main__":
    unittest.main()
