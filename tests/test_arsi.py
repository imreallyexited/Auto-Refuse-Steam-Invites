import ast
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

TESTS = pathlib.Path(__file__).resolve().parent
PROGRAM = TESTS.parent / "src"
PYTHON = pathlib.Path(sys.executable)
PYTHONW = PYTHON.with_name("pythonw.exe")
A, B, C, D = 76561198000000002, 76561198000000003, 76561198000000004, 76561198000000005
CHAT_MESSAGE = 1
INVISIBLE, ONLINE = 7, 1
KEYS = {"username": "username", "message": "message", "online": "online",
        "allowed": "never be rejected", "block": "block someone", "reject_from": "whose invites",
        "countries": "countries or regions", "accounts": "which accounts", "min_level": "steam level",
        "trades": "trade offers", "notify": "notification", "updates": "new version"}
OLD_CONFIG = """// Put your Steam username here:
username
// Put your Steam password here:
password
// Put your shared secret here:
shared_secret
// Put your identity secret here:
identity_secret
// Put your message to send to new invites here (leave blank for no message)
Old message"""


def imported_modules():
    tree = ast.parse((PROGRAM / "ARSI.py").read_text(encoding="utf-8"))
    return {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}


class ArsiTest(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.app = self.dir / "app"
        self.app.mkdir()
        for path in (*PROGRAM.glob("*.py"), PROGRAM / "config.txt", PROGRAM / "ARSI.ico"):
            shutil.copy(path, self.app)
        self.configure(username="username", message="I don't accept friend invites!", allowed="", block="3", online="no")

    def configure(self, encoding="utf-8", **values):
        lines = (self.app / "config.txt").read_text(encoding="utf-8").splitlines()
        for name, value in values.items():
            index = next(i for i, line in enumerate(lines) if line.startswith("//") and KEYS[name] in line.lower())
            lines[index + 1:index + 2] = [value]
        (self.app / "config.txt").write_bytes("\r\n".join(lines).encode(encoding))

    def set_message(self, text, encoding="utf-8"):
        self.configure(encoding, message=text)

    def run_app(self, *args, exe=PYTHON, cwd=None, **scenario):
        path = self.dir / "report.json"
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
                   TEST_REPORT=str(path), TEST_SCENARIO=json.dumps(scenario))
        pipes = dict(input="\n", capture_output=True, encoding="utf-8") if exe == PYTHON else {}
        self.result = subprocess.run([str(exe), str(TESTS / "fake_steam.py"), str(self.app / "ARSI.py"), *args],
                                     cwd=cwd or self.app, env=env, timeout=120, **pipes)
        self.out, self.err = self.result.stdout, self.result.stderr
        self.assertTrue(path.exists(), "the program did not run")
        self.report = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(self.report["errors"], [])
        self.assertEqual(self.report["outgoing"], [], "the program invited someone")
        self.logons = [name for name, _ in self.report["logons"]]

    def log(self):
        path = self.app / "ARSI.log"
        self.assertTrue(path.exists(), "ARSI.log is missing")
        return path.read_text(encoding="utf-8")


class Login(ArsiTest):
    def test_successful_login_is_announced(self):
        self.run_app(until={"ok": 1})
        self.assertIn("SUCCESS: Logged in as 'Test Account'", self.out)
        self.assertIn("MODE: Auto-Refuse Invites is ACTIVE.", self.out)
        self.assertEqual(self.err, "")

    def test_refused_account_stops_the_program(self):
        self.run_app(steps=[{"logon": "AccountDisabled"}])
        self.assertEqual(self.report["problems"], ["Steam refused the login (AccountDisabled)."])
        self.assertIn(self.report["problems"][0], self.out)
        self.assertNotIn("SUCCESS", self.out)
        self.assertEqual((self.result.returncode, self.err, self.report["connections"]), (0, "", 1))
        self.assertFalse((self.app / "ARSI.log").exists())

    def test_first_login_waits_while_steam_is_busy(self):
        self.run_app(steps=[{"logon": "TryAnotherCM"}, {"logon": "ServiceUnavailable"}, {}], until={"ok": 1})
        self.assertEqual((self.report["end"], self.report["sleeps"]), ("done", [60, 60]))
        self.assertIn("SUCCESS", self.out)

    def test_first_login_waits_longer_after_too_many_logins(self):
        self.run_app(steps=[{"logon": "RateLimitExceeded"}, {"logon": "OK"}], until={"ok": 1}, speed=2000)
        self.assertEqual((self.report["end"], self.report["sleeps"]), ("done", [1800]))

    def test_first_login_stops_when_the_account_is_refused(self):
        for reason in ("AccountDisabled", "AccountLogonDenied"):
            with self.subTest(reason):
                self.run_app(steps=[{"logon": reason}])
                self.assertEqual((self.report["end"], self.logons), ("exit", [reason]))

    def test_ctrl_c_still_stops_the_program(self):
        self.run_app(ctrl_c=1.5)
        self.assertEqual(self.report["end"], "exit")
        self.assertIn("Stopped by user.", self.out)


class SavedLogin(ArsiTest):
    first = dict(saved_login=False, until={"ok": 1})
    account = ["username", "password"]
    hint = "The password is sent to Steam and never saved."
    phone_or_code = "Approve the login in the Steam app on your phone, or type the code it shows."

    def test_first_start_asks_once_and_saves_the_login(self):
        self.run_app(form=[self.account], phone=10, **self.first)
        self.assertEqual((self.report["end"], self.logons), ("done", ["OK"]))
        self.assertEqual(self.report["form"], [self.hint, self.phone_or_code])
        self.run_app(**self.first)
        self.assertEqual((self.report["end"], self.report["auth"], self.logons), ("done", [], ["OK"]))

    def test_first_start_without_a_config_file(self):
        shipped = (PROGRAM / "config.txt").read_text(encoding="utf-8")
        (self.app / "config.txt").unlink()
        self.run_app(form=[self.account], phone=5, **self.first)
        self.assertEqual(self.logons, ["OK"])
        expected = shipped.replace("username here:\n", "username here:\nusername", 1)
        self.assertEqual((self.app / "config.txt").read_text(encoding="utf-8").split(), expected.split())

    def test_another_account_name_is_saved(self):
        self.configure(username="someone")
        self.run_app(form=[self.account], phone=5, **self.first)
        self.assertEqual(self.logons, ["OK"])
        self.assertEqual((self.app / "config.txt").read_text(encoding="utf-8").splitlines()[1], "username")

    def test_password_is_masked_and_never_written(self):
        self.run_app(form=[self.account], phone=5, **self.first)
        self.assertEqual((self.logons, self.report["hidden"]), (["OK"], True))
        written = b"".join(path.read_bytes() for path in self.app.iterdir() if path.suffix in (".txt", ".dat", ".log"))
        for secret in (b"password", b"eyJ"):
            self.assertNotIn(secret, written + self.out.encode())

    def test_steam_is_told_what_is_logging_in(self):
        self.run_app(form=[self.account], phone=5, **self.first)
        self.assertEqual(self.report["begin"], {
            "account_name": "username", "encryption_timestamp": "123", "persistence": 1, "platform_type": 1,
            "website_id": "Community", "device_friendly_name": "Auto-Refuse-Steam-Invites"})

    def test_code_can_be_typed_instead(self):
        for guard, kind, text in (([3, 4], 3, self.phone_or_code), ([3], 3, "Type the code from the Steam app on your phone."),
                                  ([2], 2, "Type the code that Steam sent to your e-mail.")):
            with self.subTest(guard):
                self.run_app(form=[self.account, [" abcde "]], guard=guard, **self.first)
                self.assertEqual((self.logons, self.report["code_type"]), (["OK"], kind))
                self.assertEqual(self.report["form"], [self.hint, text])
                (self.app / "login.dat").unlink()

    def test_account_without_steam_guard(self):
        self.run_app(form=[self.account], guard=[1], **self.first)
        self.assertEqual((self.logons, self.report["form"]), (["OK"], [self.hint]))

    def test_wrong_password_and_code_can_be_corrected(self):
        self.run_app(form=[["username", "wrong"], self.account, ["ZZZZZ"], ["ABCDE"]], **self.first)
        self.assertEqual(self.logons, ["OK"])
        self.assertEqual(self.report["form"], [self.hint, "Wrong account name or password.", self.phone_or_code,
                                               "Wrong code. Try again."])

    def test_empty_fields_are_not_sent(self):
        self.run_app(form=[["username", ""]], deadline=2, **self.first)
        self.assertEqual((self.report["end"], self.report["auth"]), ("deadline", []))

    def test_code_typed_after_approving_on_the_phone(self):
        self.run_app(form=[self.account, ["ABCDE"]], code_result="DuplicateRequest", **self.first)
        self.assertEqual((self.logons, len(self.report["form"])), (["OK"], 2))

    def test_follows_steam_when_the_session_moves(self):
        self.run_app(form=[self.account], phone=30, moves=True, **self.first)
        self.assertEqual((self.logons, self.report["errors"]), (["OK"], []))

    def test_closing_the_window_stops_the_program(self):
        for answers in ([None], [self.account, None]):
            with self.subTest(answers):
                self.run_app(form=answers, **self.first)
                self.assertEqual((self.report["end"], self.report["connections"], self.err), ("exit", 0, ""))
                self.assertEqual((len(set(self.report["windows"])), self.report["problems"]), (1, []))
                self.assertFalse((self.app / "login.dat").exists())

    def test_ctrl_c_works_while_the_window_is_open(self):
        self.run_app(ctrl_c=1.5, saved_login=False)
        self.assertEqual((self.report["end"], self.report["connections"]), ("exit", 0))
        self.assertIn("Stopped by user.", self.out)

    def test_login_denied_on_the_phone(self):
        self.run_app(form=[self.account, None], guard=[4], denied=True, **self.first)
        self.assertEqual(self.report["form"], [self.hint, "Approve the login in the Steam app on your phone.",
                                               "The login was denied or took too long. Try again."])
        self.assertEqual((self.report["end"], self.report["connections"]), ("exit", 0))

    def test_other_problems_are_explained(self):
        for result, text in (("RateLimitExceeded", "Too many logins. Wait half an hour before you try again."),
                             ("AccountDisabled", "Steam refused the login (AccountDisabled).")):
            with self.subTest(result):
                self.run_app(form=[["username", "wrong"], None], begin_result=result, **self.first)
                self.assertEqual(self.report["form"], [self.hint, text])

    def test_short_network_problem_while_waiting(self):
        self.run_app(form=[self.account], phone=20, fail_once="PollAuthSessionStatus", **self.first)
        self.assertEqual(self.logons, ["OK"])

    def test_no_network_while_logging_in(self):
        self.run_app(form=[self.account, self.account], phone=5, fail_once="GetPasswordRSAPublicKey", **self.first)
        self.assertEqual(self.logons, ["OK"])
        self.assertIn("Could not reach Steam. Check your internet connection.", self.report["form"])

    def test_expired_login_asks_before_connecting(self):
        self.run_app(days=-1, form=[self.account], phone=5, until={"ok": 1})
        self.assertEqual((self.report["end"], self.logons), ("done", ["OK"]))
        self.assertIn("BeginAuthSessionViaCredentials", self.report["auth"])
        self.assertEqual(self.report["form"][0], "The saved login is not valid anymore.")

    def test_login_of_another_account_is_not_used(self):
        self.run_app(saved_for="someone else", form=[self.account], phone=5, until={"ok": 1})
        self.assertIn("BeginAuthSessionViaCredentials", self.report["auth"])

    def test_background_opens_the_window_too(self):
        self.run_app("--background", exe=PYTHONW, form=[self.account], phone=5, **self.first)
        self.assertEqual((self.report["end"], self.logons, self.report["console"]), ("done", ["OK"], 0))

    def test_background_stops_when_the_window_is_closed(self):
        self.run_app("--background", exe=PYTHONW, form=[None], saved_login=False)
        self.assertEqual((self.report["end"], self.report["connections"]), ("exit", 0))
        self.assertIn("The login window was closed.", self.log())


class Reconnect(ArsiTest):
    def setUp(self):
        super().setUp()
        self.set_message("")

    def test_logs_in_again_and_keeps_rejecting(self):
        self.run_app(steps=[{"invites": [[A, "First"]], "drop": 60}, {"invites": [[B, "Second"]]}],
                     until={"ok": 2, "events": 2})
        self.assertEqual(self.report["end"], "done")
        self.assertEqual(self.report["events"], [["remove", A], ["remove", B]])
        self.assertEqual(self.out.count("SUCCESS: Logged in as 'Test Account'"), 2)
        self.assertIn("Disconnected from Steam.", self.out)
        self.assertEqual(self.err, "")

    def test_wrongly_refused_login_is_tried_again(self):
        no = {"logon": "InvalidPassword"}
        self.run_app(steps=[{"drop": 60}, no, no, {"drop": 60}, no, no, {}], until={"ok": 3})
        self.assertEqual((self.report["end"], self.logons.count("OK"), self.report["auth"]), ("done", 3, []))

    def test_drop_right_after_login(self):
        self.run_app(steps=[{"drop": 0}, {}], until={"ok": 2})
        self.assertEqual(self.report["end"], "done")

    def test_keeps_trying_while_steam_is_down(self):
        refusals = ["TryAnotherCM", "ServiceUnavailable"] * 4
        self.run_app(steps=[{"drop": 60}, *[{"logon": name} for name in refusals], {}], until={"ok": 2}, deadline=20)
        self.assertEqual(self.logons, ["OK", *refusals, "OK"])
        self.assertEqual(self.report["sleeps"], [60] * 8)

    def test_waits_half_an_hour_after_too_many_logins(self):
        refusals = ["RateLimitExceeded", "AccountLoginDeniedThrottle"]
        self.run_app(steps=[{"logon": "OK", "drop": 60}, *[{"logon": name} for name in refusals], {"logon": "OK"}],
                     until={"ok": 2}, speed=2000)
        self.assertEqual(self.logons, ["OK", *refusals, "OK"])
        self.assertEqual(self.report["sleeps"], [1800, 1800])

    def test_moves_on_when_a_server_never_answers(self):
        self.run_app(steps=[{"drop": 60}, {"silent": True}, {}], until={"ok": 2}, deadline=15)
        self.assertEqual((self.report["end"], self.logons), ("done", ["OK", "OK"]))

    def test_moves_on_when_the_connection_is_never_finished(self):
        self.run_app(steps=[{"drop": 60}, {"no_handshake": True}, {}], until={"ok": 2}, deadline=15)
        self.assertEqual((self.report["end"], self.logons), ("done", ["OK", "OK"]))

    def test_answers_the_ping_of_the_server(self):
        self.run_app(steps=[{"ping": True}], until={"ok": 1})
        self.assertEqual(self.report["pongs"], 1)

    def test_late_login_answer_does_not_stop_the_program(self):
        self.run_app(steps=[{"drop": 60}, {"late": 31}, {}], until={"ok": 3}, deadline=15)
        self.assertEqual((self.report["end"], self.logons), ("done", ["OK", "OK", "OK"]))

    def test_waits_calmly_while_network_is_down(self):
        self.run_app(steps=[{"drop": 60, "offline": 600}, {}], until={"ok": 2}, deadline=20)
        self.assertEqual(self.report["end"], "done")
        self.assertLess(self.report["lookups"], 100)

    def test_starts_calmly_before_network_is_up(self):
        self.run_app(offline_at_start=600, until={"ok": 1}, deadline=20)
        self.assertEqual(self.report["end"], "done")
        self.assertIn("SUCCESS", self.out)
        self.assertLess(self.report["lookups"], 100)

    def test_reconnects_when_steam_logs_it_off(self):
        self.run_app(steps=[{"kick": 60, "reason": "ServiceUnavailable"}, {}], until={"ok": 2})
        self.assertEqual(self.report["end"], "done")

    def test_asks_for_a_new_login_after_three_refusals(self):
        for name in ("InvalidPassword", "AccessDenied", "Expired", "Revoked"):
            with self.subTest(name):
                self.run_app(steps=[{"drop": 60}, *[{"logon": name}] * 3, {}], form=[["username", "password"]], phone=5,
                             until={"ok": 2})
                self.assertEqual((self.report["end"], self.logons), ("done", ["OK", name, name, name, "OK"]))
                self.assertIn("Please log in again.", self.out)
                self.assertEqual(self.report["form"][0], "The saved login is not valid anymore.")
                self.assertIn("BeginAuthSessionViaCredentials", self.report["auth"])

    def test_single_replaced_session_does_not_stop_the_program(self):
        self.run_app(steps=[{"kick": 60, "reason": "LogonSessionReplaced"}, {}], until={"ok": 2})
        self.assertEqual(self.report["end"], "done")

    def test_replaced_sessions_far_apart_do_not_stop_the_program(self):
        kick = {"logon": "OK", "kick": 4000, "reason": "LogonSessionReplaced"}
        self.run_app(steps=[kick, kick, {"logon": "OK"}], until={"ok": 3}, speed=2000, deadline=15)
        self.assertEqual(self.report["end"], "done")

    def test_stops_when_another_copy_keeps_taking_over(self):
        self.run_app(steps=[{"kick": 60, "reason": "LogonSessionReplaced"}])
        self.assertEqual((self.report["end"], self.report["connections"]), ("exit", 2))
        self.assertIn("Another copy", self.report["problems"][0])
        self.assertEqual((self.result.returncode, self.err), (0, ""))

    def test_background_logs_the_new_login(self):
        self.run_app("--background", exe=PYTHONW,
                     steps=[{"drop": 60}, {"invites": [[B, "Second"]]}], until={"ok": 2, "events": 1})
        self.assertEqual(self.report["events"], [["remove", B]])
        self.assertEqual(self.log().count("MODE: Auto-Refuse Invites is ACTIVE."), 2)

    def test_background_stops_without_a_message(self):
        self.run_app("--background", exe=PYTHONW, steps=[{"kick": 60, "reason": "LogonSessionReplaced"}])
        self.assertEqual((self.report["end"], self.report["connections"], self.report["problems"]), ("exit", 2, []))
        self.assertIn("Another copy", self.log())


class Message(ArsiTest):
    text = "I don't accept friend invites!"
    invite = [{"invites": [[A, "Şüpheli 👋"]]}]

    def kinds(self):
        return [event[0] for event in self.report["events"]]

    def test_accepts_sends_the_message_and_removes(self):
        self.run_app(steps=self.invite, until={"ok": 1, "events": 3})
        self.assertEqual(self.report["events"], [["add", A], ["message", A, self.text, CHAT_MESSAGE], ["remove", A]])
        self.assertEqual((self.report["delivered"], self.report["friends"]), ([[A, self.text]], []))
        self.assertIn("ACTION: Sent your message to Şüpheli 👋", self.out)
        self.assertIn("ACTION: Rejected invite from Şüpheli 👋", self.out)
        self.assertEqual(self.err, "")

    def test_several_invites_at_once(self):
        people = [[A, "One"], [B, "Two"], [C, "Three"]]
        self.run_app(steps=[{"invites": people}], until={"ok": 1, "events": 9})
        self.assertEqual(sorted(self.report["delivered"]), [[steamid, self.text] for steamid, _ in people])
        self.assertEqual((len(self.report["events"]), self.report["friends"]), (9, []))

    def test_name_is_put_into_the_message(self):
        self.set_message("Hi {name}, {name}! {0}")
        self.run_app(steps=[{"invites": [[A, "{name}%s"]]}], until={"ok": 1, "events": 3})
        self.assertEqual(self.report["delivered"], [[A, "Hi {name}%s, {name}%s! {0}"]])

    def test_blank_message_rejects_without_accepting(self):
        self.set_message("   ")
        self.run_app(steps=self.invite, until={"ok": 1, "events": 1})
        self.assertEqual(self.report["events"], [["remove", A]])

    def test_old_config_without_message_lines(self):
        (self.app / "config.txt").write_text("\n".join(OLD_CONFIG.splitlines()[:8]), encoding="utf-8")
        self.run_app(steps=self.invite, until={"ok": 1, "events": 1})
        self.assertEqual(self.report["events"], [["remove", A]])

    def test_full_friend_list_still_rejects(self):
        self.run_app(steps=self.invite, until={"ok": 1, "events": 3}, add_result="LimitExceeded")
        self.assertEqual((self.kinds(), self.report["friends"]), (["add", "message", "remove"], []))
        self.assertIn("WARNING: Steam did not deliver your message to Şüpheli 👋 (AccessDenied)", self.out)
        self.assertNotIn("Sent your message", self.out)

    def test_message_refused_by_steam_is_not_reported_as_sent(self):
        self.run_app(steps=self.invite, until={"ok": 1, "events": 3}, message_result="RateLimitExceeded")
        self.assertEqual((self.kinds(), self.report["friends"]), (["add", "message", "remove"], []))
        self.assertIn("RateLimitExceeded", self.out)
        self.assertNotIn("Sent your message", self.out)

    def test_missing_answer_does_not_keep_the_friend(self):
        self.run_app(steps=self.invite, until={"ok": 1, "events": 3}, message_result="none")
        self.assertEqual((self.kinds(), self.report["friends"]), (["add", "message", "remove"], []))
        self.assertNotIn("Sent your message", self.out)

    def test_unknown_answer_does_not_keep_the_friend(self):
        self.run_app(steps=self.invite, until={"ok": 1, "events": 3}, message_result=9999)
        self.assertEqual((self.kinds(), self.report["friends"]), (["add", "message", "remove"], []))
        self.assertIn("ERROR: Could not send message.", self.out)

    def test_without_the_message_module_nobody_is_accepted(self):
        self.run_app(steps=self.invite, until={"ok": 1, "events": 1}, without_message_module=True)
        self.assertEqual(self.report["events"], [["remove", A]])
        self.assertIn("ERROR: Could not send message.", self.out)

    def test_turkish_message_arrives_intact(self):
        for encoding in ("utf-8", "utf-8-sig"):
            with self.subTest(encoding):
                self.set_message("Şu an arkadaş eklemiyorum 👋", encoding)
                self.run_app(steps=self.invite, until={"ok": 1, "events": 3})
                self.assertEqual(self.report["delivered"], [[A, "Şu an arkadaş eklemiyorum 👋"]])

    def test_ansi_config_still_logs_in(self):
        self.set_message("Şu an arkadaş eklemiyorum", "cp1254")
        self.run_app(steps=self.invite, until={"ok": 1, "events": 3})
        self.assertEqual(self.logons, ["OK"])

    def test_pyinstaller_can_see_the_message_module(self):
        self.assertIn("steam.protobufs.steammessages_friendmessages_pb2", imported_modules())


class Config(ArsiTest):
    def config(self, call, *args):
        """Calls a function of config.py in the folder of the program."""
        code = "import config, json, sys; print(json.dumps(%s))" % call
        result = subprocess.run([str(PYTHON), "-B", "-c", code, *args], cwd=self.app, capture_output=True, encoding="utf-8")
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def save(self, **changes):
        self.config("config.save(**json.loads(sys.argv[1]))", json.dumps(changes))
        return self.config("config.load()")

    def test_stays_invisible_unless_asked(self):
        for value, status in (("no", INVISIBLE), ("", INVISIBLE), ("yes", ONLINE), ("Yes", ONLINE)):
            with self.subTest(value):
                self.configure(online=value)
                self.run_app(until={"ok": 1})
                self.assertEqual(self.report["status"], status)

    def test_config_asks_for_no_password_or_secret(self):
        text = (PROGRAM / "config.txt").read_text(encoding="utf-8").lower()
        self.assertFalse([word for word in ("password", "secret", "identity") if word in text])
        self.run_app(until={"ok": 1})
        self.assertNotRegex(self.out, "WARNING|NOTE")

    def test_config_made_for_an_older_version_still_works(self):
        (self.app / "config.txt").write_text(OLD_CONFIG, encoding="utf-8")
        self.run_app(steps=[{"invites": [[A, "Stranger"]]}], until={"ok": 1, "events": 3})
        self.assertEqual((self.report["delivered"], self.report["status"]), ([[A, "Old message"]], INVISIBLE))
        self.assertIn("NOTE: The program does not use the password", self.out)

    def test_deleted_value_line_does_not_use_the_next_comment(self):
        lines = (self.app / "config.txt").read_text(encoding="utf-8").splitlines()
        index = next(i for i, line in enumerate(lines) if "message" in line.lower() and line.startswith("//"))
        del lines[index + 1]
        (self.app / "config.txt").write_text("\n".join(lines), encoding="utf-8")
        self.assertEqual(self.config("config.load()")["message"], "")
        self.assertEqual(self.save(message="Hi")["message"], "Hi")
        self.assertEqual(len((self.app / "config.txt").read_text(encoding="utf-8").splitlines()), len(lines) + 1)

    def test_new_file_is_the_same_as_the_shipped_one(self):
        (self.app / "config.txt").unlink()
        self.save()
        self.assertEqual((self.app / "config.txt").read_text(encoding="utf-8").rstrip(),
                         (PROGRAM / "config.txt").read_text(encoding="utf-8").rstrip())

    def test_everything_saved_is_read_back(self):
        values = {"username": "someone", "message": "//Şu an {name}, olmaz 👋", "allowed": ["%d Ali" % A, str(B)],
                  "block_after": 0, "online": True, "reject_from": "others", "countries": ["TR", "North America"],
                  "accounts": ["vac", "private"], "min_level": 12, "decline_trades": "strangers", "notify": False, "updates": False}
        for start in ("shipped", "missing"):
            with self.subTest(start):
                self.assertEqual({**self.save(**values), **values}, self.config("config.load()"))
                self.assertEqual(self.config("config.load()")["message"], values["message"])
                (self.app / "config.txt").unlink()

    def test_unknown_answer_means_everyone(self):
        for value, expected in (("", "everyone"), ("something else", "everyone"), ("Chosen", "chosen")):
            with self.subTest(value):
                self.configure(reject_from=value)
                self.assertEqual(self.config("config.load()")["reject_from"], expected)

    def test_unknown_answer_never_declines_trades(self):
        for value, expected in (("", "nobody"), ("yes", "nobody"), ("Strangers", "strangers"), ("everyone", "everyone")):
            with self.subTest(value):
                self.configure(trades=value)
                self.assertEqual(self.config("config.load()")["decline_trades"], expected)

    def test_notifications_are_on_unless_turned_off(self):
        for value, expected in (("yes", True), ("", True), ("no", False), ("No", False)):
            with self.subTest(value):
                self.configure(notify=value, updates=value)
                values = self.config("config.load()")
                self.assertEqual((values["notify"], values["updates"]), (expected, expected))

    def test_saving_keeps_everything_else_in_the_file(self):
        (self.app / "config.txt").write_text(OLD_CONFIG, encoding="utf-8")
        self.save(message="New", online=True)
        lines = (self.app / "config.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[:9] + ["Old message"], OLD_CONFIG.splitlines())
        self.assertEqual((lines[9], lines[11:]), ("New", ["yes"]))

    def test_ansi_file_is_not_damaged(self):
        self.configure("mbcs", message="Caf\u00e9")
        self.assertEqual(self.config("config.load()")["message"], "Caf\u00e9")
        self.assertEqual(self.save(block_after=5)["message"], "Caf\u00e9")

    def test_every_possible_steam_id_is_recognized(self):
        # Account numbers have 32 bits, the highest ones do not start with 7656119 anymore.
        for text, expected in (("76561197960265729", 76561197960265729), ("76561200000000001 Ali", 76561200000000001),
                               ("https://steamcommunity.com/profiles/76561202255233023/", 76561202255233023),
                               ("765612000000000010", None), ("12345678901234567", None)):
            with self.subTest(text):
                self.assertEqual(self.config("config.steam_id(sys.argv[1])", text), expected)


class Settings(ArsiTest):
    def change(self, *, steps=({},), linger=1, countries=None, **changes):
        self.run_app(steps=steps, clicks=[{"item": "Settings"}], settings=[changes], until={"ok": len(steps)}, linger=linger,
                     countries=countries or {})

    def value(self, name):
        lines = (self.app / "config.txt").read_text(encoding="utf-8").splitlines() + [""]
        return lines[next(i for i, line in enumerate(lines, 1) if line.startswith("//") and KEYS[name] in line.lower())]

    def test_shows_what_is_in_the_file(self):
        self.configure(message="Hi {name}", allowed="%d Ali, %d" % (A, B), block="7", online="yes")
        self.change(press="Cancel")
        self.assertEqual(self.report["settings"], [["Hi {name}", "%d Ali\n%d" % (A, B), "7", True, True, False]])
        self.configure(block="0", online="no")
        self.change(press="Cancel")
        self.assertEqual(self.report["settings"][0][2:], ["3", False, False, False])

    def test_changes_are_used_right_away(self):
        self.change(steps=[{"drop": 80}, {"invites": [[A, "Ali"], [B, "Veli"]]}], message="Bye {name}", people="%d\n" % A,
                    online=True, linger=1.5)
        self.assertEqual((self.report["delivered"], self.report["status"]), ([[B, "Bye Veli"]], ONLINE))
        self.assertEqual([self.value(name) for name in ("message", "allowed", "block", "online")],
                         ["Bye {name}", str(A), "3", "yes"])
        self.assertEqual(self.err, "")

    def test_status_changes_without_a_new_login(self):
        self.change(online=True)
        self.assertEqual((self.report["status"], self.logons), (ONLINE, ["OK"]))

    def test_block_limit(self):
        for changes, value in ((dict(limit="5"), "5"), (dict(block=False), "0"), (dict(limit=""), "0")):
            with self.subTest(changes):
                self.configure(block="3")
                self.change(**changes)
                self.assertEqual(self.value("block"), value)

    def test_limit_only_takes_numbers(self):
        self.change(limit="x")
        self.assertEqual(self.report["settings"][0][2], "")

    def test_people_can_be_written_in_any_way(self):
        self.change(people=" https://steamcommunity.com/profiles/%d/ \n\n%d   Ali, %d," % (A, B, C))
        self.assertEqual(self.value("allowed"), "https://steamcommunity.com/profiles/%d/, %d Ali, %d" % (A, B, C))

    def test_wrong_person_is_not_saved(self):
        for wrong in ("gaben", "%d0" % A):
            with self.subTest(wrong):
                self.change(message="New", people="%d\n%s" % (B, wrong))
                self.assertEqual(self.report["problem"], "'%s' is not a SteamID64 or a steamcommunity.com/profiles link." % wrong)
                self.assertEqual((self.value("message"), self.value("allowed")), (Message.text, ""))
                self.assertEqual(self.report["tab"], "General")

    def test_countries_can_be_ticked(self):
        self.change(reject_from="chosen", tick=["Europe", "DE", "US"])
        self.assertEqual((self.report["ticks"]["Europe"], self.report["ticks"]["DE"], self.report["ticks"]["TR"]), (1, 0, 2))
        saved = self.value("countries").split(", ")
        self.assertEqual((self.value("reject_from"), len(saved)), ("chosen", 54))
        self.assertTrue({"TR", "US", "FR"} <= set(saved) and "DE" not in saved)

        self.change(tick=["Europe", "US", "Asia", "Asia"])
        self.assertEqual((self.value("countries"), self.report["ticks"]["Europe"]), ("Europe", 2))

    def test_countries_are_used_right_away(self):
        self.change(steps=[{"drop": 80}, {"invites": [[A, "Turk"], [B, "Hidden"]]}], countries={A: "TR"}, linger=1.5,
                    reject_from="others", tick=["TR"], message="")
        self.assertEqual(self.report["events"], [["remove", B]])

    def test_ticks_are_ignored_while_everyone_is_rejected(self):
        self.change(tick=["Europe"])
        self.assertEqual((self.report["ticks"]["Europe"], self.value("countries")), (0, ""))

    def test_accounts_can_be_ticked(self):
        self.change(reject_from="chosen", vac=True, private=True, level=True, min_level="12")
        self.assertEqual([self.value(name) for name in ("reject_from", "accounts", "min_level", "countries")],
                         ["chosen", "vac, private", "12", ""])
        self.change(vac=False, level=False)
        self.assertEqual((self.value("accounts"), self.value("min_level")), ("private", "0"))

    def test_trades_and_notifications(self):
        self.change(decline_trades="everyone", notify=False, updates=False)
        self.assertEqual([self.value(name) for name in ("trades", "notify", "updates")], ["everyone", "no", "no"])

    def test_nothing_can_be_ticked_while_everyone_is_rejected(self):
        self.change(vac=True, level=True)
        self.assertEqual(self.report["can_tick"], [False] * 5)
        self.assertEqual((self.value("accounts"), self.value("min_level")), ("", "0"))
        self.change(reject_from="chosen", vac=True)
        self.assertEqual(self.report["can_tick"], [True, True, True, False, True])

    def test_choosing_nothing_is_not_saved(self):
        for changes, hint in ((dict(reject_from="chosen"), "Tick at least one account or country."),
                              (dict(reject_from="others", vac=True), "Tick at least one country or region.")):
            with self.subTest(changes):
                self.change(message="New", **changes)
                self.assertEqual((self.report["hint"], self.report["tab"]), (hint, "Who to reject"))
                self.assertEqual((self.value("reject_from"), self.value("message")), ("everyone", Message.text))

    def test_cancel_changes_nothing(self):
        before = (self.app / "config.txt").read_bytes()
        self.change(message="New", online=True, autostart=True, press="Cancel")
        self.assertEqual((self.app / "config.txt").read_bytes(), before)
        self.assertEqual((self.report["status"], self.report["registry"]), (INVISIBLE, {}))

    def test_opens_only_one_window(self):
        self.run_app(clicks=[{"item": "Settings"}] * 2, settings=[{"message": "Not saved yet", "press": None}, {"press": "Cancel"}],
                     until={"ok": 1}, linger=1.5)
        self.assertEqual([shown[0] for shown in self.report["settings"]], ["Not saved yet"] * 2)

    def test_start_with_windows_can_be_turned_on_and_off(self):
        self.change(autostart=True)
        command, = self.report["registry"].values()
        self.assertEqual(command, '"%s" "%s" --background' % (PYTHONW, self.app / "ARSI.py"))
        self.run_app(clicks=[{"item": "Settings"}] * 3, settings=[{"autostart": True}, {}, {"autostart": False}],
                     until={"ok": 1}, linger=2)
        self.assertEqual([shown[-1] for shown in self.report["settings"]], [True, True, False])
        self.assertEqual(self.report["registry"], {})

    def test_log_out_asks_for_the_login_again(self):
        self.run_app(clicks=[{"item": "Settings"}], settings=[{"press": "Log out"}], form=[SavedLogin.account], phone=5,
                     until={"ok": 2})
        self.assertEqual((self.report["end"], self.logons, self.report["sleeps"]), ("done", ["OK", "OK"], []))
        self.assertIn("BeginAuthSessionViaCredentials", self.report["auth"])
        self.assertIn("Waiting for your login", " ".join(tip for _, tip in self.report["icon"]))

    def test_log_out_does_not_wait_for_the_next_try(self):
        for steps, options in (([{"logon": "RateLimitExceeded"}, {}], {}), ([{}], {"offline_at_start": 1e9})):
            with self.subTest(options):
                self.run_app(steps=steps, clicks=[{"item": "Settings", "offline": True}], settings=[{"press": "Log out"}],
                             form=[SavedLogin.account, None], speed=20, deadline=8, **options)
                self.assertIn(SavedLogin.hint, self.report["form"])

    def test_log_out_leaves_nobody_in_the_friend_list(self):
        self.run_app(steps=[{"invites": [[A, "Stranger"]]}], message_result="none", settings=[{"press": "Log out"}],
                     clicks=[{"item": "Settings", "events": 1, "after": 0.05}], form=[None], even=True)
        self.assertEqual((self.report["end"], self.report["friends"]), ("exit", []))
        self.assertIn(["remove", A], self.report["events"])

    def test_next_account_keeps_its_friends(self):
        self.run_app(steps=[{"invites": [[A, "Friend of the next account"]]}, {}], cut_on="add", cut_offline=100,
                     clicks=[{"item": "Settings", "events": 1}], settings=[{"press": "Log out"}], form=[SavedLogin.account],
                     phone=5, until={"ok": 2}, linger=1)
        self.assertEqual((self.logons, self.report["friends"]), (["OK", "OK"], [A]))


class History(ArsiTest):
    stranger = [{"invites": [[A, "Şüpheli 👋"]]}]

    def setUp(self):
        super().setUp()
        self.set_message("")
        self.history = self.app / "invites.log"

    def past(self, *results, steamid=A):
        with open(self.history, "a", encoding="utf-8") as f:
            for result in results:
                f.write("2026-01-02 03:04:05 | %s | https://steamcommunity.com/profiles/%d | Someone\n" % (result, steamid))

    def lines(self):
        return self.history.read_text(encoding="utf-8").splitlines()

    def test_rejected_invites_are_kept(self):
        for count in (1, 2):
            self.run_app(steps=self.stranger, until={"ok": 1, "events": 1})
            self.assertEqual(len(self.lines()), count)
        self.assertRegex(self.lines()[-1], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d \| rejected \| "
                                           r"https://steamcommunity\.com/profiles/%d \| - \| Şüpheli 👋$" % A)

    def test_blocks_on_the_chosen_invite_without_a_message(self):
        self.configure(block="3", message="Hi")
        self.past("rejected", "rejected")
        self.run_app(steps=self.stranger, until={"ok": 1, "events": 2})
        self.assertEqual(self.report["events"], [["remove", A], ["block", A]])
        self.assertIn(" | blocked | ", self.lines()[-1])
        self.assertIn("ACTION: Blocked Şüpheli 👋 after 3 invites.", self.out)

    def test_does_not_block_earlier_or_when_turned_off(self):
        for limit, past in (("3", 1), ("0", 9), ("", 9), ("abc", 9)):
            with self.subTest(limit=limit):
                self.history.unlink(missing_ok=True)
                self.configure(block=limit)
                self.past(*["rejected"] * past)
                self.run_app(steps=self.stranger, until={"ok": 1, "events": 1})
                self.assertEqual(self.report["events"], [["remove", A]])

    def test_count_starts_over_after_a_block(self):
        self.configure(block="3")
        self.past("rejected", "rejected", "blocked")
        self.run_app(steps=self.stranger, until={"ok": 1, "events": 1})
        self.assertEqual(self.report["events"], [["remove", A]])

    def test_failed_block_is_reported_and_not_recorded(self):
        self.configure(block="1")
        self.run_app(steps=self.stranger, until={"ok": 1, "events": 2}, block_result="AccessDenied")
        self.assertIn("WARNING: Steam did not block Şüpheli 👋 (AccessDenied)", self.out)
        self.assertIn(" | rejected | ", self.lines()[-1])

    def test_a_name_cannot_get_someone_else_blocked(self):
        self.configure(block="2")
        name = "x | rejected | https://steamcommunity.com/profiles/%d |\n2026-01-01 00:00:00 | rejected | https://steamcommunity.com/profiles/%d | y" % (B, B)
        self.run_app(steps=[{"invites": [[A, name]]}], until={"ok": 1, "events": 1})
        self.assertEqual(len(self.lines()), 1)
        self.run_app(steps=[{"invites": [[B, "Victim"]]}], until={"ok": 1, "events": 1})
        self.assertEqual(self.report["events"], [["remove", B]])

    def test_broken_history_does_not_stop_rejecting(self):
        self.configure(block="2")
        self.history.write_bytes(b"\n not a record \xff\xfe\n | | \n")
        self.run_app(steps=self.stranger, until={"ok": 1, "events": 1})
        self.assertEqual(self.report["events"], [["remove", A]])

    def test_unwritable_history_does_not_stop_rejecting(self):
        self.configure(block="2")
        self.history.mkdir()
        self.run_app(steps=self.stranger, until={"ok": 1, "events": 1})
        self.assertEqual(self.report["events"], [["remove", A]])
        self.assertIn("ERROR: Could not save the invite.", self.out)

    def test_allowed_people_are_never_counted_or_blocked(self):
        self.configure(block="1", allowed=str(A))
        self.past("rejected", "rejected")
        self.run_app(steps=self.stranger, until={"ok": 1}, linger=1)
        self.assertEqual((self.report["events"], len(self.lines())), ([], 2))

    def test_pyinstaller_can_see_the_block_module(self):
        self.assertIn("steam.protobufs.steammessages_player_pb2", imported_modules())


class Countries(ArsiTest):
    people = [{"invites": [[A, "German"], [B, "Turk"], [C, "Hidden"]]}]
    countries = {A: "DE", B: "TR"}

    def setUp(self):
        super().setUp()
        self.set_message("")

    def rejected(self, **options):
        self.run_app(steps=self.people, countries=self.countries, until={"ok": 1}, **{"linger": 0.8, **options})
        self.assertEqual(self.err, "")
        return {event[1] for event in self.report["events"]}

    def test_everyone_is_rejected_unless_asked(self):
        for value in ("everyone", "", "something else"):
            with self.subTest(value):
                self.configure(reject_from=value, countries="TR")
                self.assertEqual(self.rejected(), {A, B, C})

    def test_country_is_saved_to_the_history(self):
        self.rejected()
        lines = (self.app / "invites.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(sorted(line.split(" | ")[3:] for line in lines), [["-", "Hidden"], ["DE", "German"], ["TR", "Turk"]])

    def test_only_the_chosen_countries(self):
        for chosen in ("DE", "Germany", "Middle East, de"):
            with self.subTest(chosen):
                self.configure(reject_from="chosen", countries=chosen)
                self.assertEqual(self.rejected(), {A, C})
                self.assertIn("ALLOWED: Invite from Turk (Türkiye) is left for you.", self.out)

    def test_everyone_except_the_chosen_countries(self):
        self.configure(reject_from="Others", countries="tr")
        self.assertEqual(self.rejected(), {A, C})
        self.configure(countries="Europe")
        self.assertEqual(self.rejected(), {C})

    def test_wrong_country_is_reported(self):
        self.configure(reject_from="others", countries="TR, Atlantis")
        self.assertEqual(self.rejected(), {A, C})
        self.assertIn("WARNING: 'Atlantis' is not a country or region.", self.out)

    def test_profile_is_asked_again_after_a_problem(self):
        self.configure(reject_from="others", countries="TR")
        self.people = [{"invites": [[B, "Turk"]]}]
        self.assertEqual(self.rejected(page_problems=["offline", "busy"], linger=1.5), set())
        self.assertEqual(self.report["pages"], [B] * 3)

    def test_unknown_country_is_rejected_in_the_end(self):
        self.configure(reject_from="others", countries="TR")
        self.people = [{"invites": [[B, "Turk"]]}]
        self.assertEqual(self.rejected(page_problems=["offline"] * 3, linger=1.5), {B})

    def test_table_is_complete(self):
        code = "import countries, json; print(json.dumps([countries.REGIONS, countries.shorten(set(countries.NAMES))]))"
        result = subprocess.run([str(PYTHON), "-B", "-c", code], cwd=self.app, capture_output=True, encoding="utf-8")
        regions, everything = json.loads(result.stdout)
        codes = [code for names in regions.values() for code in names]
        self.assertEqual((len(codes), len(set(codes)), list(regions)), (250, 250, everything))
        for names in regions.values():
            for code, name in names.items():
                self.assertRegex(code + " " + name, r"^[A-Z]{2} [^\W\d_][^,]+$")


class Accounts(ArsiTest):
    names = {A: "New", B: "Banned", C: "Private", D: "Normal"}
    accounts = {A: {"level": 0}, B: {"vac": 1, "level": 9}, C: {"privacy": "friendsonly"}, D: {"level": 10}}

    def setUp(self):
        super().setUp()
        self.set_message("")

    def rejected(self, **options):
        self.run_app(steps=[{"invites": list(self.names.items())}], accounts=self.accounts, until={"ok": 1},
                     **{"linger": 1, **options})
        self.assertEqual(self.err, "")
        return {event[1] for event in self.report["events"]}

    def test_only_the_chosen_kinds_are_rejected(self):
        for kinds, people in (("vac", {B}), ("Private", {C}), ("vac, private", {B, C}), ("x", set())):
            with self.subTest(kinds):
                self.configure(reject_from="chosen", accounts=kinds)
                self.assertEqual(self.rejected(), people)
        self.assertIn("ALLOWED: Invite from Normal (no country) is left for you.", self.out)

    def test_low_level(self):
        for level, people in (("10", {A, B}), ("1", {A}), ("0", set()), ("11", {A, B, D})):
            with self.subTest(level):
                self.configure(reject_from="chosen", min_level=level)
                self.assertEqual(self.rejected(), people)

    def test_reason_is_in_the_log(self):
        self.configure(reject_from="chosen", accounts="vac", min_level="10")
        self.rejected()
        self.assertIn("DETECTED: Invite from Banned (VAC ban, level 9)", self.out)

    def test_accounts_and_countries_together(self):
        countries = {A: "TR", B: "TR", D: "DE"}
        self.configure(reject_from="others", accounts="vac", countries="TR")
        self.assertEqual(self.rejected(countries=countries), {B, C, D})
        self.configure(reject_from="chosen", countries="DE")
        self.assertEqual(self.rejected(countries=countries), {B, C, D})

    def test_hidden_country_only_matters_when_a_country_is_chosen(self):
        self.configure(reject_from="chosen", accounts="vac", countries="")
        self.assertEqual(self.rejected(), {B})

    def test_account_is_not_read_when_it_does_not_matter(self):
        self.configure(reject_from="everyone", accounts="private, vac")
        self.assertEqual((self.rejected(), self.report["xml"]), ({A, B, C, D}, []))
        self.configure(reject_from="chosen", accounts="", countries="DE")
        self.assertEqual((len(self.rejected()), self.report["xml"]), (4, []))

    def test_unreadable_account_is_left_for_the_user(self):
        self.configure(reject_from="chosen", accounts="vac, private", min_level="5")
        self.names = {B: "Banned"}
        self.assertEqual(self.rejected(page_problems=["offline"] * 6, linger=2), set())
        self.assertEqual(self.rejected(page_problems=["busy"] * 5, linger=2), {B})


class Trades(ArsiTest):
    friends = [[B, "Friend"]]
    # Number, sender, state (2 = waiting) and whether it is our own offer
    offers = [[1, A, 2, False], [2, B, 2, False], [3, C, 2, False], [4, A, 3, False], [5, A, 2, True], [6, A, 11, False]]

    def setUp(self):
        super().setUp()
        self.set_message("")
        self.configure(trades="strangers", allowed=str(C))

    def trade(self, **options):
        step = {"friends": self.friends, **options.pop("step", {})}
        self.run_app(steps=[step], offers=self.offers, countries={A: "DE"}, until={"ok": 1}, **{"linger": 1, **options})
        self.assertEqual(self.err, "")
        return self.report["declined"]

    def test_offers_are_left_alone_unless_asked(self):
        for value in ("nobody", "", "yes"):
            with self.subTest(value):
                self.configure(trades=value)
                self.assertEqual(self.trade(step={"trade_invites": [A, B]}), [])
                self.assertEqual((self.report["offers_read"], self.report["access_tokens"], self.report["events"]), (0, 0, []))

    def test_only_waiting_offers_of_strangers_are_declined(self):
        self.assertEqual(self.trade(), [1])
        self.assertIn("ACTION: Declined a trade offer from ", self.out)
        fields = (self.app / "invites.log").read_text(encoding="utf-8").strip().split(" | ")
        self.assertEqual(fields[1:4], ["declined", "https://steamcommunity.com/profiles/%d" % A, "DE"])

    def test_offers_of_friends_are_declined_too_when_asked(self):
        self.configure(trades="everyone")
        self.assertEqual(sorted(self.trade()), [1, 2])

    def test_new_offer_is_declined_when_steam_tells_about_it(self):
        self.assertEqual(self.trade(step={"trade_news": 60}, offers_after=70), [1])
        self.assertEqual((self.report["offers_read"], self.report["access_tokens"]), (2, 1))

    def test_offers_are_also_read_from_time_to_time(self):
        self.run_app(offers=self.offers, poll=True, speed=2000, offers_after=400, until={"ok": 1}, linger=1)
        self.assertEqual(self.report["declined"], [1, 2])
        self.assertGreater(self.report["offers_read"], 1)

    def test_settings_are_used_right_away(self):
        self.configure(trades="nobody")
        self.assertEqual(self.trade(clicks=[{"item": "Settings"}], settings=[{"decline_trades": "strangers"}]), [1])

    def test_friends_are_not_forgotten_when_the_connection_drops(self):
        self.offers = [[2, B, 2, False]]
        self.assertEqual(self.trade(offer_problems=["drop"], linger=1.5), [])
        self.assertEqual(self.report["connections"], 2)

    def test_trade_invites_of_strangers_are_declined(self):
        self.offers = []
        for value, people in (("strangers", [A]), ("everyone", [A, B])):
            with self.subTest(value):
                self.configure(trades=value)
                self.trade(step={"trade_invites": [A, B, C]})
                self.assertEqual(sorted(self.report["events"]), [["no trade", who, who % 1000] for who in people])

    def test_people_accepted_for_the_message_are_still_strangers(self):
        self.set_message("Hi")
        self.offers = []
        self.trade(step={"invites": [[A, "Stranger"]]}, trades_when_accepted=True)
        self.assertIn(["no trade", A, A % 1000], self.report["events"])

    def test_refused_decline_is_reported(self):
        self.assertEqual(self.trade(decline_result=500), [])
        self.assertIn("WARNING: Steam did not decline the trade offer from ", self.out)
        self.assertFalse((self.app / "invites.log").exists())

    def test_login_never_gets_into_the_output(self):
        for problems, text in ((["offline"], "ConnectionError"), (["forbidden"], "HTTPError")):
            with self.subTest(problems):
                self.assertEqual(self.trade(offer_problems=problems, step={"trade_news": 60}), [1])
                self.assertIn("WARNING: Could not check your trade offers (%s)." % text, self.out)
                self.assertNotIn("access1", self.out)
        self.assertEqual(self.report["access_tokens"], 2)

    def test_no_access_to_the_offers(self):
        self.assertEqual((self.trade(access_result="AccessDenied"), self.report["offers_read"]), ([], 0))
        self.assertIn("WARNING: Steam did not let the program read your trade offers.", self.out)

    def test_access_is_renewed_in_time(self):
        self.trade(access_time=200, step={"trade_news": 60})
        self.assertEqual((self.report["access_tokens"], self.report["offers_read"]), (2, 2))

    def test_next_account_does_not_use_the_old_access(self):
        self.run_app(clicks=[{"item": "Settings"}], settings=[{"press": "Log out"}], form=[SavedLogin.account], phone=5,
                     until={"ok": 2}, linger=0.8)
        self.assertEqual((self.report["offers_read"], self.report["access_tokens"]), (2, 2))

    def test_declined_trades_do_not_count_as_invites(self):
        self.configure(block="2", allowed="")
        with open(self.app / "invites.log", "w", encoding="utf-8") as f:
            for result in ("rejected", "declined"):
                f.write("2026-01-02 03:04:05 | %s | https://steamcommunity.com/profiles/%d | - | x\n" % (result, A))
        self.trade(step={"invites": [[A, "x"]]})
        self.assertIn(["block", A], self.report["events"])

    def test_there_is_no_code_that_accepts_a_trade(self):
        text = "\n".join(path.read_text(encoding="utf-8") for path in PROGRAM.glob("*.py"))
        self.assertNotRegex(text, r"(?i)/accept|accept_?(trade|offer)|AcceptTrade|SendTradeOffer|tradeoffer/new|mobileconf")
        self.assertEqual(len(re.findall(r"requests\.post\(", text)), 1)
        self.assertRegex(text, r"requests\.post\(DECLINE\.format\(")
        self.assertRegex(text, r"\nNO = 1\n")


class Notifications(ArsiTest):
    def setUp(self):
        super().setUp()
        self.set_message("")

    def told(self, *names, **options):
        people = [[A + number, name] for number, name in enumerate(names)]
        self.run_app(steps=[{"invites": people}], until={"ok": 1, "events": len(people)}, even=True,
                     **{"linger": 1.5, **options})
        return self.report["told"]

    def test_one_invite(self):
        self.assertEqual(self.told("Stranger"), [["1 invite rejected", "Stranger"]])

    def test_many_invites_only_get_one_notification(self):
        (title, names), = self.told("a", "b", "c", "d", "e", "f", "g", slow_pages=0.15)
        self.assertEqual(title, "7 invites rejected")
        self.assertRegex(names, r"^\w, \w, \w, \w, \w and 2 more$")

    def test_invites_and_trades_together(self):
        self.configure(trades="strangers", block="1")
        (title, _), = self.told("Stranger", offers=[[1, B, 2, False]])
        self.assertEqual(title, "1 invite rejected, 1 trade declined")

    def test_can_be_turned_off(self):
        self.configure(notify="no")
        self.assertEqual(self.told("Stranger"), [])

    def test_very_long_names_fit(self):
        (_, names), = self.told(*["x" * 100] * 4)
        self.assertEqual(len(names), 255)

    def test_click_opens_the_window(self):
        self.run_app("--background", exe=PYTHONW, clicks=[{"notification": True}], until={"ok": 1}, linger=1)
        self.assertEqual(self.report["windows"], ["Auto-Refuse-Steam-Invites"])


class Updates(ArsiTest):
    page = "latest"

    def look(self, **options):
        self.run_app(until={"ok": 1}, **{"main": [{}], "linger": 3, **options})
        self.assertEqual((self.err, len(self.report["github"])), ("", 1))
        shown, = self.report["main"]
        return self.report["told"], shown["update"]

    def test_newer_version_is_shown(self):
        told, button = self.look(release="v9.10", main=[{"press": "Get version 9.10"}])
        self.assertEqual((told, button), ([["Version 9.10 is out", "Click here to open the download page"]], "Get version 9.10"))
        self.assertEqual(self.report["opened"], [self.page])

    def test_click_on_the_notification_opens_the_page(self):
        self.look(release="v9", clicks=[{"notification": True}])
        self.assertEqual((self.report["opened"], len(self.report["windows"])), ([self.page], 1))

    def test_nothing_is_shown_without_a_newer_version(self):
        self.assertEqual(self.look(release="v" + self.version()), ([], ""))
        for release in ("v0.9", "v1.0-alpha", "something", None, "offline"):
            with self.subTest(release):
                self.run_app(release=release, until={"ok": 1}, linger=0.5)
                self.assertEqual((self.report["github"], self.report["told"], self.err), ([release], [], ""))

    def test_can_be_turned_off(self):
        self.configure(updates="no")
        self.run_app(release="v9.10", until={"ok": 1}, linger=0.8)
        self.assertEqual((self.report["github"], self.report["told"]), ([], []))

    def version(self):
        return re.search(r'^VERSION = "(.+)"', (PROGRAM / "updates.py").read_text(encoding="utf-8"), re.M)[1]

    def test_versions_are_compared_as_numbers(self):
        code = "import updates; print(updates.number('1.10') > updates.number('v1.9') > updates.number('1.0-alpha'))"
        result = subprocess.run([str(PYTHON), "-B", "-c", code], cwd=self.app, capture_output=True, encoding="utf-8")
        self.assertEqual((result.stdout.strip(), result.stderr), ("True", ""))

    def test_version_is_the_same_everywhere(self):
        version = self.version()
        text = (PROGRAM / "version.txt").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r'"(?:File|Product)Version", "(.+?)"', text)), {version})
        self.assertEqual(set(re.findall(r"vers=\((.+?)\)", text)), {", ".join((version.split(".") + ["0"] * 4)[:4])})

    def test_files_in_the_readme_exist(self):
        text = (TESTS.parent / "README.md").read_text(encoding="utf-8")
        files = {file: (TESTS.parent / file).read_bytes() for file in re.findall(r'(?:\]\(|src=")(?!http)([^)"]+)', text)}
        pictures = [data for file, data in files.items() if file.endswith(".png")]
        self.assertGreater(len(pictures), 1)
        for data in pictures:
            self.assertTrue(data.startswith(b"\x89PNG"))
            self.assertNotRegex(data, rb"tEXt|iTXt|zTXt|eXIf|tIME")


class Tray(ArsiTest):
    def test_icon_shows_the_status_and_goes_away(self):
        self.run_app(steps=[{"drop": 60}, {"kick": 60, "reason": "LogonSessionReplaced"}])
        self.assertEqual(self.report["end"], "exit")
        self.assertEqual([operation for operation, _ in self.report["icon"] if operation != "modify"], ["add", "delete"])
        tips = " > ".join(tip.split("\n")[-1] for _, tip in self.report["icon"])
        self.assertRegex(tips, "^Connecting.* > Connected as Test Account > Connecting.* > Connected as Test Account > ")

    def test_menu_without_files(self):
        self.run_app(clicks=[{"item": None}], until={"ok": 1}, linger=1)
        self.assertEqual(self.report["menus"], [["Open", "Settings", "Stop"]])

    def test_opens_the_log_and_the_history(self):
        self.set_message("")
        self.run_app("--background", exe=PYTHONW, steps=[{"invites": [[A, "Stranger"]]}],
                     clicks=[{"item": "Open ARSI.log", "events": 1}, {"item": "Open invites.log"}], until={"ok": 1}, linger=1.6)
        self.assertEqual(self.report["opened"], ["ARSI.log", "invites.log"])

    def test_stop_ends_the_program(self):
        for args, exe in (((), PYTHON), (("--background",), PYTHONW)):
            with self.subTest(args):
                self.run_app(*args, exe=exe, clicks=[{"item": "Stop"}])
                self.assertEqual((self.report["end"], self.result.returncode), ("exit", 0))
                self.assertIn("Stopped from the tray icon.", self.log() if args else self.out)
                self.assertEqual(self.report["icon"][-1][0], "delete")

    def test_stop_waits_until_accepted_people_are_removed(self):
        self.run_app(steps=[{"invites": [[A, "Stranger"]]}], message_result="none", clicks=[{"item": "Stop", "events": 1, "after": 0.05}])
        self.assertEqual((self.report["end"], self.report["friends"]), ("exit", []))
        self.assertIn(["remove", A], self.report["events"])

    def test_icon_comes_back_when_the_taskbar_restarts(self):
        self.run_app(clicks=[{"broadcast": "TaskbarCreated"}], until={"ok": 1}, linger=1)
        self.assertEqual([operation for operation, _ in self.report["icon"]].count("add"), 2)

    def test_works_without_a_taskbar(self):
        self.set_message("")
        self.run_app(steps=[{"invites": [[A, "Stranger"]]}], no_tray=True, until={"ok": 1, "events": 1})
        self.assertEqual((self.report["events"], self.err), ([["remove", A]], ""))


class Friends(ArsiTest):
    stranger = {"invites": [[A, "Stranger"]]}

    def removals(self, steamid):
        return self.report["events"].count(["remove", steamid])

    def test_never_sends_an_invite_to_anyone(self):
        self.run_app(steps=[{**self.stranger, "withdraw": [A]}], until={"ok": 1}, linger=1)
        self.assertEqual((self.report["events"], self.report["friends"]), ([], []))

    def test_never_sends_an_invite_after_a_drop(self):
        self.run_app(steps=[{**self.stranger, "drop": 20}, {"withdrawn_before": [A]}], slow_pages=0.7, until={"ok": 2}, linger=1.5)
        self.assertEqual((self.report["pages"], self.report["events"]), ([A], []))

    def test_someone_accepted_on_another_device_stays(self):
        self.run_app(steps=[{**self.stranger, "accepted_elsewhere": [A]}], slow_pages=0.3, until={"ok": 1}, linger=1)
        self.assertEqual((self.report["events"], self.report["friends"]), ([], [A]))

    def test_real_friends_are_left_alone(self):
        self.run_app(steps=[{**self.stranger, "friends": [[B, "Friend"]], "own_invites": [[C, "New"]], "drop": 90}, {}],
                     until={"ok": 2, "gone": True}, linger=1)
        self.assertEqual({event[1] for event in self.report["events"]}, {A})
        self.assertEqual(self.report["friends"], [B, C])

    def test_refused_person_can_become_a_real_friend_later(self):
        self.run_app(steps=[{**self.stranger, "befriend": [[A, "Stranger"]], "drop": 60}, {}],
                     until={"ok": 2}, linger=1)
        self.assertEqual((self.removals(A), self.report["friends"]), (1, [A]))

    def test_refused_person_can_become_a_real_friend_after_a_drop(self):
        ok = {"logon": "OK"}
        self.run_app(steps=[{**self.stranger, **ok}, {"befriend": [[A, "Stranger"]], "drop": 60, **ok}, ok],
                     cut_on="remove", until={"ok": 3}, linger=1)
        self.assertEqual((self.removals(A), self.report["friends"]), (1, [A]))

    def test_allowed_people_are_left_to_the_user(self):
        self.configure(allowed="%d, https://steamcommunity.com/profiles/%d/ " % (A, C))
        people = [[A, "Allowed"], [B, "Stranger"], [C, "Allowed too"]]
        self.run_app(steps=[{"invites": people, "drop": 90}, {}], until={"ok": 2, "events": 3}, linger=1)
        self.assertEqual({event[1] for event in self.report["events"]}, {B})
        self.assertEqual(self.report["friends"], [A, C])
        self.assertIn("ALLOWED: Invite from Allowed is left for you.", self.out)

    def test_wrong_entry_in_the_allow_list_is_reported(self):
        self.configure(allowed="gaben, %d" % A)
        self.run_app(steps=[{"invites": [[A, "Allowed"]]}], until={"ok": 1}, linger=1)
        self.assertIn("WARNING: 'gaben' in the allow list is not a SteamID64.", self.out)
        self.assertEqual((self.report["events"], self.report["friends"]), ([], [A]))

    def test_trades_groups_and_games_get_no_answer(self):
        group = 103582791429521409
        for text in ("", Message.text):
            with self.subTest(message=text):
                self.set_message(text)
                self.run_app(steps=[{"friends": [[B, "Friend"]], "group_invites": [group], "other_invites": B}],
                             until={"ok": 1}, linger=1.5)
                self.assertEqual((self.report["events"], self.report["friends"]), ([], [B]))
                self.assertLessEqual(set(self.report["sent"]), {"ClientLogon", "ClientHeartBeat", "ClientChangeStatus",
                                                                "ClientRequestFriendData"})
                self.assertEqual(self.err, "")


def drop_test(moment, offline):
    def test(self):
        self.run_app(steps=[self.stranger, {}], cut_on=moment, cut_offline=offline,
                     until={"ok": 2, "gone": True}, linger=1, deadline=8)
        self.assertEqual((self.report["end"], self.report["friends"]), ("done", []))
    return test


for moment in ("add_lost", "add", "message", "remove"):
    for offline in (0, 300):
        setattr(Friends, "test_drop_at_%s_%s_leaves_no_friend" % (moment, "then_offline" if offline else "short"),
                drop_test(moment, offline))


class Background(ArsiTest):
    def test_writes_output_to_log(self):
        self.run_app("--background", exe=PYTHONW, until={"ok": 1})
        self.assertIn("MODE: Auto-Refuse Invites is ACTIVE.", self.log())
        self.assertEqual(self.report["console"], 0)

    def test_log_lines_have_the_time_and_survive_a_restart(self):
        for count in (1, 2):
            self.run_app("--background", exe=PYTHONW, until={"ok": 1})
            log = self.log()
            self.assertEqual(log.count("MODE: Auto-Refuse Invites is ACTIVE."), count)
        for line in filter(None, log.splitlines()):
            self.assertRegex(line, r"^\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\] \S?")

    def test_large_log_is_moved_away_once(self):
        (self.app / "ARSI.log").write_bytes(b"x" * 1_000_001)
        self.run_app("--background", exe=PYTHONW, until={"ok": 1})
        self.assertLess((self.app / "ARSI.log").stat().st_size, 10_000)
        self.assertEqual((self.app / "ARSI.old.log").stat().st_size, 1_000_001)

    def test_logs_non_ascii_names(self):
        self.run_app("--background", exe=PYTHONW, steps=[{"invites": [[A, "Şüpheli 👋"]]}],
                     until={"ok": 1, "events": 3}, linger=0.6)
        self.assertIn("Rejected invite from Şüpheli 👋", self.log())

    def test_unreadable_config_ends_the_program(self):
        (self.app / "config.txt").unlink()
        (self.app / "config.txt").mkdir()
        for args, messages in ((("--background",), 0), ((), 1)):
            with self.subTest(args):
                self.run_app(*args, exe=PYTHONW)
                self.assertEqual((self.report["end"], len(self.report["problems"])), ("exit", messages))
                self.assertIn("Could not read config.txt", self.log())

    def test_works_when_started_from_another_folder(self):
        other = self.dir / "other"
        other.mkdir()
        self.run_app("--background", exe=PYTHONW, cwd=other, until={"ok": 1})
        self.assertIn("ACTIVE", self.log())
        self.assertEqual(list(other.iterdir()), [])

    def test_windowless_build_opens_the_window_without_the_option(self):
        for args, shown in (((), ["Auto-Refuse-Steam-Invites"]), (("--background",), [])):
            with self.subTest(args):
                self.run_app(*args, exe=PYTHONW, until={"ok": 1}, linger=0.8)
                self.assertEqual((self.report["windows"], self.report["console"]), (shown, 0))
                self.assertIn("ACTIVE", self.log())


class OneCopy(ArsiTest):
    copies = 0

    def start(self, *args, exe=PYTHONW, app=None, **scenario):
        """Starts a copy and does not wait for it."""
        self.copies += 1
        path = self.dir / ("copy%d.json" % self.copies)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", TEST_REPORT=str(path), TEST_SCENARIO=json.dumps(scenario))
        app = app or self.app
        return path, subprocess.Popen([str(exe), str(TESTS / "fake_steam.py"), str(app / "ARSI.py"), *args], cwd=app, env=env)

    def reports(self, *copies):
        for path, process in copies:
            process.wait(60)
        return [json.loads(path.read_text(encoding="utf-8")) for path, _ in copies]

    def test_second_start_opens_the_window_of_the_first_copy(self):
        for args, shown in (((), 1), (("--background",), 0)):
            with self.subTest(args):
                first = self.start("--background", until={"ok": 1}, linger=5)
                time.sleep(2.5)
                second = self.start(*args)
                one, two = self.reports(first, second)
                self.assertEqual((len(one["windows"]), one["end"], one["connections"]), (shown, "done", 1))
                self.assertEqual((two["connections"], two["windows"], two["icon"]), (0, [], []))

    def test_copies_started_together_do_not_fight(self):
        one, two = self.reports(*[self.start(until={"ok": 1}, linger=5, any_token=True, slow_icon=2) for _ in range(2)])
        self.assertEqual((one["connections"] + two["connections"], len(one["windows"] + two["windows"])), (1, 2))

    def test_copy_in_another_folder_may_run_too(self):
        other = self.dir / "other"
        shutil.copytree(self.app, other)
        for report in self.reports(*[self.start(app=app, until={"ok": 1}, linger=2) for app in (self.app, other)]):
            self.assertEqual((report["connections"], report["logons"][0][0]), (1, "OK"))


class MainWindow(ArsiTest):
    people = [{"invites": [[A, "Ali, Veli"], [B, "Şüpheli 👋"]]}]

    def setUp(self):
        super().setUp()
        self.set_message("")
        self.history = self.app / "invites.log"

    def use(self, *steps, people=None, **options):
        self.run_app(steps=people or self.people, main=[{"events": 2, **step} for step in steps], countries={A: "TR"},
                     **{"until": {"ok": 1}, "linger": 1.8 + 1.6 * len(steps), "deadline": 20, **options})
        self.assertEqual(self.err, "")
        return self.report["main"]

    def allowed(self):
        lines = (self.app / "config.txt").read_text(encoding="utf-8").splitlines()
        return lines[next(i for i, line in enumerate(lines, 1) if KEYS["allowed"] in line)]

    def test_shows_the_connection_and_new_invites(self):
        shown, = self.use({})
        self.assertEqual(sorted(shown["rows"]), [["Ali, Veli", "Rejected"], ["Şüpheli 👋", "Rejected"]])
        self.assertEqual(sorted(shown["countries"]), ["", "Türkiye"])
        self.assertEqual((shown["status"], shown["totals"]), ("Connected as Test Account", "2 rejected, 0 blocked"))
        self.assertEqual(shown["buttons"], {"Open profile": False, "Never reject": False, "Block": False, "Delete": False})

    def test_newest_invite_is_on_top(self):
        self.history.write_text("".join("%s | %s | https://steamcommunity.com/profiles/%d | %s\n" % line for line in (
            ("2025-01-02 03:04:05", "rejected", C, "Old"), ("2025-01-02 03:04:06", "blocked", C, "Old"),
            ("not a time", "rejected", C, "Broken"))), encoding="utf-8")
        shown, = self.use({})
        self.assertEqual(shown["rows"][2:], [["Old", "Blocked"], ["Old", "Rejected"]])
        self.assertEqual((shown["times"][2:], shown["totals"]), (["02 Jan 2025"] * 2, "3 rejected, 1 blocked"))
        self.assertRegex(shown["times"][0], r"^\d\d [A-Z][a-z]{2} \d\d:\d\d$")

    def test_empty_history(self):
        shown, = self.use({"events": 0}, people=[{}])
        self.assertEqual((shown["rows"], shown["totals"], shown["empty"]), ([], "0 rejected, 0 blocked", "Nobody has invited you yet."))

    def test_opens_the_profile(self):
        self.use({"select": "Şüpheli 👋", "press": "Open profile"})
        self.assertEqual(self.report["opened"], [str(B)])

    def test_someone_can_be_allowed_and_rejected_again(self):
        self.configure(allowed=str(C))
        first, second = self.use({"select": "Ali, Veli", "press": "Never reject"}, {"press": "Settings"},
                                 settings=[{"press": "Cancel"}])
        self.assertIn("Reject again", first["buttons"])
        self.assertEqual(self.allowed(), "%d, %d Ali Veli" % (C, A))
        self.assertEqual(self.report["settings"][0][1], "%d\n%d Ali Veli" % (C, A))
        shown, = self.use({"events": 1, "select": "Ali, Veli", "press": "Reject again"})
        self.assertEqual((self.allowed(), "Never reject" in shown["buttons"]), (str(C), True))

    def test_allowed_person_is_left_alone_right_away(self):
        self.use({"select": "Ali, Veli", "press": "Never reject", "after": 0.2},
                 people=[{**self.people[0], "drop": 250}, *self.people], until={"ok": 2}, linger=1)
        self.assertEqual(self.report["events"].count(["remove", A]), 1)
        self.assertEqual(self.report["events"].count(["remove", B]), 2)

    def test_someone_can_be_blocked_and_unblocked(self):
        first, second = self.use({"select": "Ali, Veli", "press": "Block"}, {"select": "Ali, Veli", "press": "Unblock"})
        self.assertEqual([event for event in self.report["events"] if event[0] != "remove"], [["block", A], ["unblock", A]])
        self.assertEqual((first["rows"][0], first["totals"]), (["Ali, Veli", "Blocked"], "2 rejected, 1 blocked"))
        self.assertEqual((second["rows"][0], second["totals"]), (["Ali, Veli", "Unblocked"], "2 rejected, 0 blocked"))
        self.assertIn("Block", second["buttons"])
        self.assertEqual((second["countries"].count("Türkiye"), self.report["problems"]), (3, []))

    def test_unblocked_person_is_not_blocked_by_the_next_invite(self):
        self.configure(block="2")
        with open(self.history, "a", encoding="utf-8") as f:
            for result in ("rejected", "blocked", "unblocked"):
                f.write("2026-01-02 03:04:05 | %s | https://steamcommunity.com/profiles/%d | Ali\n" % (result, A))
        self.use({})
        self.assertNotIn(["block", A], self.report["events"])

    def test_refused_block_is_reported(self):
        shown, = self.use({"select": "Ali, Veli", "press": "Block"}, block_result="AccessDenied")
        self.assertEqual(self.report["problems"], ["Steam did not block Ali, Veli (AccessDenied)."])
        self.assertEqual((len(shown["rows"]), "Block" in shown["buttons"]), (2, True))

    def write_history(self, *entries):
        with open(self.history, "a", encoding="utf-8") as f:
            for number, (result, who, country, name) in enumerate(entries):
                f.write("2026-01-02 03:04:%02d | %s | https://steamcommunity.com/profiles/%d | %s | %s\n" % (
                    number, result, who, country, name))

    def test_search(self):
        self.write_history(("rejected", A, "TR", "I\u015f\u0131k"), ("blocked", B, "DE", "istanbul"), ("declined", C, "-", "\u0130smet"))
        searches = (("i\u015fik", ["I\u015f\u0131k"]), ("IST", ["istanbul"]), ("is", ["\u0130smet", "istanbul", "I\u015f\u0131k"]),
                    ("turk", ["I\u015f\u0131k"]), ("blocked ger", ["istanbul"]), (str(C), ["\u0130smet"]), ("x", []))
        *results, everything = self.use(*[{"events": 0, "after": 0.1, "search": text} for text, _ in (*searches, (" ", []))], people=[{}])
        for (text, names), shown in zip(searches, results, strict=True):
            with self.subTest(text):
                self.assertEqual([name for name, _ in shown["rows"]], names)
                self.assertEqual((shown["totals"], shown["empty"]), ("%d found" % len(names), "" if names else "Nothing found."))
        self.assertEqual((len(everything["rows"]), everything["totals"]), (3, "1 rejected, 1 blocked, 1 trade declined"))

    def test_search_stays_when_someone_new_comes(self):
        first, second = self.use({"search": "ali"}, {"events": 3}, people=[{**self.people[0], "drop": 250}, {"invites": [[C, "New"]]}])
        self.assertEqual((len(first["rows"]), first["rows"]), (1, second["rows"]))

    def test_someone_blocked_stays_blocked_after_a_trade(self):
        self.write_history(("blocked", B, "DE", "x"), ("declined", B, "DE", "x"))
        shown, = self.use({"events": 0, "select": "x"}, people=[{}])
        self.assertEqual((shown["totals"], "Unblock" in shown["buttons"]), ("0 rejected, 1 blocked, 1 trade declined", True))

    def test_entries_can_be_deleted(self):
        self.write_history(("rejected", A, "TR", "Old"), ("blocked", B, "DE", "Blocked"), ("rejected", C, "-", "Kept"), ("rejected", A, "TR", "Old"))
        with open(self.history, "a", encoding="utf-8") as f:
            f.write("my own note\n")
        shown, = self.use({"events": 0, "select": ["Old", "Blocked"], "press": "Delete"}, people=[{}], answers=["Delete"])
        self.assertEqual(self.report["questions"], ["Delete these 3 entries from the list? This cannot be undone. "
                                                    "Blocked people stay blocked on Steam."])
        self.assertEqual((shown["rows"], shown["selected"]), ([["Kept", "Rejected"]], ""))
        self.assertEqual([line.split(" | ")[-1] for line in self.history.read_text(encoding="utf-8").splitlines()], ["Kept", "my own note"])

    def test_nothing_is_deleted_without_a_yes(self):
        self.write_history(("rejected", A, "TR", "Old"))
        before = self.history.read_bytes()
        shown, = self.use({"events": 0, "select": "Old", "press": "Delete"}, people=[{}], answers=["Cancel"])
        self.assertEqual(self.report["questions"], ["Delete this entry from the list? This cannot be undone."])
        self.assertEqual((self.history.read_bytes(), len(shown["rows"])), (before, 1))

    def test_deleting_does_not_lose_new_invites(self):
        code = """if True:
            import history, threading
            for number in range(300): history.add("rejected", 76561198000000002, "", "old")
            old = history.read()
            adder = threading.Thread(target=lambda: [history.add("rejected", 76561198000000003, "", "new") for _ in range(300)])
            adder.start()
            for number in range(20): history.delete(old)
            adder.join()
            print(len(history.read()), len(set(history.read()) & set(old)))"""
        result = subprocess.run([str(PYTHON), "-B", "-c", code], cwd=self.app, capture_output=True, encoding="utf-8")
        self.assertEqual((result.stdout.split(), result.stderr), (["300", "0"], ""))

    def test_several_people_can_only_be_deleted(self):
        shown, = self.use({"select": ["Ali, Veli", "\u015e\u00fcpheli \U0001f44b"]})
        self.assertEqual(shown["buttons"], {"Open profile": False, "Never reject": False, "Block": False, "Delete": True})

    def test_open_settings_do_not_undo_the_buttons(self):
        self.use({"press": "Settings"}, {"select": "Ali, Veli", "press": "Never reject"}, {"press": "Settings"},
                 settings=[{"message": "New", "press": None}, {"press": "Save"}])
        self.assertEqual(self.allowed(), "%d Ali Veli" % A)
        self.assertIn("\nNew\n", (self.app / "config.txt").read_text(encoding="utf-8"))

    def test_login_window_comes_first(self):
        self.run_app("--background", exe=PYTHONW, saved_login=False, clicks=[{"left": True, "offline": True}], deadline=2)
        self.assertEqual(self.report["windows"], ["Log in - Auto-Refuse-Steam-Invites"] * 2)

    def test_nobody_can_be_blocked_without_a_connection(self):
        shown, = self.use({"select": "Ali, Veli"}, people=[{**self.people[0], "drop": 60, "offline": 1e6}])
        self.assertEqual(shown["buttons"], {"Open profile": True, "Never reject": True, "Block": False, "Delete": True})
        self.assertEqual(shown["status"], "Could not reach Steam, trying again...")

    def test_selection_stays_when_someone_new_comes(self):
        first, second = self.use({"select": "Ali, Veli"}, {"events": 3},
                                 people=[{**self.people[0], "drop": 250}, {"invites": [[C, "New"]]}])
        self.assertEqual((len(second["rows"]), second["selected"]), (3, "Ali, Veli"))

    def test_closing_the_window_does_not_stop_the_program(self):
        self.run_app(steps=[{"drop": 250}, *self.people], main=[{"close": True, "after": 0.1}], until={"ok": 2, "events": 2},
                     clicks=[{"left": True, "events": 2}], linger=1.5)
        self.assertEqual((self.report["end"], len(self.report["windows"])), ("done", 2))

    def test_status_says_when_the_next_try_is(self):
        for result, reason in (("RateLimitExceeded", "Steam is busy"), ("Expired", "Login refused")):
            with self.subTest(result):
                shown, = self.use({"events": 0}, people=[{"logon": result}], until={"ok": 9}, deadline=3, speed=10)
                self.assertRegex(shown["status"], r"^%s, next try at \d\d:\d\d$" % reason)


if __name__ == "__main__":
    unittest.main()
