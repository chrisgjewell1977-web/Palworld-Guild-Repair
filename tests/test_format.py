"""Synthetic GVAS records for checking the supported single-player layout.

These deliberately small fixtures model just the properties the repair reads.
All identifiers are generated here. No game data or native codec is required.
"""

import hashlib
import struct
import unittest

import guild_format


def u32(number):
    return struct.pack("<I", number)


def text(name):
    value = name.encode("ascii") + b"\0"
    return u32(len(value)) + value


def ident(name):
    return hashlib.sha256(name.encode("ascii")).digest()[:16]


HOST = ident("host")
GUILD = ident("guild")
OTHER = ident("different")
END = text("None")


def prop(name, kind, extra, data):
    header = text(name) + text(kind + "Property") + struct.pack("<Q", len(data))
    return header + extra + b"\0" + data


def record(name, kind, data):
    return prop(name, "Struct", text(kind) + bytes(16), data)


def byte_array(name, data):
    return prop(name, "Array", text("ByteProperty"), u32(len(data)) + data)


def mapping(name, rows):
    body = u32(0) + u32(len(rows)) + b"".join(rows)
    return prop(name, "Map", text("StructProperty") * 2, body)


def instance(index):
    return ident("character-" + str(index))


def character(index, *, host=HOST, guild=GUILD, owner=None, player=False):
    key = record("PlayerUId", "Guid", host) + record("InstanceId", "Guid", instance(index))
    key += prop("DebugName", "Str", b"", u32(0)) + END
    if player:
        body = prop("IsPlayer", "Bool", b"\1", b"")
    else:
        body = prop("CharacterID", "Name", b"", text("ExamplePal"))
        slot = record("ContainerId", "PalContainerId", record("ID", "Guid", ident("box")) + END)
        slot += prop("SlotIndex", "Int", b"", u32(index)) + END
        body += record("SlotId", "PalCharacterSlotId", slot)
        if owner is not None:
            body += record("OwnerPlayerUId", "Guid", owner)
    raw = record("SaveParameter", "PalIndividualCharacterSaveParameter", body + END)
    raw += END + u32(0) + guild + u32(0)
    return key + byte_array("RawData", raw) + byte_array("CustomVersionData", b"version") + END


def group(kind, guild, listed=(), *, host=HOST, member=HOST, raw_id=None):
    key = guild + prop("GroupType", "Enum", text("EPalGroupType"), text("EPalGroupType::" + kind))
    raw = (guild if raw_id is None else raw_id) + text(guild.hex()) + u32(len(listed))
    raw += b"".join(host + instance(i) for i in listed)
    raw += b"preserve-this" + member + u32(1) + member + bytes(8) + text("Example")
    return key + byte_array("RawData", raw) + byte_array("CustomVersionData", b"untouched") + END


def world(*, listed=(0, 3), pals=None, guilds=None):
    """By default the guild knows the player and only the last of three Pals."""
    chars = [character(0, player=True)]
    if pals is None:
        pals = [character(1), character(2, owner=HOST), character(3)]
    chars.extend(pals)
    if guilds is None:
        guilds = [group("Guild", GUILD, listed)]
    groups = [group("Organization", ident("npc"))] + guilds
    payload = mapping("CharacterSaveParameterMap", chars)
    payload += prop("MapObjectSaveData", "Array", text("StructProperty"), u32(0))
    payload += mapping("GroupSaveDataMap", groups) + END
    return b"GVAS" + u32(3) + record("worldSaveData", "PalWorldSaveData", payload) + END + u32(0)


class GuildFormatTests(unittest.TestCase):
    def assert_rejected(self, raw):
        for operation in (guild_format.analyze, guild_format.repair):
            with self.subTest(operation=operation.__name__):
                with self.assertRaises(guild_format.FormatError):
                    operation(raw)

    def test_repairs_exactly_the_missing_handles(self):
        original = world()
        before = guild_format.analyze(original)
        self.assertEqual((before.total, before.listed, before.missing), (3, 1, 2))
        fixed = guild_format.repair(original)
        # Independently construct the entire expected output, including all
        # nested sizes, original order, opaque data and trailing properties.
        self.assertEqual(fixed, world(listed=(0, 3, 1, 2)))
        self.assertEqual(len(fixed) - len(original), 64)
        after = guild_format.analyze(fixed)
        self.assertEqual((after.total, after.listed, after.missing), (3, 3, 0))
        self.assertEqual(guild_format.repair(fixed), fixed)

    def test_preserves_healthy_world(self):
        original = world(listed=(2, 0, 3, 1))
        self.assertEqual(guild_format.analyze(original).missing, 0)
        self.assertEqual(guild_format.repair(original), original)

    def test_uses_existing_player_identity(self):
        alternate = ident("a new single-player host")
        raw = world().replace(HOST, alternate)
        expected = world(listed=(0, 3, 1, 2)).replace(HOST, alternate)
        self.assertEqual(guild_format.repair(raw), expected)

    def test_large_repair_updates_multibyte_counts(self):
        pals = [character(i) for i in range(1, 301)]
        fixed = guild_format.repair(world(listed=(0,), pals=pals))
        self.assertEqual(fixed, world(listed=range(301), pals=pals))
        self.assertEqual(guild_format.analyze(fixed).listed, 300)

    def test_rejects_ambiguous_membership(self):
        for label, listed in [
            ("duplicate", (0, 3, 3)),
            ("unknown character", (0, 4)),
            ("missing player", (1, 2)),
            ("empty roster", ()),
        ]:
            with self.subTest(label=label):
                self.assert_rejected(world(listed=listed))

    def test_rejects_unmatched_characters(self):
        for label, pal in [
            ("repeated instance", character(3)),
            ("player reused", character(0)),
            ("different guild", character(1, guild=OTHER)),
            ("different host", character(1, host=OTHER)),
            ("foreign owner", character(1, owner=OTHER)),
            ("empty owner", character(1, owner=bytes(16))),
            ("second player", character(1, player=True)),
            ("empty instance", character(1).replace(instance(1), bytes(16))),
            ("missing slot", character(1).replace(text("SlotId"), text("Absent"))),
        ]:
            with self.subTest(label=label):
                self.assert_rejected(world(pals=[pal, character(3)]))

    def test_rejects_duplicate_owner_properties(self):
        pal = character(1, owner=HOST)
        # A second property marker inside the opaque character payload makes
        # it ambiguous which owner to trust. Keep all enclosing sizes intact.
        self.assert_rejected(world(pals=[
            pal.replace(text("PalContainerId"), text("OwnerPlayerUId")), character(3)
        ]))

    def test_rejects_inconsistent_guild(self):
        one = group("Guild", GUILD, (0, 3))
        for label, guilds in [
            ("no guild", []),
            ("multiple guilds", [one, group("Guild", OTHER)]),
            ("guild identifier", [group("Guild", OTHER, (0, 3), raw_id=GUILD)]),
            ("different player", [group("Guild", GUILD, (0, 3), member=OTHER)]),
            ("different handle owner", [group("Guild", GUILD, (0, 3), host=OTHER)]),
            ("multiple players", [one.replace(HOST + u32(1) + HOST, HOST + u32(2) + HOST)]),
        ]:
            with self.subTest(label=label):
                self.assert_rejected(world(guilds=guilds))

    def test_rejects_truncation_and_trailing_garbage(self):
        raw = world()
        for position in (0, 1, 7, len(raw) // 2, len(raw) - 13, len(raw) - 1):
            with self.subTest(position=position):
                self.assert_rejected(raw[:position])
        self.assert_rejected(raw + b"extra")
        self.assert_rejected(b"XXXX" + raw[4:])

    def test_rejects_damaged_length_fields(self):
        raw = world()
        for prefix in (
            text("worldSaveData") + text("StructProperty"),
            text("CharacterSaveParameterMap") + text("MapProperty"),
            text("GroupSaveDataMap") + text("MapProperty"),
            text("EPalGroupType::Guild") + text("RawData") + text("ArrayProperty"),
            GUILD + text(GUILD.hex()),
        ):
            offset = raw.index(prefix) + len(prefix)
            for new_size in (0, 0xFFFFFFFF):
                with self.subTest(offset=offset, size=new_size):
                    self.assert_rejected(raw[:offset] + u32(new_size) + raw[offset + 4:])

    def test_rejects_mismatched_map_counts(self):
        raw = world()
        for name in ("CharacterSaveParameterMap", "GroupSaveDataMap"):
            header = text(name) + text("MapProperty")
            offset = raw.index(header) + len(header) + 8 + 2 * len(text("StructProperty")) + 1
            with self.subTest(name=name):
                self.assert_rejected(raw[:offset] + u32(0) + u32(1) + raw[offset + 8:])

    def test_rejects_undercounted_handle_array(self):
        # The last listed Pal must not be treated as part of the guild suffix.
        marker = GUILD + text(GUILD.hex())
        malformed = world().replace(marker + u32(2), marker + u32(1))
        self.assert_rejected(malformed)


if __name__ == "__main__":
    unittest.main()
