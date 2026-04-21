import importlib
import io
import os
import sys
import types
import unittest
from unittest.mock import Mock, patch


def _import_run_with_stubbed_bootstrap():
    sys.modules.pop("run", None)
    with (
        patch("os.execv"),
        patch("subprocess.check_call", return_value=0),
        patch("os.path.exists", return_value=True),
    ):
        return importlib.import_module("run")


class RunYYDSMailTests(unittest.TestCase):
    def tearDown(self) -> None:
        sys.modules.pop("run", None)
        sys.modules.pop("psutil", None)

    def test_import_helper_is_hermetic_without_real_venv_on_disk(self) -> None:
        run = _import_run_with_stubbed_bootstrap()
        self.assertEqual(run.__name__, "run")

    def test_validate_runtime_config_returns_false_when_yydsmail_api_key_missing(self) -> None:
        run = _import_run_with_stubbed_bootstrap()

        with (
            patch.object(run, "EMAIL_PROVIDER", "yydsmail"),
            patch.object(run, "YYDSMAIL_API_URL", "https://maliapi.215.im/v1"),
            patch.object(run, "YYDSMAIL_API_KEY", ""),
            patch.object(run, "EMAIL_DOMAINS", []),
            patch("sys.stdout", new_callable=io.StringIO),
        ):
            self.assertFalse(run.validate_runtime_config(False, show_provider_summary=False))

    def test_validate_runtime_config_returns_true_for_yydsmail_with_api_config_and_no_email_domains(self) -> None:
        run = _import_run_with_stubbed_bootstrap()

        with (
            patch.object(run, "EMAIL_PROVIDER", "yydsmail"),
            patch.object(run, "YYDSMAIL_API_URL", "https://maliapi.215.im/v1"),
            patch.object(run, "YYDSMAIL_API_KEY", "api-key-123"),
            patch.object(run, "EMAIL_DOMAINS", []),
            patch.object(run, "SERVER_URL", ""),
            patch.object(run, "SERVER_ADMIN_PASSWORD", ""),
            patch("sys.stdout", new_callable=io.StringIO),
        ):
            self.assertTrue(run.validate_runtime_config(False, show_provider_summary=False))

    def test_prompt_domain_choice_supports_random_domain_option_for_yydsmail(self) -> None:
        run = _import_run_with_stubbed_bootstrap()

        with (
            patch.object(run, "EMAIL_PROVIDER", "yydsmail"),
            patch.object(run, "get_configured_domains", return_value=["one.test", "two.test"]),
            patch.object(run, "set_selected_domain") as set_selected_domain,
            patch("builtins.input", side_effect=["3"]),
            patch("sys.stdout", new_callable=io.StringIO) as stdout,
        ):
            run.prompt_domain_choice()

        set_selected_domain.assert_called_once_with(run.RANDOM_DOMAIN_SENTINEL)
        self.assertIn("\u968f\u673a\u57df\u540d", stdout.getvalue())
        self.assertNotIn(run.RANDOM_DOMAIN_SENTINEL, stdout.getvalue())

    def test_prompt_domain_choice_handles_yydsmail_domain_fetch_failure(self) -> None:
        run = _import_run_with_stubbed_bootstrap()

        with (
            patch.object(run, "EMAIL_PROVIDER", "yydsmail"),
            patch.object(run, "get_configured_domains", side_effect=RuntimeError("boom")),
            patch.object(run, "set_selected_domain") as set_selected_domain,
            patch("sys.stdout", new_callable=io.StringIO) as stdout,
        ):
            run.prompt_domain_choice()

        set_selected_domain.assert_not_called()
        self.assertIn("YYDS Mail", stdout.getvalue())
        self.assertIn("boom", stdout.getvalue())

    def test_start_solver_cleans_up_spawned_process_on_health_check_timeout(self) -> None:
        run = _import_run_with_stubbed_bootstrap()
        fake_proc = Mock()

        with (
            patch.object(run.os.path, "exists", return_value=False),
            patch.object(run.subprocess, "Popen", return_value=fake_proc),
            patch.object(run.std_requests, "get", side_effect=RuntimeError("down")),
            patch.object(run.time, "sleep"),
            patch.object(run.sys, "executable", "D:/system-python.exe"),
        ):
            self.assertFalse(run.start_solver(thread_count=1))

        fake_proc.terminate.assert_called_once_with()
        fake_proc.wait.assert_called_once_with(timeout=5)
        fake_proc.kill.assert_not_called()
        self.assertIsNone(run.solver_proc)

    def test_start_solver_uses_paths_relative_to_run_file_when_cwd_differs(self) -> None:
        run = _import_run_with_stubbed_bootstrap()
        project_dir = os.path.dirname(os.path.abspath(run.__file__))
        expected_venv = os.path.join(project_dir, "venv")
        expected_solver = os.path.join(project_dir, "api_solver.py")
        fake_proc = Mock()
        fake_response = Mock(status_code=200)

        with (
            patch.object(run, "_get_venv_python", return_value="D:/python-from-venv.exe") as get_venv_python,
            patch.object(run.os.path, "exists", side_effect=lambda path: path == expected_venv),
            patch.object(run.subprocess, "Popen", return_value=fake_proc) as popen,
            patch.object(run.std_requests, "get", return_value=fake_response),
            patch.object(run.time, "sleep"),
        ):
            original_cwd = os.getcwd()
            os.chdir(os.path.dirname(project_dir))
            try:
                self.assertTrue(run.start_solver(thread_count=4))
            finally:
                os.chdir(original_cwd)

        get_venv_python.assert_called_once_with(expected_venv)
        popen.assert_called_once()
        command = popen.call_args.args[0]
        self.assertEqual(command[0], "D:/python-from-venv.exe")
        self.assertEqual(command[1], expected_solver)

    def test_start_solver_only_kills_matching_solver_process_for_this_instance(self) -> None:
        run = _import_run_with_stubbed_bootstrap()
        project_dir = os.path.dirname(os.path.abspath(run.__file__))
        expected_solver = os.path.join(project_dir, "api_solver.py")

        matching_proc = Mock()
        matching_proc.pid = 100
        matching_proc.info = {
            "cmdline": ["python", expected_solver, "--port", run.SOLVER_PORT],
        }
        other_port_proc = Mock()
        other_port_proc.pid = 101
        other_port_proc.info = {
            "cmdline": ["python", expected_solver, "--port", "9999"],
        }
        other_file_proc = Mock()
        other_file_proc.pid = 102
        other_file_proc.info = {
            "cmdline": ["python", os.path.join(project_dir, "other_solver.py"), "--port", run.SOLVER_PORT],
        }

        sys.modules["psutil"] = types.SimpleNamespace(
            process_iter=lambda fields: [matching_proc, other_port_proc, other_file_proc]
        )

        fake_proc = Mock()
        fake_response = Mock(status_code=200)

        with (
            patch.object(run.os.path, "exists", return_value=False),
            patch.object(run.subprocess, "Popen", return_value=fake_proc),
            patch.object(run.std_requests, "get", return_value=fake_response),
            patch.object(run.time, "sleep"),
            patch.object(run.sys, "executable", "D:/system-python.exe"),
        ):
            self.assertTrue(run.start_solver(thread_count=1))

        matching_proc.kill.assert_called_once_with()
        other_port_proc.kill.assert_not_called()
        other_file_proc.kill.assert_not_called()

    def test_main_aborts_immediately_when_prompt_domain_choice_fails(self) -> None:
        run = _import_run_with_stubbed_bootstrap()

        with (
            patch.object(run, "prompt_service_choice", return_value="tavily"),
            patch.object(run, "print_runtime_summary"),
            patch.object(run, "validate_runtime_config", return_value=True),
            patch.object(run, "prompt_domain_choice", return_value=False),
            patch.object(run, "prompt_register_count") as prompt_register_count,
            patch.object(run, "prompt_concurrency") as prompt_concurrency,
            patch.object(run, "prompt_upload_choice") as prompt_upload_choice,
            patch.object(run, "_ensure_service_browsers") as ensure_browsers,
            patch.object(run, "start_solver") as start_solver,
            patch.object(run, "run_register_flow") as run_register_flow,
        ):
            run.main()

        prompt_register_count.assert_not_called()
        prompt_concurrency.assert_not_called()
        prompt_upload_choice.assert_not_called()
        ensure_browsers.assert_not_called()
        start_solver.assert_not_called()
        run_register_flow.assert_not_called()


if __name__ == "__main__":
    unittest.main()
