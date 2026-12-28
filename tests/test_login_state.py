"""登录态：cookie 检测与快照/恢复的单测（只用临时目录，不碰真实 profile）。"""
import sqlite3
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import tests.helpers  # noqa: F401  (把 运行时/ 加入 sys.path)
import 登录态
from tests.helpers import make_runtime
from m7a import paths, state


def make_cookie_db(path: Path, names=(), expires=()) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    try:
        con.execute("create table cookies(name text, expires_utc integer)")
        con.executemany("insert into cookies(name) values (?)", [(n,) for n in names])
        con.executemany("insert into cookies(name, expires_utc) values (?, ?)", expires)
        con.commit()
    finally:
        con.close()
    return path


class LoginStateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.profile = Path(self.tmp.name) / "profile"

    def test_logged_in_when_cookie_present(self):
        make_cookie_db(self.profile / "Default/Network/Cookies", ("ltoken", "ltuid_v2"))
        self.assertIs(登录态.login_state(self.profile), True)
        self.assertTrue(登录态.has_login_cookie(self.profile))

    def test_not_logged_in_when_cookie_missing(self):
        make_cookie_db(self.profile / "Default/Network/Cookies", ("other",))
        self.assertIs(登录态.login_state(self.profile), False)
        self.assertFalse(登录态.has_login_cookie(self.profile))

    def test_no_cookie_file_is_false(self):
        self.assertIs(登录态.login_state(self.profile), False)

    def test_corrupt_db_is_unknown_not_false(self):
        p = self.profile / "Default/Network/Cookies"
        p.parent.mkdir(parents=True)
        p.write_bytes(b"this is not a sqlite database")
        self.assertIsNone(登录态.login_state(self.profile))

    def test_legacy_cookie_location(self):
        make_cookie_db(self.profile / "Default/Cookies", ("account_mid_v2",))
        self.assertIs(登录态.login_state(self.profile), True)

    def test_login_expires_reads_expiry(self):
        exp = 1_800_000_000
        webkit = (exp + 11644473600) * 1_000_000
        make_cookie_db(self.profile / "Default/Network/Cookies",
                       expires=(("ltoken", webkit),))
        self.assertEqual(登录态.login_expires(self.profile), exp)


class SnapshotRestoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.profile = self.root / "profile"
        make_cookie_db(self.profile / "Default/Network/Cookies", ("ltoken",))
        (self.profile / "Local State").write_text("{}", encoding="utf-8")
        (self.profile / "Default").mkdir(exist_ok=True)
        (self.profile / "Default/Preferences").write_text("{}", encoding="utf-8")
        storage = self.profile / "Default/Local Storage/leveldb"
        storage.mkdir(parents=True)
        (storage / "000001.log").write_text("data", encoding="utf-8")
        (storage / "LOCK").write_text("", encoding="utf-8")

    def test_snapshot_copies_key_items(self):
        dest = self.root / "backup"
        self.assertEqual(登录态.snapshot(self.profile, dest), 4)
        self.assertTrue((dest / "Default/Network/Cookies").is_file())
        self.assertTrue((dest / "Local State").is_file())
        self.assertTrue((dest / "Default/Preferences").is_file())
        self.assertTrue((dest / "Default/Local Storage/leveldb/000001.log").is_file())
        # LOCK 是 sqlite 的锁文件，不备份
        self.assertFalse((dest / "Default/Local Storage/leveldb/LOCK").exists())

    def test_restore_writes_back(self):
        dest = self.root / "backup"
        登录态.snapshot(self.profile, dest)
        fresh = self.root / "fresh"
        self.assertEqual(登录态.restore(fresh, dest), 4)
        self.assertEqual((fresh / "Local State").read_text(encoding="utf-8"), "{}")
        self.assertTrue((fresh / "Default/Network/Cookies").is_file())

    def test_restore_without_backup_is_zero(self):
        self.assertEqual(登录态.restore(self.profile, self.root / "nope"), 0)

    def test_describe_shape(self):
        dest = self.root / "backup"
        登录态.snapshot(self.profile, dest)
        d = 登录态.describe(self.profile, dest, verified={"at": 1234, "source": "test"}, p=paths.Paths(self.root))
        self.assertEqual(set(d), {
            "profile", "backup_exists", "profile_logged_in", "backup_logged_in",
            "profile_login_expires", "backup_login_expires", "backup_before_login", "verified_at", "verified_source"})
        self.assertTrue(d["backup_exists"])
        self.assertIs(d["profile_logged_in"], True)
        self.assertIs(d["backup_logged_in"], True)
        self.assertEqual(d["verified_at"], 1234)
        self.assertEqual(d["verified_source"], "test")

    def test_backup_changes_only_after_login_transition(self):
        dest = self.root / "backup"
        p = paths.Paths(self.root)

        def old():
            return 登录态.describe(self.profile, dest, p=p)["backup_before_login"]

        with mock.patch.object(登录态.time, "time", return_value=1000):
            登录态.snapshot(self.profile, dest)
        self.assertEqual(state.read_object(dest / 登录态.SNAPSHOT_INFO), {"at": 1000})
        登录态.标记已验证("console", p=p, now=1500)
        登录态.标记已验证("lobby", p=p, now=2000)
        self.assertFalse(old())
        登录态.标记待登录(p=p, now=2001)
        self.assertFalse(old())
        登录态.标记已验证("console", p=p, now=2002, 最小间隔=20)
        self.assertTrue(old())
        with mock.patch.object(登录态.time, "time", return_value=2010):
            登录态.snapshot(self.profile, dest)
        登录态.标记已验证("handoff", p=p, now=2020)
        登录态.标记已验证("console", p=p, now=3000)
        self.assertFalse(old())

    def test_legacy_or_invalid_snapshot_info_not_assumed_old(self):
        p = paths.Paths(self.root)
        登录态.标记已验证("qr", now=1000, p=p)
        dest = self.root / "backup"
        make_cookie_db(dest / "Default/Cookies", ("ltoken",))
        self.assertFalse(登录态.describe(self.profile, dest, p=p)["backup_before_login"])
        (dest / 登录态.SNAPSHOT_INFO).write_text("bad json")
        self.assertFalse(登录态.describe(self.profile, dest, p=p)["backup_before_login"])


class VerifiedMarkerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = paths.Paths(make_runtime(Path(self.tmp.name)))

    def test_marker_roundtrip_and_throttle(self):
        self.assertEqual(登录态.标记已验证("console", now=1000, p=self.p), 1000)
        self.assertEqual(登录态.读验证(self.p), {"at": 1000, "source": "console"})
        self.assertEqual(登录态.标记已验证("console", now=1005, 最小间隔=20, p=self.p), 1000)
        self.assertEqual(登录态.标记已验证("lobby", now=1030, 最小间隔=20, p=self.p), 1030)
        self.assertEqual(登录态.读验证(self.p)["source"], "lobby")

    def test_corrupt_marker_reads_as_zero(self):
        self.p.login_verified.write_text("not json", encoding="utf-8")
        self.assertEqual(登录态.读验证(self.p), {"at": 0, "source": ""})


class DefaultsTest(unittest.TestCase):
    def test_reads_config_via_core(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_runtime(Path(tmp))
            profile, backup = 登录态.默认位置(paths.Paths(repo))
            self.assertEqual(profile, str(Path(tmp) / "profile"))
            self.assertEqual(backup, str(Path(tmp) / "backup"))

    def test_missing_config_gives_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "repo"
            profile, backup = 登录态.默认位置(paths.Paths(empty))
            self.assertEqual((profile, backup), ("", ""))


if __name__ == "__main__":
    unittest.main()
