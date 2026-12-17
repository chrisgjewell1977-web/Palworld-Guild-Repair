"""Account-wide repairs against unrelated synthetic worlds and a fake codec."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import automatic
import codec
import worlds
from tests import test_format as fixture
from tests.test_worlds import FakeNative, contents


def synthetic(name, count, listed):
    """Give each world distinct owner, guild, and character identifiers."""
    host = fixture.ident(name + "-owner")
    guild = fixture.ident(name + "-guild")
    with patch.object(fixture, "instance", lambda i: fixture.ident(f"{name}-{i}")):
        pals = [
            fixture.character(i, owner=host if i % 2 else None, guild=guild, host=host)
            for i in range(1, count + 1)
        ]
        rows = [fixture.group("Guild", guild, listed, host=host, member=host)]
        raw = fixture.world(pals=pals, guilds=rows)
    # The player row in the shared fixture has the default owner and guild.
    return raw.replace(fixture.HOST, host).replace(fixture.GUILD, guild)


class AutomaticTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.saves = root / "saves"
        self.backups = root / "backups"
        self.codec = codec.Container(FakeNative())
        for name, value in (("saves_folder", self.saves), ("backup_root", self.backups),
                            ("game_closed", None)):
            mock = patch.object(worlds, name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    def create(self, account, name, count=3, listed=(0,)):
        folder = self.saves / account / fixture.ident(name + "-world").hex()
        players = folder / "Players"
        players.mkdir(parents=True)
        host = fixture.ident(name + "-owner")
        stem = "".join(host[i:i+4][::-1].hex() for i in range(0, 16, 4))
        (players / (stem + ".sav")).write_bytes(b"test player")
        title = fixture.prop("WorldName", "Str", b"", fixture.text(name))
        meta = b"GVAS" + fixture.u32(3) + title
        (folder / "LevelMeta.sav").write_bytes(self.codec.encode(meta))
        path = folder / "Level.sav"
        path.write_bytes(self.codec.encode(synthetic(name, count, listed)))
        return path

    def test_repairs_each_supported_world_under_only_the_selected_account(self):
        large = self.create("101", "Highlands", 1200, (0, 1200, 1))
        small = self.create("101", "Marsh", 4, (0, 2))
        healthy = self.create("101", "Beach", 3, (0, 1, 2, 3))
        skipped = self.create("101", "Desert")
        skipped.write_bytes(b"unsupported")
        other = self.create("202", "Forest")
        nested = large.parent / "backup" / "previous" / "Level.sav"
        nested.parent.mkdir(parents=True)
        nested.write_bytes(small.read_bytes())

        original = {p: contents(p.parent) for p in (large, small, healthy, skipped, other)}
        accounts = automatic.accounts()
        self.assertEqual(set(accounts), {"101", "202"})
        self.assertCountEqual(accounts["101"], [large, small, healthy, skipped])
        self.assertEqual(accounts["202"], [other])
        results = automatic.process(accounts["101"], self.codec)
        self.assertCountEqual([r.path for r in results], accounts["101"])
        by_path = {r.path: r for r in results}
        for path, name, count, added, final in [
            (large, "Highlands", 1200, 1198, [0, 1200, 1, *range(2, 1200)]),
            (small, "Marsh", 4, 3, [0, 2, 1, 3, 4]),
        ]:
            with self.subTest(world=name):
                r = by_path[path]
                self.assertEqual((r.name, r.total, r.added, r.error), (name, count, added, ""))
                self.assertEqual(contents(r.backup), original[path])
                expected = original[path].copy()
                expected["Level.sav"] = self.codec.encode(synthetic(name, count, final))
                self.assertEqual(contents(path.parent), expected)
        self.assertNotEqual(by_path[large].backup, by_path[small].backup)
        self.assertEqual(by_path[healthy].error, "")
        self.assertTrue(by_path[skipped].error)
        for path in (healthy, skipped):
            self.assertEqual(by_path[path].added, 0)
            self.assertIsNone(by_path[path].backup)
        for path in (healthy, skipped, other):
            self.assertEqual(contents(path.parent), original[path])

        after = contents(self.saves)
        saved = contents(self.backups)
        repeated = automatic.process(automatic.accounts()["101"], self.codec)
        self.assertEqual(sum(r.added for r in repeated), 0)
        self.assertEqual(contents(self.saves), after)
        self.assertEqual(contents(self.backups), saved)

    def test_bad_player_file_does_not_block_other_worlds(self):
        mismatch = self.create("303", "Mountain")
        player = next((mismatch.parent / "Players").glob("*.sav"))
        player.rename(player.with_name(fixture.ident("someone else").hex() + ".sav"))
        before = contents(mismatch.parent)
        good = self.create("303", "Grove")
        results = automatic.process([mismatch, good], self.codec)
        by_path = {r.path: r for r in results}
        self.assertTrue(by_path[mismatch].error)
        self.assertEqual(contents(mismatch.parent), before)
        self.assertEqual(by_path[good].added, 3)
        self.assertEqual(worlds.scan(good, self.codec).counts.missing, 0)

    def test_rejects_mixed_accounts_before_writing(self):
        first = self.create("101", "Meadow")
        second = self.create("202", "Cliffs")
        before = contents(self.saves)
        for paths in ([], [first, second]):
            with self.assertRaises(worlds.SaveError):
                automatic.process(paths, self.codec)
        self.assertEqual(contents(self.saves), before)
        self.assertFalse(self.backups.exists())


if __name__ == "__main__":
    unittest.main()
