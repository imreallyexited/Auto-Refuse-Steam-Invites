import ast
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

TESTS = pathlib.Path(__file__).resolve().parent
PROGRAM = TESTS.parent
PYTHON = pathlib.Path(sys.executable)
PYTHONW = PYTHON.with_name("pythonw.exe")
A, B, C = 76561198000000002, 76561198000000003, 76561198000000004
CHAT_MESSAGE = 1
INVISIBLE, ONLINE = 7, 1
KEYS = {"username": "username", "message": "message", "online": "online",
        "allowed": "never be rejected", "block": "block someone"}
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
        for path in (*PROGRAM.glob("*.py"), PROGRAM / "config.txt"):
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
        self.assertIn("LOGIN FAILED!", self.out)
        self.assertIn("Press ENTER to exit", self.out)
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

    def files(self):
        return b"".join(path.read_bytes() for path in self.app.iterdir() if path.is_file())

    def test_first_start_asks_once_and_saves_the_login(self):
        self.run_app(keys="password\r", phone=10, **self.first)
        self.assertEqual((self.report["end"], self.logons), ("done", ["OK"]))
        self.assertIn("Steam password for username (it is not saved): ", self.out)
        self.assertIn("Approve the login in the Steam app on your phone or type its code here:", self.out)
        self.run_app(**self.first)
        self.assertEqual((self.report["end"], self.report["auth"], self.logons), ("done", [], ["OK"]))

    def test_password_is_masked_and_never_written(self):
        self.run_app(keys="pasx\bsword\r", phone=5, **self.first)
        self.assertEqual(self.logons, ["OK"])
        self.assertEqual(self.report["typed"], "****\b \b*****")
        self.assertNotIn("password", self.out.replace("Steam password for", ""))
        self.assertNotIn(b"eyJ", self.files() + self.out.encode())

    def test_steam_is_told_what_is_logging_in(self):
        self.run_app(keys="password\r", phone=5, **self.first)
        self.assertEqual(self.report["begin"], {
            "account_name": "username", "encryption_timestamp": "123", "persistence": 1, "platform_type": 1,
            "website_id": "Community", "device_friendly_name": "Auto-Refuse-Steam-Invites"})

    def test_code_can_be_typed_instead(self):
        for guard, kind in (([3, 4], 3), ([3], 3), ([2], 2)):
            with self.subTest(guard):
                self.run_app(keys="password\rabcde\r", guard=guard, **self.first)
                self.assertEqual((self.logons, self.report["code_type"]), (["OK"], kind))
                (self.app / "login.dat").unlink()

    def test_account_without_steam_guard(self):
        self.run_app(keys="password\r", guard=[1], **self.first)
        self.assertEqual(self.logons, ["OK"])

    def test_wrong_password_and_code_can_be_corrected(self):
        self.run_app(keys="wrong\rpassword\rZZZZZ\rABCDE\r", **self.first)
        self.assertEqual(self.logons, ["OK"])
        self.assertIn("Steam refused the login (InvalidPassword).", self.out)
        self.assertIn("Steam refused the code (TwoFactorCodeMismatch). Try again:", self.out)

    def test_code_typed_after_approving_on_the_phone(self):
        self.run_app(keys="password\rABCDE\r", code_result="DuplicateRequest", **self.first)
        self.assertEqual(self.logons, ["OK"])
        self.assertNotIn("Steam refused", self.out)

    def test_follows_steam_when_the_session_moves(self):
        self.run_app(keys="password\r", phone=30, moves=True, **self.first)
        self.assertEqual((self.logons, self.report["errors"]), (["OK"], []))

    def test_arrow_keys_do_not_end_up_in_the_password(self):
        self.run_app(keys="pass\xe0Kword\r", phone=5, **self.first)
        self.assertEqual(self.logons, ["OK"])

    def test_ctrl_c_cancels_the_login(self):
        self.run_app(keys="pass\x03", saved_login=False)
        self.assertEqual((self.report["end"], self.report["connections"]), ("exit", 0))
        self.assertIn("Stopped by user.", self.out)
        self.run_app("--login", keys="pass\x03", saved_login=False)
        self.assertEqual((self.report["end"], self.err), ("exit", ""))

    def test_login_denied_on_the_phone_and_cancelled(self):
        self.run_app(keys="password\r\r", guard=[4], denied=True, **self.first)
        self.assertEqual((self.report["end"], self.report["connections"]), ("exit", 0))
        self.assertIn("The login was not completed (FileNotFound).", self.out)
        self.assertIn("LOGIN FAILED!", self.out)
        self.assertFalse((self.app / "login.dat").exists())

    def test_too_many_logins(self):
        self.run_app(keys="wrong\r", begin_result="RateLimitExceeded", **self.first)
        self.assertEqual(self.report["end"], "exit")
        self.assertIn("Too many logins.", self.out)

    def test_short_network_problem_while_waiting(self):
        self.run_app(keys="password\r", phone=20, fail_once="PollAuthSessionStatus", **self.first)
        self.assertEqual(self.logons, ["OK"])

    def test_expired_login_asks_before_connecting(self):
        self.run_app(days=-1, keys="password\r", phone=5, until={"ok": 1})
        self.assertEqual((self.report["end"], self.logons), ("done", ["OK"]))
        self.assertIn("BeginAuthSessionViaCredentials", self.report["auth"])

    def test_login_of_another_account_is_not_used(self):
        self.run_app(saved_for="someone else", keys="password\r", phone=5, until={"ok": 1})
        self.assertIn("BeginAuthSessionViaCredentials", self.report["auth"])

    def test_background_opens_a_window_for_the_login(self):
        self.run_app("--background", exe=PYTHONW, login_window=True, **self.first)
        self.assertEqual((self.report["end"], self.logons, self.report["auth"]), ("done", ["OK"], []))
        self.assertEqual(self.report["called"], [[str(PYTHONW), str(self.app / "ARSI.py"), "--login"]])

    def test_background_stops_when_the_login_window_is_closed(self):
        self.run_app("--background", exe=PYTHONW, saved_login=False)
        self.assertEqual((self.report["end"], self.report["connections"], len(self.report["called"])), ("exit", 0, 1))
        self.assertIn("LOGIN FAILED!", self.log())

    def test_login_window_saves_the_login_and_closes(self):
        self.run_app("--login", keys="password\r", phone=5, saved_login=False)
        self.assertEqual((self.report["end"], self.report["connections"], self.report["icon"]), ("exit", 0, []))
        self.assertTrue((self.app / "login.dat").exists())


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
                self.run_app(steps=[{"drop": 60}, *[{"logon": name}] * 3, {}], keys="password\r", phone=5, until={"ok": 2})
                self.assertEqual((self.report["end"], self.logons), ("done", ["OK", name, name, name, "OK"]))
                self.assertIn("Please log in again.", self.out)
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
        self.assertIn("Another copy", self.out)
        self.assertEqual((self.result.returncode, self.err), (0, ""))

    def test_background_logs_the_new_login(self):
        self.run_app("--background", exe=PYTHONW,
                     steps=[{"drop": 60}, {"invites": [[B, "Second"]]}], until={"ok": 2, "events": 1})
        self.assertEqual(self.report["events"], [["remove", B]])
        self.assertEqual(self.log().count("MODE: Auto-Refuse Invites is ACTIVE."), 2)

    def test_background_stops_without_waiting_for_enter(self):
        self.run_app("--background", exe=PYTHONW, steps=[{"kick": 60, "reason": "LogonSessionReplaced"}])
        self.assertEqual((self.report["end"], self.report["connections"]), ("exit", 2))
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

    def test_missing_username_is_reported(self):
        self.configure(username="")
        self.run_app()
        self.assertEqual((self.report["end"], self.report["connections"]), ("exit", 0))
        self.assertIn("ERROR: config.txt file is incomplete", self.out)

    def test_deleted_value_line_does_not_use_the_next_comment(self):
        lines = (self.app / "config.txt").read_text(encoding="utf-8").splitlines()
        index = next(i for i, line in enumerate(lines) if "message" in line.lower() and line.startswith("//"))
        del lines[index + 1]
        (self.app / "config.txt").write_text("\n".join(lines), encoding="utf-8")
        self.run_app(steps=[{"invites": [[A, "Stranger"]]}], until={"ok": 1, "events": 1})
        self.assertEqual(self.report["events"], [["remove", A]])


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
                                           r"https://steamcommunity\.com/profiles/%d \| Şüpheli 👋$" % A)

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


class Tray(ArsiTest):
    def test_icon_shows_the_status_and_goes_away(self):
        self.run_app(steps=[{"drop": 60}, {"kick": 60, "reason": "LogonSessionReplaced"}])
        self.assertEqual(self.report["end"], "exit")
        operations = [operation for operation, _ in self.report["icon"]]
        self.assertEqual((operations[0], operations[-1], operations.count("add")), ("add", "delete", 1))
        tips = " > ".join(tip.split("\n")[-1] for _, tip in self.report["icon"])
        self.assertRegex(tips, "^Connecting.* > Connected as Test Account > Reconnecting.* > Connected as Test Account > ")

    def test_menu_without_files(self):
        self.run_app(clicks=[{"item": None}], until={"ok": 1}, linger=1)
        self.assertEqual(self.report["menus"], [[["Start with Windows", False], ["Stop", False]]])

    def test_opens_the_log_and_the_history(self):
        self.set_message("")
        self.run_app("--background", exe=PYTHONW, steps=[{"invites": [[A, "Stranger"]]}],
                     clicks=[{"item": "Open ARSI.log", "events": 1}, {"item": "Open invites.log"}], until={"ok": 1}, linger=1.6)
        self.assertEqual(self.report["opened"], ["ARSI.log", "invites.log"])

    def test_start_with_windows_can_be_turned_on_and_off(self):
        self.run_app(clicks=[{"item": "Start with Windows"}], until={"ok": 1}, linger=1)
        command, = self.report["registry"].values()
        self.assertEqual(command, '"%s" "%s" --background' % (PYTHONW, self.app / "ARSI.py"))
        self.run_app(clicks=[{"item": "Start with Windows"}, {"item": "Start with Windows"}], until={"ok": 1}, linger=1.6)
        self.assertEqual([menu[0] for menu in self.report["menus"]], [["Start with Windows", False], ["Start with Windows", True]])
        self.assertEqual(self.report["registry"], {})

    def test_stop_ends_the_program(self):
        for args, exe in (((), PYTHON), (("--background",), PYTHONW)):
            with self.subTest(args):
                self.run_app(*args, exe=exe, clicks=[{"item": "Stop"}])
                self.assertEqual((self.report["end"], self.result.returncode), ("stopped", 0))
                self.assertEqual(self.report["icon"][-1][0], "delete")

    def test_stop_waits_until_accepted_people_are_removed(self):
        self.run_app(steps=[{"invites": [[A, "Stranger"]]}], message_result="none", clicks=[{"item": "Stop", "events": 1, "after": 0.05}])
        self.assertEqual((self.report["end"], self.report["friends"]), ("stopped", []))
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
        self.run_app(steps=[{**self.stranger, "withdraw": [A]}], until={"ok": 1, "events": 1}, linger=1)
        self.assertNotIn(["add", A], self.report["events"])
        self.assertEqual(self.report["friends"], [])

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

    def test_error_ends_without_waiting_for_enter(self):
        (self.app / "config.txt").unlink()
        self.run_app("--background", exe=PYTHONW)
        self.assertEqual(self.report["end"], "exit")
        self.assertIn("'config.txt' not found", self.log())
        self.assertNotIn("Press ENTER", self.log())

    def test_works_when_started_from_another_folder(self):
        other = self.dir / "other"
        other.mkdir()
        self.run_app("--background", exe=PYTHONW, cwd=other, until={"ok": 1})
        self.assertIn("ACTIVE", self.log())
        self.assertEqual(list(other.iterdir()), [])

    def test_windowless_build_opens_console_without_the_option(self):
        self.run_app(exe=PYTHONW, until={"ok": 1})
        self.assertNotEqual(self.report["console"], 0)
        self.assertFalse((self.app / "ARSI.log").exists())

    def test_windowless_build_keeps_error_visible_until_enter(self):
        start = time.monotonic()
        self.run_app(exe=PYTHONW, steps=[{"logon": "AccountDisabled"}], press_enter=1.5)
        self.assertEqual((self.result.returncode, self.report["end"]), (0, "exit"))
        self.assertGreaterEqual(time.monotonic() - start, 1.5)


if __name__ == "__main__":
    unittest.main()
