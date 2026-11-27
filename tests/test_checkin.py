import json
import unittest
from unittest.mock import MagicMock, patch
import checkin


def response(data):
    return json.dumps({"data": data}), ""


LOGIN = response({"auth_data": "test-auth-data", "token": "different-token"})
READY = response({"checked_in": False})
DONE = response({"checked_in": True})
OK = response({"code": "ok", "msg": "您获得了 6991MB 流量."})


class CheckinTests(unittest.TestCase):
    def test_success_and_exact_endpoints(self):
        with patch("checkin.request", side_effect=[LOGIN, READY, OK, DONE]) as req:
            result = checkin.run("fake@example.com", "test-only", object())
        self.assertEqual(result["reward_mb"], "6991")
        self.assertEqual(result["status"], "checked_in")
        self.assertEqual(req.call_args_list[0].args[1:], (checkin.LOGIN_PATH, {"email": "fake@example.com", "password": "test-only"}))
        self.assertEqual(req.call_args_list[2].args[1:], (checkin.CHECKIN_PATH, {}))
        self.assertEqual(req.call_args_list[2].kwargs, {"token": "test-auth-data"})
        self.assertEqual(req.call_args_list[3].kwargs, {"token": "test-auth-data"})

    def test_already_done_skips_post(self):
        with patch("checkin.request", side_effect=[LOGIN, DONE]) as req:
            result = checkin.run("fake@example.com", "test-only", object())
        self.assertEqual(result["status"], "already_checked_in")
        self.assertEqual(req.call_count, 2)

    def test_missing_auth_data_stops(self):
        with patch("checkin.request", return_value=response({"token": "test-only"})):
            with self.assertRaises(checkin.CheckinError):
                checkin.run("fake@example.com", "test-only", object())

    def test_second_factor_stops(self):
        with patch("checkin.request", return_value=response({"second_factor": True})) as req:
            with self.assertRaises(checkin.CheckinError):
                checkin.run("fake@example.com", "test-only", object())
        self.assertEqual(req.call_count, 1)

    def test_post_requires_confirmed_status(self):
        with patch("checkin.request", side_effect=[LOGIN, READY, OK, READY]):
            with self.assertRaises(checkin.CheckinError):
                checkin.run("fake@example.com", "test-only", object())

    def test_unexpected_business_code_fails(self):
        with patch("checkin.request", side_effect=[LOGIN, READY, response({"code": "error"})]):
            with self.assertRaises(checkin.CheckinError):
                checkin.run("fake@example.com", "test-only", object())

    def test_concurrent_checkin(self):
        with patch("checkin.request", side_effect=[LOGIN, READY, response({"code": "already"}), DONE]):
            result = checkin.run("fake@example.com", "test-only", object())
        self.assertEqual(result["status"], "already_checked_in")

    def test_state_requires_boolean(self):
        for value in ("false", "true", 0, 1, None):
            with self.subTest(value=value), patch("checkin.request", return_value=response({"checked_in": value})):
                with self.assertRaises(checkin.CheckinError):
                    checkin.checked_in(object(), "test-only")

    def test_invalid_json_or_data_fails(self):
        for body in ("<html>challenge</html>", "[]", "{}", '{"data":[]}'):
            with self.subTest(body=body), self.assertRaises(checkin.CheckinError):
                checkin.api_data(body)

    def test_missing_secrets(self):
        with patch("checkin.request") as req:
            with self.assertRaises(checkin.CheckinError):
                checkin.run("", "")
        req.assert_not_called()

    def test_transport_sends_json_and_exact_authorization(self):
        opener = MagicMock()
        reply = opener.open.return_value.__enter__.return_value
        reply.read.return_value = b'{"data":{}}'
        reply.geturl.return_value = checkin.BASE_URL + checkin.CHECKIN_PATH
        checkin.request(opener, checkin.CHECKIN_PATH, {}, token="test-auth-data")
        req = opener.open.call_args.args[0]
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.data, b"{}")
        self.assertEqual(req.get_header("Content-type"), "application/json")
        self.assertEqual(req.get_header("Authorization"), "test-auth-data")


if __name__ == "__main__":
    unittest.main()
