"""Exercise backups and save installation in disposable, synthetic worlds."""

import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zlib

import codec
import guild_format
import worlds
from tests.test_format import HOST, prop, text, u32, world


class FakeNative:
    """Stand-in for the native codec, without downloads or game files."""

    @staticmethod
    def compress(kind, level, raw, size):
        if size != len(raw):
            raise ValueError("Input size mismatch")
        return zlib.compress(raw)

    @staticmethod
    def decompress(packed, size):
        return zlib.decompress(packed)


def contents(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in folder.rglob("*") if p.is_file()}


class WorldTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.saves = root / "saves"
        self.backups = root / "backups"
        self.folder = self.saves / "123" / ("a" * 32)
        self.path = self.folder / "Level.sav"
        self.codec = codec.Container(FakeNative())
        self.players = self.folder / "Players"
        self.players.mkdir(parents=True)
        self.path.write_bytes(self.codec.encode(world()))
        meta = b"GVAS" + u32(3) + prop("WorldName", "Str", b"", text("Test World"))
        (self.folder / "LevelMeta.sav").write_bytes(self.codec.encode(meta))
        host = "".join(HOST[i:i+4][::-1].hex() for i in range(0, 16, 4))
        (self.players / (host + ".sav")).write_bytes(b"player save")
        (self.players / (host + "_dps.sav")).write_bytes(b"extra player data")
        old = self.folder / "backup" / "world" / "previous"
        old.mkdir(parents=True)
        (old / "Level.sav").write_bytes(b"older world")
        self.before = contents(self.folder)
        for name, value in (("saves_folder", self.saves), ("backup_root", self.backups)):
            redirect = patch.object(worlds, name, return_value=value)
            redirect.start()
            self.addCleanup(redirect.stop)
        guard = patch.object(worlds, "game_closed", return_value=None)
        self.closed = guard.start()
        self.addCleanup(guard.stop)

    def scan(self):
        return worlds.scan(self.path, self.codec)

    def test_discovers_active_world_and_scans_without_writing(self):
        self.assertEqual(worlds.discover(), [self.path])
        scan = worlds.scan(self.folder, self.codec)
        self.assertEqual(scan.name, "Test World")
        self.assertEqual(scan.counts, guild_format.Report(3, 1, 2))
        self.assertEqual(contents(self.folder), self.before)
        self.assertFalse(self.backups.exists())

    def test_mismatched_player_file(self):
        player = next(p for p in self.players.glob("*.sav") if not p.stem.endswith("_dps"))
        player.rename(self.players / ("b" * 32 + ".sav"))
        with self.assertRaises(guild_format.FormatError):
            self.scan()

    def test_backup_is_complete_and_only_level_changes(self):
        backup = worlds.apply(self.scan(), self.codec)
        self.assertTrue(backup.is_relative_to(self.backups))
        self.assertEqual(contents(backup), self.before)
        manifest = (backup.parent / "SHA256.txt").read_text(encoding="utf-8")
        for name, data in self.before.items():
            self.assertIn(hashlib.sha256(data).hexdigest() + "  " + name, manifest.splitlines())
        expected = self.before.copy()
        expected["Level.sav"] = self.codec.encode(world(listed=(0, 3, 1, 2)))
        self.assertEqual(contents(self.folder), expected)
        self.assertEqual(self.scan().counts, guild_format.Report(3, 3, 0))
        self.assertGreaterEqual(self.closed.call_count, 2)

    def test_healthy_world_is_a_no_op(self):
        self.path.write_bytes(self.codec.encode(world(listed=(0, 1, 2, 3))))
        before = contents(self.folder)
        with patch.object(worlds.os, "replace") as replace:
            self.assertIsNone(worlds.apply(self.scan(), self.codec))
            replace.assert_not_called()
        self.assertFalse(self.backups.exists())
        self.assertEqual(contents(self.folder), before)

    def test_rejects_stale_scan_before_backup(self):
        scan = self.scan()
        self.path.write_bytes(b"changed since scan")
        with self.assertRaises(worlds.SaveError):
            worlds.apply(scan, self.codec)
        self.assertEqual(self.path.read_bytes(), b"changed since scan")
        self.assertFalse(self.backups.exists())

    def test_rechecks_state_immediately_before_replacement(self):
        count = 0

        def concurrent_writer():
            nonlocal count
            count += 1
            if count == 2:
                self.path.write_bytes(b"concurrent change")

        self.closed.side_effect = concurrent_writer
        with self.assertRaises(worlds.SaveError):
            worlds.apply(self.scan(), self.codec)
        self.assertEqual(self.path.read_bytes(), b"concurrent change")
        self.assertFalse(list(self.folder.glob("*.tmp")))

    def test_game_reopening_aborts_replacement(self):
        self.closed.side_effect = [None, worlds.SaveError("Game reopened")]
        with self.assertRaises(worlds.SaveError):
            worlds.apply(self.scan(), self.codec)
        self.assertEqual(contents(self.folder), self.before)

    def test_failed_staging_leaves_live_tree_unchanged(self):
        with patch.object(worlds.os, "fsync", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                worlds.apply(self.scan(), self.codec)
        self.assertEqual(contents(self.folder), self.before)

    def test_backup_cannot_be_inside_the_world(self):
        with self.assertRaises(worlds.SaveError):
            worlds.apply(self.scan(), self.codec, root=self.folder / "nested")
        self.assertEqual(contents(self.folder), self.before)

    def test_damaged_backup_prevents_write(self):
        copy = worlds.shutil.copytree

        def incomplete(src, dst, *args, **kwargs):
            target = copy(src, dst, *args, **kwargs)
            if Path(src) == self.folder:
                (Path(dst) / "LevelMeta.sav").write_bytes(b"bad copy")
            return target

        with patch.object(worlds.shutil, "copytree", side_effect=incomplete):
            with self.assertRaises(worlds.SaveError):
                worlds.apply(self.scan(), self.codec)
        self.assertEqual(contents(self.folder), self.before)

    def test_detects_failed_post_write_check_and_retains_backup(self):
        def damaged_install(src, dst):
            Path(dst).write_bytes(b"unexpected contents")

        with patch.object(worlds.os, "replace", side_effect=damaged_install):
            with self.assertRaises(worlds.SaveError) as caught:
                worlds.apply(self.scan(), self.codec)
        backup = next(self.backups.glob("*/" + self.folder.name))
        self.assertIn(str(backup), str(caught.exception))
        self.assertEqual(contents(backup), self.before)

    def test_rejects_unsupported_and_incomplete_worlds(self):
        extra = self.players / ("b" * 32 + ".sav")
        extra.write_bytes(b"second player")
        with self.assertRaises(worlds.SaveError):
            self.scan()
        extra.unlink()
        (self.folder / "LevelMeta.sav").unlink()
        with self.assertRaises(worlds.SaveError):
            self.scan()
        self.assertFalse(self.backups.exists())

    def test_rejects_bad_container_or_invalid_world(self):
        blob = self.path.read_bytes()
        for raw in (blob[:-1], blob[:8] + b"BAD!" + blob[12:], b"", self.codec.encode(b"GVAS")):
            self.path.write_bytes(raw)
            with self.assertRaises((codec.CodecError, guild_format.FormatError)):
                self.scan()
            self.assertEqual(self.path.read_bytes(), raw)
        self.assertFalse(self.backups.exists())


if __name__ == "__main__":
    unittest.main()
