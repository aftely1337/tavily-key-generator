import importlib
import io
import sys
import unittest
from unittest.mock import patch

import mail_provider


class StrictEncodingStream:
    def __init__(self, encoding: str) -> None:
        self.encoding = encoding
        self._buffer = io.StringIO()

    def write(self, text: str) -> int:
        text.encode(self.encoding)
        self._buffer.write(text)
        return len(text)

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False

    def getvalue(self) -> str:
        return self._buffer.getvalue()


def _import_run_with_stubbed_bootstrap():
    sys.modules.pop("run", None)
    with (
        patch("os.execv"),
        patch("subprocess.check_call", return_value=0),
        patch("os.path.exists", return_value=True),
    ):
        return importlib.import_module("run")


class ConsoleCompatibilityTests(unittest.TestCase):
    def tearDown(self) -> None:
        sys.modules.pop("run", None)

    def test_safe_print_preserves_unicode_on_utf8_stream(self) -> None:
        console_utils = importlib.import_module("console_utils")
        stream = StrictEncodingStream("utf-8")

        console_utils.safe_print("✅ 邮箱", file=stream, end="")

        self.assertEqual("✅ 邮箱", stream.getvalue())

    def test_safe_print_downgrades_emoji_for_gbk_stream(self) -> None:
        console_utils = importlib.import_module("console_utils")
        stream = StrictEncodingStream("gbk")

        console_utils.safe_print("✅ 邮箱", file=stream, end="")

        self.assertEqual("[OK] 邮箱", stream.getvalue())

    def test_mail_provider_create_email_is_gbk_safe(self) -> None:
        stream = StrictEncodingStream("gbk")

        with (
            patch.object(mail_provider, "EMAIL_PROVIDER", "yydsmail"),
            patch.object(mail_provider, "rand_str", return_value="passab"),
            patch.object(mail_provider.random, "randint", return_value=321),
            patch.object(mail_provider, "_create_yydsmail_mailbox", return_value="issued@mail.test"),
            patch("sys.stdout", stream),
        ):
            email, password = mail_provider.create_email(service="tavily")

        self.assertEqual("issued@mail.test", email)
        self.assertEqual("Tvpassab321!A", password)
        self.assertIn("[OK] 邮箱(yydsmail): issued@mail.test", stream.getvalue())

    def test_run_validate_runtime_config_provider_summary_is_gbk_safe(self) -> None:
        run = _import_run_with_stubbed_bootstrap()
        stream = StrictEncodingStream("gbk")

        with (
            patch.object(run, "EMAIL_PROVIDER", "yydsmail"),
            patch.object(run, "YYDSMAIL_API_URL", "https://maliapi.215.im/v1"),
            patch.object(run, "YYDSMAIL_API_KEY", "api-key-123"),
            patch.object(run, "EMAIL_DOMAINS", []),
            patch.object(run, "SERVER_URL", ""),
            patch.object(run, "SERVER_ADMIN_PASSWORD", ""),
            patch("sys.stdout", stream),
        ):
            result = run.validate_runtime_config(False, show_provider_summary=True)

        self.assertTrue(result)
        self.assertIn("[EMAIL] 当前邮箱 provider: yydsmail", stream.getvalue())

    def test_api_solver_welcome_screen_is_gbk_safe(self) -> None:
        api_solver = importlib.import_module("api_solver")
        stream = StrictEncodingStream("gbk")

        server = api_solver.TurnstileAPIServer(
            headless=True,
            useragent=None,
            debug=False,
            browser_type="camoufox",
            thread=1,
            proxy_support=False,
        )
        server.console = api_solver.Console(file=stream, force_terminal=False, color_system=None, width=80)

        server.display_welcome()

        output = stream.getvalue()
        self.assertIn("Turnstile Solver", output)
        self.assertIn("Channel:", output)
        self.assertNotIn("📙", output)


if __name__ == "__main__":
    unittest.main()
