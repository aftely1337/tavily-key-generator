import importlib
import os
import unittest
from unittest import mock

import config
from config import is_placeholder_env_value


class PlaceholderConfigTests(unittest.TestCase):
    def test_declares_yydsmail_placeholder_entries(self) -> None:
        self.assertIn("YYDSMAIL_API_URL", config.PLACEHOLDER_ENV_VALUES)
        self.assertIn("https://your-yydsmail-api.example.com/v1", config.PLACEHOLDER_ENV_VALUES["YYDSMAIL_API_URL"])
        self.assertIn("YYDSMAIL_API_KEY", config.PLACEHOLDER_ENV_VALUES)
        self.assertIn("replace-with-your-yydsmail-api-key", config.PLACEHOLDER_ENV_VALUES["YYDSMAIL_API_KEY"])

    def test_detects_example_placeholders(self) -> None:
        self.assertTrue(is_placeholder_env_value("EMAIL_API_URL", "https://your-mail-api.example.com"))
        self.assertTrue(is_placeholder_env_value("EMAIL_API_TOKEN", "replace-with-your-token"))
        self.assertTrue(is_placeholder_env_value("EMAIL_DOMAIN", "example.com"))
        self.assertTrue(is_placeholder_env_value("EMAIL_DOMAINS", "example.org"))
        self.assertTrue(
            is_placeholder_env_value("YYDSMAIL_API_URL", "https://your-yydsmail-api.example.com/v1")
        )
        self.assertTrue(
            is_placeholder_env_value("YYDSMAIL_API_KEY", "replace-with-your-yydsmail-api-key")
        )
        self.assertTrue(is_placeholder_env_value("SERVER_URL", "https://your-server.example.com"))
        self.assertTrue(is_placeholder_env_value("SERVER_ADMIN_PASSWORD", "replace-with-your-admin-password"))

    def test_allows_real_values(self) -> None:
        self.assertFalse(is_placeholder_env_value("EMAIL_API_URL", "https://mail.nashome.me"))
        self.assertFalse(is_placeholder_env_value("EMAIL_API_TOKEN", "abc123-real-token"))
        self.assertFalse(is_placeholder_env_value("EMAIL_DOMAIN", "nashome.me"))
        self.assertFalse(is_placeholder_env_value("YYDSMAIL_API_URL", "https://maliapi.215.im/v1"))
        self.assertFalse(is_placeholder_env_value("YYDSMAIL_API_KEY", "sk-live-123456"))
        self.assertFalse(is_placeholder_env_value("SERVER_URL", "https://search.hunters.works"))
        self.assertFalse(is_placeholder_env_value("SERVER_ADMIN_PASSWORD", "Jelly120425"))

    def test_yydsmail_provider_defaults(self) -> None:
        with mock.patch("pathlib.Path.exists", return_value=False), mock.patch(
            "pathlib.Path.read_text", side_effect=AssertionError("config reload should not read .env in this test")
        ), mock.patch.dict(
            os.environ,
            {"EMAIL_PROVIDER": "yydsmail"},
            clear=True,
        ):
            reloaded = importlib.reload(config)
            self.assertIn("yydsmail", reloaded.SUPPORTED_EMAIL_PROVIDERS)
            self.assertEqual("yydsmail", reloaded.EMAIL_PROVIDER)
            self.assertEqual("https://maliapi.215.im/v1", reloaded.YYDSMAIL_API_URL)
            self.assertEqual("", reloaded.YYDSMAIL_API_KEY)
        importlib.reload(config)


if __name__ == "__main__":
    unittest.main()
