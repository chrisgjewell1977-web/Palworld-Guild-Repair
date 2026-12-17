"""Narrow, lossless guild repair for decompressed single-player Level.sav data.

The character map already stores the owner and instance IDs used in the guild
index. Only append missing pairs when every character belongs to the same
player and guild, and every existing index entry agrees with the character map.
All unrelated data stays in its original serialized form.
"""

from dataclasses import dataclass
import re
import struct


class FormatError(ValueError):
    """The world cannot be safely edited with this layout."""


@dataclass(frozen=True)
class Report:
    """Counts exclude the human player."""

    total: int
    listed: int
    missing: int


def _check(condition: bool, reason: str) -> None:
    if not condition:
        raise FormatError(reason)


def _text(name: str) -> bytes:
    """An ASCII Unreal FString including its byte count and terminator."""
    return struct.pack("<I", len(name) + 1) + name.encode("ascii") + b"\0"


def _tag(name: str, kind: str) -> bytes:
    return _text(name) + _text(kind + "Property")


_END = _text("None")
_MAP = _text("StructProperty") * 2 + b"\0"
_BYTES = _text("ByteProperty") + b"\0"
_GUID = _text("Guid") + bytes(17)
_PLAYER = _tag("IsPlayer", "Bool")
_TRUE = bytes(8) + b"\x01\0"


@dataclass
class _Reader:
    """Read within one declared property. Offsets are absolute in the GVAS."""

    data: bytes
    pos: int
    end: int

    def take(self, size: int) -> bytes:
        start = self.pos
        _check(0 <= size <= self.end - start, "Truncated data or invalid property length.")
        self.pos += size
        return self.data[start:self.pos]

    def expect(self, token: bytes, label: str) -> None:
        _check(self.take(len(token)) == token, f"Unexpected layout at {label}.")

    def finish(self, label: str) -> None:
        _check(self.pos == self.end, f"Unexpected extra data in {label}.")

    def number(self) -> int:
        return int.from_bytes(self.take(4), "little")

    def identity(self) -> bytes:
        value = self.take(16)
        _check(any(value), "A required GUID is empty.")
        return value

    def field(self, name: str, kind: str, metadata: bytes) -> "_Reader":
        self.expect(_tag(name, kind), name)
        size = self.number()
        self.expect(bytes(4), name + " array index")
        self.expect(metadata, name + " type metadata")
        start = self.pos
        _check(size <= self.end - start, f"{name} extends past its container.")
        self.pos += size
        return _Reader(self.data, start, self.pos)

    def array(self, name: str) -> "_Reader":
        part = self.field(name, "Array", _BYTES)
        length = part.number()
        _check(length == part.end - part.pos, f"Invalid byte count for {name}.")
        return part

    def guid_property(self, name: str) -> bytes:
        part = self.field(name, "Struct", _GUID)
        value = part.identity()
        part.finish(name)
        return value

    def unique(self, token: bytes, label: str) -> int:
        start = self.data.find(token, self.pos, self.end)
        _check(start >= 0 and self.data.find(token, start + 1, self.end) == -1,
               f"Expected one {label}.")
        return start

    def rows(self) -> range:
        self.expect(bytes(4), "map removal count")
        return range(self.number())


@dataclass(frozen=True)
class _Guild:
    group_id: bytes
    handles: tuple[bytes, ...]
    length_fields: tuple[int, ...]
    count_at: int
    insert_at: int


def _read_guild(payload: _Reader, group_id: bytes, sizes: tuple[int, ...]) -> _Guild:
    _check(payload.number() == 33, "Unsupported guild identifier length.")
    _check(re.fullmatch(rb"[0-9A-Fa-f]{32}\x00", payload.take(33)) is not None,
           "Unsupported guild identifier.")
    count_at = payload.pos
    count = payload.number()
    _check(0 < count <= (payload.end - payload.pos) // 32, "Invalid guild member count.")
    handles = tuple(payload.identity() + payload.identity() for _ in range(count))
    _check(len(set(handles)) == count, "The guild already has duplicate entries.")

    # In this layout the admin, member count, and only member are consecutive.
    # Base, rank, and display-name fields elsewhere in this tail vary in size.
    uid = handles[0][:16]
    _check(not payload.data.startswith(uid, payload.pos, payload.end),
           "Possible uncounted guild entry after the declared member list.")
    admin = uid + struct.pack("<I", 1) + uid
    at = payload.unique(admin, "single-player guild administrator and member")
    _check(at + len(admin) + 12 <= payload.end, "Truncated guild member data.")
    return _Guild(group_id, handles, sizes, count_at, payload.pos)


def _groups(world: _Reader, world_length: int) -> _Guild:
    tag = _tag("GroupSaveDataMap", "Map")
    world.pos = world.unique(tag, "group map")
    map_length = world.pos + len(tag)
    groups = world.field("GroupSaveDataMap", "Map", _MAP)
    guild = None
    seen = set()
    for _ in groups.rows():
        key = groups.identity()
        _check(key not in seen, "Duplicate group ID.")
        seen.add(key)
        kind = groups.field("GroupType", "Enum", _text("EPalGroupType") + b"\0")
        value = kind.take(kind.end - kind.pos)
        array_length = groups.pos + len(_tag("RawData", "Array"))
        payload = groups.array("RawData")
        byte_count = payload.pos - 4
        _check(payload.identity() == key, "A group key differs from its stored ID.")
        if value == _text("EPalGroupType::Guild"):
            _check(guild is None, "World contains more than one guild.")
            sizes = (world_length, map_length, array_length, byte_count)
            guild = _read_guild(payload, key, sizes)
        else:
            _check(value == _text("EPalGroupType::Organization"), "Unsupported group type.")
        groups.array("CustomVersionData")
        groups.expect(_END, "group terminator")
    groups.finish("group map")
    if guild is None:
        raise FormatError("No player guild found.")
    return guild


def _character(row: _Reader, guild_id: bytes, uid: bytes) -> bool:
    """Validate the character's guild and return whether this is the player."""
    payload = row.array("RawData")
    meta = _text("PalIndividualCharacterSaveParameter") + bytes(17)
    stats = payload.field("SaveParameter", "Struct", meta)
    payload.expect(_END + bytes(4), "character terminator")
    _check(payload.identity() == guild_id, "A character belongs to another guild.")
    payload.expect(bytes(4), "character trailer")
    payload.finish("character data")
    row.array("CustomVersionData")
    row.expect(_END, "character row terminator")
    body = stats.take(stats.end - stats.pos)
    _check(body.endswith(_END), "Missing character parameter terminator.")
    if _PLAYER in body:
        _check(body.count(_PLAYER) == 1 and _PLAYER + _TRUE in body,
               "Unrecognized player flag.")
        _check(_text("PalCharacterSlotId") not in body, "Ambiguous player record.")
        return True

    _check(_tag("CharacterID", "Name") in body and _tag("SlotId", "Struct") in body
           and _text("PalCharacterSlotId") in body, "Unrecognized Pal record.")
    # Base workers can omit this optional field. Their map key still has a UID.
    owner = _text("OwnerPlayerUId")
    if owner in body:
        stats.pos = stats.end - len(body)
        stats.pos = stats.unique(owner, "owner ID")
        _check(stats.guid_property("OwnerPlayerUId") == uid, "Pal owner ID mismatch.")
    return False


def _characters(world: _Reader, guild: _Guild) -> tuple[bytes, ...]:
    chars = world.field("CharacterSaveParameterMap", "Map", _MAP)
    # Require the group map to start at an actual field boundary. The bytes
    # between the two maps are unrelated serialized arrays and maps of structs.
    _check(world.data.startswith(_tag("MapObjectSaveData", "Array"), world.pos, world.end),
           "Unexpected field after the character map.")
    while world.pos < world.end:
        length = world.number()
        _check(1 < length < 256, "Unexpected world field name.")
        name = world.take(length)
        _check(name.endswith(b"\0"), "Invalid world field name.")
        if world.data.startswith(_text("MapProperty"), world.pos):
            metadata = _MAP
            world.expect(_text("MapProperty"), "map property")
        else:
            metadata = _text("StructProperty") + b"\0"
            world.expect(_text("ArrayProperty"), "array property")
        length = world.number()
        world.expect(bytes(4) + metadata, "world collection")
        _check(length <= world.end - world.pos, "Overlapping world properties.")
        world.pos += length
    uid = guild.handles[0][:16]
    player = None
    keys = set()
    pals = []
    for _ in chars.rows():
        owner = chars.guid_property("PlayerUId")
        instance = chars.guid_property("InstanceId")
        _check(owner == uid, "Multiple players or a mismatched character owner.")
        key = owner + instance
        _check(key not in keys, "Duplicate character instance ID.")
        keys.add(key)
        chars.field("DebugName", "Str", b"\0")
        chars.expect(_END, "character key terminator")
        if _character(chars, guild.group_id, owner):
            _check(player is None, "Multiple player records.")
            player = key
        else:
            pals.append(key)
    chars.finish("character map")
    present = set(guild.handles)
    _check(player in present, "The guild lacks a matching player record.")
    _check(present <= keys, "The guild has unknown or mismatched members.")
    return tuple(key for key in pals if key not in present)


def _parse(raw: bytes) -> tuple[_Guild, tuple[bytes, ...]]:
    root = _Reader(raw, 0, len(raw))
    root.expect(b"GVAS" + struct.pack("<I", 3), "GVAS header")
    tag = _tag("worldSaveData", "Struct")
    root.pos = root.unique(tag, "world save structure")
    size_at = root.pos + len(tag)
    world = root.field("worldSaveData", "Struct", _text("PalWorldSaveData") + bytes(17))
    root.expect(_END + bytes(4), "save terminator")
    root.finish("world save")
    _check(raw.endswith(_END + _END + bytes(4)), "Missing world terminator.")
    world.unique(_tag("CharacterSaveParameterMap", "Map"), "character map")
    world.unique(_text("EPalGroupType::Guild") + _tag("RawData", "Array"), "player guild")
    # Keep each map inside the enclosing world and disallow overlapping maps.
    groups = _Reader(raw, world.pos, world.end - len(_END))
    guild = _groups(groups, size_at)
    world.end = guild.length_fields[1] - len(_tag("GroupSaveDataMap", "Map"))
    return guild, _characters(world, guild)


def analyze(raw: bytes, player_stem: str | None = None) -> Report:
    guild, missing = _parse(raw)
    if player_stem is not None:
        # Unreal stores a GUID as four little-endian uint32 values.
        uid = ''.join(f'{part:08x}' for part in struct.unpack('<4I', guild.handles[0][:16]))
        _check(uid == player_stem.lower(), 'The player file does not belong to this guild.')
    listed = len(guild.handles) - 1
    return Report(listed + len(missing), listed, len(missing))


def repair(raw: bytes) -> bytes:
    """Append missing pairs, reparse, then reverse the edit to prove isolation."""
    guild, missing = _parse(raw)
    if not missing:
        return raw
    additions = b"".join(missing)
    pos = guild.insert_at
    output = bytearray(raw)
    output[pos:pos] = additions
    edits = [(offset, len(additions)) for offset in guild.length_fields]
    edits.append((guild.count_at, len(missing)))
    for offset, delta in edits:
        value = struct.unpack_from("<I", raw, offset)[0] + delta
        _check(value < 2**31, "Guild repair exceeds supported save size.")
        struct.pack_into("<I", output, offset, value)
    result = bytes(output)
    updated, remaining = _parse(result)
    _check(not remaining and updated.handles == guild.handles + missing,
           "Repaired membership verification failed.")

    del output[pos:pos + len(additions)]
    for offset, delta in edits:
        value = struct.unpack_from("<I", output, offset)[0]
        struct.pack_into("<I", output, offset, value - delta)
    _check(output == raw, "The repair changed unrelated data.")
    return result
