"""Single-use camera control. No caller-selected paths, SID, filters, or deletion API."""

import json
import re
from dataclasses import dataclass, field
from enum import StrEnum

MAX_COMMAND = 256


class ProtectionCommand(StrEnum):
    START = "start"
    POLL = "poll"
    PREVIEW = "preview"
    STOP = "stop"
    RETRY_CLEANUP = "retry_cleanup"


@dataclass(frozen=True)
class ProtectionRequest:
    session: str = field(repr=False)
    sequence: int
    command: ProtectionCommand
    camera: int | None = None
    preview: bool = False

    def __post_init__(self):
        if type(self.session) is not str or not re.fullmatch("[0-9a-f]{32}", self.session):
            raise ValueError("invalid_protection_session")
        if type(self.sequence) is not int or not 0 <= self.sequence < 2**53:
            raise ValueError("invalid_protection_sequence")
        if not isinstance(self.command, ProtectionCommand):
            raise ValueError("invalid_protection_command")
        if type(self.preview) is not bool or (
            self.preview and self.command is not ProtectionCommand.START
        ):
            raise ValueError("invalid_protection_preview_consent")
        if self.command is ProtectionCommand.START:
            if type(self.camera) is not int or not 0 <= self.camera <= 10 or self.sequence != 0:
                raise ValueError("invalid_protection_start")
        elif self.camera is not None or self.sequence == 0:
            raise ValueError("invalid_protection_control")

    def encode(self):
        value = {
            "v": 1,
            "session": self.session,
            "sequence": self.sequence,
            "command": self.command.value,
        }
        if self.command is ProtectionCommand.START:
            value["camera"] = self.camera
            if self.preview:
                value["preview"] = True
        return json.dumps(value, separators=(",", ":")).encode("ascii")


def decode_request(encoded):
    if type(encoded) is not bytes or not 0 < len(encoded) <= MAX_COMMAND:
        raise ValueError("invalid_protection_message_size")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate_protection_fields")
            result[key] = value
        return result

    try:
        value = json.loads(encoded.decode("ascii"), object_pairs_hook=unique)
        if type(value) is not dict or type(value.get("v")) is not int or value["v"] != 1:
            raise ValueError("invalid_protection_version")
        command = ProtectionCommand(value.get("command"))
        fields = {"v", "session", "sequence", "command"}
        if command is ProtectionCommand.START:
            fields.add("camera")
            if "preview" in value:
                fields.add("preview")
        if set(value) != fields:
            raise ValueError("invalid_protection_fields")
        return ProtectionRequest(
            value["session"],
            value["sequence"],
            command,
            value.get("camera"),
            value.get("preview", False),
        )
    except (UnicodeError, RecursionError, TypeError) as error:
        raise ValueError("invalid_protection_message") from error
