import unittest
from unittest.mock import patch

import mail_provider


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text=""):
        self.status_code = status_code
        self._json_data = json_data if json_data is not None else {}
        self.text = text

    def json(self):
        return self._json_data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise mail_provider.std_requests.HTTPError(f"HTTP {self.status_code}")


class YYDSMailProviderTests(unittest.TestCase):
    def setUp(self):
        mail_provider._YYDSMAIL_DOMAIN_CACHE = None
        mail_provider._YYDSMAIL_MAILBOX_CACHE.clear()
        mail_provider.set_selected_domain("")

    def test_get_configured_domains_reads_remote_yydsmail_domains_and_uses_api_key(self):
        response = FakeResponse(json_data={"data": [{"domain": "alpha.test"}, {"domain": "beta.test"}]})

        with (
            patch.object(mail_provider, "EMAIL_PROVIDER", "yydsmail"),
            patch.object(mail_provider, "YYDSMAIL_API_URL", "https://yyds.test/api"),
            patch.object(mail_provider, "YYDSMAIL_API_KEY", "api-key-123"),
            patch.object(mail_provider.std_requests, "request", return_value=response) as request_mock,
        ):
            domains = mail_provider.get_configured_domains()

        self.assertEqual(["alpha.test", "beta.test"], domains)
        request_mock.assert_called_once()
        method, url = request_mock.call_args.args[:2]
        self.assertEqual("GET", method)
        self.assertEqual("https://yyds.test/api/domains", url)
        self.assertEqual({"X-API-Key": "api-key-123"}, request_mock.call_args.kwargs["headers"])

    def test_yydsmail_domains_raises_when_remote_list_is_empty(self):
        response = FakeResponse(json_data={"data": []})

        with (
            patch.object(mail_provider, "YYDSMAIL_API_URL", "https://yyds.test/api"),
            patch.object(mail_provider, "YYDSMAIL_API_KEY", "api-key-123"),
            patch.object(mail_provider.std_requests, "request", return_value=response),
        ):
            with self.assertRaisesRegex(RuntimeError, "YYDS Mail 未返回可用域名"):
                mail_provider._yydsmail_domains()

    def test_choose_yydsmail_domain_respects_selected_fixed_domain(self):
        mail_provider.set_selected_domain("fixed.test")

        with patch.object(mail_provider, "_yydsmail_domains", return_value=["fixed.test", "other.test"]):
            chosen = mail_provider._choose_yydsmail_domain()

        self.assertEqual("fixed.test", chosen)

    def test_choose_yydsmail_domain_randomizes_when_using_sentinel(self):
        mail_provider.set_selected_domain(mail_provider.RANDOM_DOMAIN_SENTINEL)

        with (
            patch.object(mail_provider, "_yydsmail_domains", return_value=["one.test", "two.test"]),
            patch.object(mail_provider.random, "choice", side_effect=["two.test", "one.test"]) as choice_mock,
        ):
            first = mail_provider._choose_yydsmail_domain()
            second = mail_provider._choose_yydsmail_domain()

        self.assertEqual("two.test", first)
        self.assertEqual("one.test", second)
        self.assertEqual(2, choice_mock.call_count)

    def test_get_active_domain_hides_random_domain_sentinel_from_callers(self):
        mail_provider.set_selected_domain(mail_provider.RANDOM_DOMAIN_SENTINEL)

        with (
            patch.object(mail_provider, "EMAIL_PROVIDER", "yydsmail"),
            patch.object(mail_provider, "_yydsmail_domains", return_value=["one.test", "two.test"]),
        ):
            active_domain = mail_provider.get_active_domain()

        self.assertEqual("one.test", active_domain)
        self.assertNotEqual(mail_provider.RANDOM_DOMAIN_SENTINEL, active_domain)

    def test_choose_yydsmail_domain_raises_when_selected_fixed_domain_is_unavailable(self):
        mail_provider.set_selected_domain("missing.test")

        with patch.object(mail_provider, "_yydsmail_domains", return_value=["one.test", "two.test"]):
            with self.assertRaisesRegex(RuntimeError, "missing\\.test"):
                mail_provider._choose_yydsmail_domain()

    def test_create_email_posts_local_part_and_domain_and_caches_temp_token(self):
        response = FakeResponse(
            status_code=201,
            json_data={"data": {"address": "issued@mail.test", "token": "temp-token-1"}},
        )

        with (
            patch.object(mail_provider, "EMAIL_PROVIDER", "yydsmail"),
            patch.object(mail_provider, "YYDSMAIL_API_URL", "https://yyds.test/api"),
            patch.object(mail_provider, "YYDSMAIL_API_KEY", "api-key-123"),
            patch.object(mail_provider, "rand_str", side_effect=["passab", "mailbox01"]),
            patch.object(mail_provider.random, "randint", return_value=321),
            patch.object(mail_provider, "_choose_yydsmail_domain", return_value="mail.test"),
            patch.object(mail_provider.std_requests, "request", return_value=response) as request_mock,
        ):
            email, password = mail_provider.create_email(service="tavily")

        self.assertEqual("issued@mail.test", email)
        self.assertEqual("Tvpassab321!A", password)
        self.assertEqual(
            {
                "address": "issued@mail.test",
                "domain": "mail.test",
                "local_part": "tavily-mailbox01",
                "password": "Tvpassab321!A",
                "temp_token": "temp-token-1",
            },
            mail_provider._YYDSMAIL_MAILBOX_CACHE["issued@mail.test"],
        )
        self.assertEqual(
            {"localPart": "tavily-mailbox01", "domain": "mail.test"},
            request_mock.call_args.kwargs["json"],
        )

    def test_create_email_routes_to_yydsmail_mailbox_creator(self):
        with (
            patch.object(mail_provider, "EMAIL_PROVIDER", "yydsmail"),
            patch.object(mail_provider, "rand_str", return_value="passab"),
            patch.object(mail_provider.random, "randint", return_value=321),
            patch.object(mail_provider, "_create_yydsmail_mailbox", return_value="issued@mail.test") as create_mock,
        ):
            email, password = mail_provider.create_email(service="tavily")

        self.assertEqual("issued@mail.test", email)
        self.assertEqual("Tvpassab321!A", password)
        create_mock.assert_called_once_with("Tvpassab321!A", "tavily")

    def test_iter_messages_routes_to_yydsmail_iterator(self):
        with (
            patch.object(mail_provider, "EMAIL_PROVIDER", "yydsmail"),
            patch.object(mail_provider, "_yydsmail_iter_messages", return_value=iter([{"id": "msg-1"}])) as iter_mock,
        ):
            messages = list(mail_provider._iter_messages("issued@mail.test"))

        self.assertEqual([{"id": "msg-1"}], messages)
        iter_mock.assert_called_once_with("issued@mail.test")

    def test_yydsmail_iter_messages_prefers_temp_token(self):
        email = "issued@mail.test"
        mail_provider._YYDSMAIL_MAILBOX_CACHE[email] = {"temp_token": "temp-token-1"}

        responses = [
            FakeResponse(json_data={"data": [{"id": "msg-1"}, {"id": "msg-2"}]}),
            FakeResponse(json_data={"data": {"id": "msg-1", "subject": "First"}}),
            FakeResponse(json_data={"data": {"id": "msg-2", "subject": "Second"}}),
        ]

        with (
            patch.object(mail_provider, "EMAIL_PROVIDER", "yydsmail"),
            patch.object(mail_provider, "YYDSMAIL_API_URL", "https://yyds.test/api"),
            patch.object(mail_provider.std_requests, "request", side_effect=responses) as request_mock,
        ):
            messages = list(mail_provider._yydsmail_iter_messages(email))

        self.assertEqual(
            [{"id": "msg-1", "subject": "First"}, {"id": "msg-2", "subject": "Second"}],
            messages,
        )
        for call in request_mock.call_args_list:
            self.assertEqual(
                {"Authorization": "Bearer temp-token-1"},
                call.kwargs["headers"],
            )

    def test_yydsmail_iter_messages_detail_requests_include_message_id_path_and_address_param(self):
        email = "issued@mail.test"
        mail_provider._YYDSMAIL_MAILBOX_CACHE[email] = {"temp_token": "temp-token-1"}

        responses = [
            FakeResponse(json_data={"data": [{"id": "msg-1"}]}),
            FakeResponse(json_data={"data": {"id": "msg-1", "subject": "First"}}),
        ]

        with (
            patch.object(mail_provider, "YYDSMAIL_API_URL", "https://yyds.test/api"),
            patch.object(mail_provider.std_requests, "request", side_effect=responses) as request_mock,
        ):
            messages = list(mail_provider._yydsmail_iter_messages(email))

        self.assertEqual([{"id": "msg-1", "subject": "First"}], messages)
        detail_call = request_mock.call_args_list[1]
        self.assertEqual(("GET", "https://yyds.test/api/messages/msg-1"), detail_call.args[:2])
        self.assertEqual({"address": email}, detail_call.kwargs["params"])

    def test_yydsmail_iter_messages_accepts_paginated_messages_container(self):
        email = "issued@mail.test"
        mail_provider._YYDSMAIL_MAILBOX_CACHE[email] = {"temp_token": "temp-token-1"}

        responses = [
            FakeResponse(json_data={"data": {"messages": [{"id": "msg-1"}], "total": 1, "unreadCount": 1}}),
            FakeResponse(json_data={"data": {"id": "msg-1", "subject": "First"}}),
        ]

        with patch.object(mail_provider.std_requests, "request", side_effect=responses):
            messages = list(mail_provider._yydsmail_iter_messages(email))

        self.assertEqual([{"id": "msg-1", "subject": "First"}], messages)

    def test_yydsmail_iter_messages_logs_warning_and_skips_failed_detail_fetch(self):
        email = "issued@mail.test"
        mail_provider._YYDSMAIL_MAILBOX_CACHE[email] = {"temp_token": "temp-token-1"}

        responses = [
            FakeResponse(json_data={"data": [{"id": "bad-msg"}, {"id": "good-msg"}]}),
            FakeResponse(status_code=500, json_data={"message": "boom"}),
            FakeResponse(json_data={"data": {"id": "good-msg", "subject": "Recovered"}}),
        ]

        with (
            patch.object(mail_provider.std_requests, "request", side_effect=responses),
            patch.object(mail_provider.logging, "warning") as warning_mock,
        ):
            messages = list(mail_provider._yydsmail_iter_messages(email))

        self.assertEqual([{"id": "good-msg", "subject": "Recovered"}], messages)
        warning_mock.assert_called_once()
        self.assertIn("YYDS Mail", warning_mock.call_args.args[0])

    def test_yydsmail_iter_messages_falls_back_to_api_key_after_401(self):
        email = "issued@mail.test"
        mail_provider._YYDSMAIL_MAILBOX_CACHE[email] = {"temp_token": "temp-token-1"}

        responses = [
            FakeResponse(status_code=401, json_data={"message": "unauthorized"}),
            FakeResponse(json_data={"data": [{"id": "msg-1"}]}),
            FakeResponse(json_data={"data": {"id": "msg-1", "subject": "Recovered"}}),
        ]

        with (
            patch.object(mail_provider, "EMAIL_PROVIDER", "yydsmail"),
            patch.object(mail_provider, "YYDSMAIL_API_URL", "https://yyds.test/api"),
            patch.object(mail_provider, "YYDSMAIL_API_KEY", "api-key-123"),
            patch.object(mail_provider.std_requests, "request", side_effect=responses) as request_mock,
        ):
            messages = list(mail_provider._yydsmail_iter_messages(email))

        self.assertEqual([{"id": "msg-1", "subject": "Recovered"}], messages)
        self.assertEqual(
            {"Authorization": "Bearer temp-token-1"},
            request_mock.call_args_list[0].kwargs["headers"],
        )
        self.assertEqual(
            {"X-API-Key": "api-key-123"},
            request_mock.call_args_list[1].kwargs["headers"],
        )
        self.assertEqual(
            {"X-API-Key": "api-key-123"},
            request_mock.call_args_list[2].kwargs["headers"],
        )

    def test_yydsmail_iter_messages_raises_clear_auth_error_on_list_403_after_fallback(self):
        email = "issued@mail.test"
        mail_provider._YYDSMAIL_MAILBOX_CACHE[email] = {"temp_token": "temp-token-1"}
        auth_error_type = getattr(mail_provider, "YYDSMailAuthConfigError", RuntimeError)

        responses = [
            FakeResponse(status_code=401, json_data={"message": "unauthorized"}),
            FakeResponse(status_code=403, json_data={"message": "forbidden"}),
        ]

        with (
            patch.object(mail_provider, "YYDSMAIL_API_KEY", "api-key-123"),
            patch.object(mail_provider.std_requests, "request", side_effect=responses),
            patch.object(mail_provider.logging, "warning") as warning_mock,
        ):
            with self.assertRaisesRegex(auth_error_type, "YYDS Mail"):
                list(mail_provider._yydsmail_iter_messages(email))

        warning_mock.assert_not_called()

    def test_yydsmail_iter_messages_raises_clear_auth_error_on_detail_401_after_fallback(self):
        email = "issued@mail.test"
        mail_provider._YYDSMAIL_MAILBOX_CACHE[email] = {"temp_token": "temp-token-1"}
        auth_error_type = getattr(mail_provider, "YYDSMailAuthConfigError", RuntimeError)

        responses = [
            FakeResponse(status_code=401, json_data={"message": "unauthorized"}),
            FakeResponse(json_data={"data": [{"id": "msg-1"}]}),
            FakeResponse(status_code=401, json_data={"message": "still unauthorized"}),
            FakeResponse(status_code=403, json_data={"message": "forbidden"}),
        ]

        with (
            patch.object(mail_provider, "YYDSMAIL_API_KEY", "api-key-123"),
            patch.object(mail_provider.std_requests, "request", side_effect=responses),
            patch.object(mail_provider.logging, "warning") as warning_mock,
        ):
            with self.assertRaisesRegex(auth_error_type, "YYDS Mail"):
                list(mail_provider._yydsmail_iter_messages(email))

        warning_mock.assert_not_called()

    def test_get_email_code_propagates_yydsmail_auth_config_error(self):
        auth_error_type = getattr(mail_provider, "YYDSMailAuthConfigError", RuntimeError)

        with (
            patch.object(
                mail_provider,
                "_iter_messages",
                side_effect=auth_error_type("YYDS Mail auth/config error while listing messages"),
            ),
            patch.object(mail_provider.time, "time", side_effect=[0, 0, 2]),
            patch.object(mail_provider.time, "sleep"),
        ):
            with self.assertRaisesRegex(auth_error_type, "YYDS Mail"):
                mail_provider.get_email_code("issued@mail.test", timeout=1, service="tavily")

    def test_yydsmail_request_uses_api_key_auth(self):
        response = FakeResponse()

        with (
            patch.object(mail_provider, "YYDSMAIL_API_URL", "https://yyds.test/api"),
            patch.object(mail_provider, "YYDSMAIL_API_KEY", "api-key-123"),
            patch.object(mail_provider.std_requests, "request", return_value=response) as request_mock,
        ):
            mail_provider._yydsmail_request("GET", "/domains", use_api_key=True)

        self.assertEqual(("GET", "https://yyds.test/api/domains"), request_mock.call_args.args[:2])
        self.assertEqual({"X-API-Key": "api-key-123"}, request_mock.call_args.kwargs["headers"])

    def test_yydsmail_request_raises_clear_error_when_api_key_mode_has_no_key(self):
        with (
            patch.object(mail_provider, "YYDSMAIL_API_URL", "https://yyds.test/api"),
            patch.object(mail_provider, "YYDSMAIL_API_KEY", ""),
            patch.object(mail_provider.std_requests, "request") as request_mock,
        ):
            with self.assertRaisesRegex(RuntimeError, "YYDSMAIL_API_KEY"):
                mail_provider._yydsmail_request("GET", "/domains", use_api_key=True)

        request_mock.assert_not_called()

    def test_yydsmail_request_uses_bearer_temp_token_auth(self):
        response = FakeResponse()

        with (
            patch.object(mail_provider, "YYDSMAIL_API_URL", "https://yyds.test/api"),
            patch.object(mail_provider.std_requests, "request", return_value=response) as request_mock,
        ):
            mail_provider._yydsmail_request("GET", "/messages", temp_token="temp-token-1")

        self.assertEqual(("GET", "https://yyds.test/api/messages"), request_mock.call_args.args[:2])
        self.assertEqual(
            {"Authorization": "Bearer temp-token-1"},
            request_mock.call_args.kwargs["headers"],
        )


if __name__ == "__main__":
    unittest.main()
