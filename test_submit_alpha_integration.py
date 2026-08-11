import asyncio
import os
import unittest
from unittest.mock import AsyncMock, patch


os.environ.setdefault("BRAIN_ENABLE_SUBMIT_ALPHA", "false")

import main


class SubmitAlphaIntegrationTests(unittest.TestCase):
    def test_disabled_submission_never_reaches_platform(self):
        platform_call = AsyncMock()

        with patch.object(main.brain_client, "get_alpha_details", platform_call):
            result = asyncio.run(
                main.submit_alpha("dryRunAlpha", "SUBMIT dryRunAlpha")
            )

        self.assertFalse(result["success"])
        self.assertEqual(result["approval"]["code"], "SUBMISSION_DISABLED")
        platform_call.assert_not_awaited()

    def test_invalid_confirmation_never_reaches_platform(self):
        platform_call = AsyncMock()

        with (
            patch.dict(os.environ, {"BRAIN_ENABLE_SUBMIT_ALPHA": "true"}),
            patch.object(main.brain_client, "get_alpha_details", platform_call),
        ):
            result = asyncio.run(main.submit_alpha("dryRunAlpha", "yes"))

        self.assertFalse(result["success"])
        self.assertEqual(
            result["approval"]["code"], "USER_CONFIRMATION_MISMATCH"
        )
        platform_call.assert_not_awaited()

    def test_capabilities_publish_contract_and_submission_state(self):
        with patch.dict(os.environ, {"BRAIN_ENABLE_SUBMIT_ALPHA": "false"}):
            capabilities = asyncio.run(main.get_server_capabilities())

        self.assertEqual(capabilities["interface_version"], "1.0.0")
        self.assertFalse(capabilities["submission_enabled"])
        self.assertIn(
            "submit_alpha",
            {tool["name"] for tool in capabilities["tools"]},
        )


if __name__ == "__main__":
    unittest.main()
