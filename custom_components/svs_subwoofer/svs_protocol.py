"""SVS Subwoofer BLE Protocol Implementation.

Extracted and refactored from pySVS.py by Logon84.
https://github.com/logon84/pySVS
"""

from __future__ import annotations

import logging
from binascii import crc_hqx, hexlify
from dataclasses import dataclass
from typing import Any

_LOGGER = logging.getLogger(__name__)

# Frame constants
FRAME_PREAMBLE = b"\xaa"

# Threshold for detecting negative values in the SVS protocol encoding.
# Values >= this threshold are treated as negative (two's complement style with XOR mask).
NEGATIVE_VALUE_THRESHOLD = 0xF000

# Frame type lookup for encoding/decoding
SVS_FRAME_TYPES: dict[str, bytes] = {
    "PRESETLOADSAVE": b"\x07\x04",
    "MEMWRITE": b"\xf0\x1f",
    "MEMREAD": b"\xf1\x1f",
    "READ_RESP": b"\xf2\x00",
    "RESET": b"\xf3\x1f",
    "SUB_INFO1": b"\xf4\x1f",
    "SUB_INFO1_RESP": b"\xf5\x00",
    "SUB_INFO2": b"\xfc\x1f",
    "SUB_INFO2_RESP": b"\xfd\x00",
    "SUB_INFO3": b"\xfe\x1f",
    "SUB_INFO3_RESP": b"\xff\x00",
}


@dataclass
class SVSParameter:
    """Parameter definition for SVS subwoofer."""

    id: int
    offset: int
    limits: list[Any]
    limits_type: int | str  # 0=continuous, 1=discrete, 2=string, 3=blank, "group"
    n_bytes: int
    reset_id: int


# Complete parameter registry from pySVS.py
SVS_PARAMS: dict[str, SVSParameter] = {
    "FULL_SETTINGS": SVSParameter(
        id=4, offset=0x0, limits=[None], limits_type="group", n_bytes=52, reset_id=-1
    ),
    "DISPLAY": SVSParameter(
        id=4, offset=0x0, limits=[0, 1, 2], limits_type=1, n_bytes=2, reset_id=0
    ),
    "DISPLAY_TIMEOUT": SVSParameter(
        id=4,
        offset=0x2,
        limits=[0, 10, 20, 30, 40, 50, 60],
        limits_type=1,
        n_bytes=2,
        reset_id=1,
    ),
    "STANDBY": SVSParameter(
        id=4, offset=0x4, limits=[0, 1, 2], limits_type=1, n_bytes=2, reset_id=2
    ),
    "BRIGHTNESS": SVSParameter(
        id=4,
        offset=0x6,
        limits=[0, 1, 2, 3, 4, 5, 6, 7],
        limits_type=1,
        n_bytes=2,
        reset_id=14,
    ),
    "LOW_PASS_FILTER_ALL_SETTINGS": SVSParameter(
        id=4, offset=0x8, limits=[None], limits_type="group", n_bytes=6, reset_id=3
    ),
    "LOW_PASS_FILTER_ENABLE": SVSParameter(
        id=4, offset=0x8, limits=[0, 1], limits_type=1, n_bytes=2, reset_id=3
    ),
    "LOW_PASS_FILTER_FREQ": SVSParameter(
        id=4, offset=0xA, limits=[30, 200], limits_type=0, n_bytes=2, reset_id=3
    ),
    "LOW_PASS_FILTER_SLOPE": SVSParameter(
        id=4, offset=0xC, limits=[6, 12, 18, 24], limits_type=1, n_bytes=2, reset_id=3
    ),
    "PEQ1_ALL_SETTINGS": SVSParameter(
        id=4, offset=0xE, limits=[None], limits_type="group", n_bytes=8, reset_id=5
    ),
    "PEQ1_ENABLE": SVSParameter(
        id=4, offset=0xE, limits=[0, 1], limits_type=1, n_bytes=2, reset_id=5
    ),
    "PEQ1_FREQ": SVSParameter(
        id=4, offset=0x10, limits=[20, 200], limits_type=0, n_bytes=2, reset_id=5
    ),
    "PEQ1_BOOST": SVSParameter(
        id=4, offset=0x12, limits=[-12.0, 6.0], limits_type=0, n_bytes=2, reset_id=5
    ),
    "PEQ1_QFACTOR": SVSParameter(
        id=4, offset=0x14, limits=[0.2, 10.0], limits_type=0, n_bytes=2, reset_id=5
    ),
    "PEQ2_ALL_SETTINGS": SVSParameter(
        id=4, offset=0x16, limits=[None], limits_type="group", n_bytes=8, reset_id=5
    ),
    "PEQ2_ENABLE": SVSParameter(
        id=4, offset=0x16, limits=[0, 1], limits_type=1, n_bytes=2, reset_id=5
    ),
    "PEQ2_FREQ": SVSParameter(
        id=4, offset=0x18, limits=[20, 200], limits_type=0, n_bytes=2, reset_id=5
    ),
    "PEQ2_BOOST": SVSParameter(
        id=4, offset=0x1A, limits=[-12.0, 6.0], limits_type=0, n_bytes=2, reset_id=5
    ),
    "PEQ2_QFACTOR": SVSParameter(
        id=4, offset=0x1C, limits=[0.2, 10.0], limits_type=0, n_bytes=2, reset_id=5
    ),
    "PEQ3_ALL_SETTINGS": SVSParameter(
        id=4, offset=0x1E, limits=[None], limits_type="group", n_bytes=8, reset_id=5
    ),
    "PEQ3_ENABLE": SVSParameter(
        id=4, offset=0x1E, limits=[0, 1], limits_type=1, n_bytes=2, reset_id=5
    ),
    "PEQ3_FREQ": SVSParameter(
        id=4, offset=0x20, limits=[20, 200], limits_type=0, n_bytes=2, reset_id=5
    ),
    "PEQ3_BOOST": SVSParameter(
        id=4, offset=0x22, limits=[-12.0, 6.0], limits_type=0, n_bytes=2, reset_id=5
    ),
    "PEQ3_QFACTOR": SVSParameter(
        id=4, offset=0x24, limits=[0.2, 10.0], limits_type=0, n_bytes=2, reset_id=5
    ),
    "ROOM_GAIN_ALL_SETTINGS": SVSParameter(
        id=4, offset=0x26, limits=[None], limits_type="group", n_bytes=6, reset_id=8
    ),
    "ROOM_GAIN_ENABLE": SVSParameter(
        id=4, offset=0x26, limits=[0, 1], limits_type=1, n_bytes=2, reset_id=8
    ),
    "ROOM_GAIN_FREQ": SVSParameter(
        id=4, offset=0x28, limits=[25, 31, 40], limits_type=1, n_bytes=2, reset_id=8
    ),
    "ROOM_GAIN_SLOPE": SVSParameter(
        id=4, offset=0x2A, limits=[6, 12], limits_type=1, n_bytes=2, reset_id=8
    ),
    "VOLUME": SVSParameter(
        id=4, offset=0x2C, limits=[-60, 0], limits_type=0, n_bytes=2, reset_id=12
    ),
    "PHASE": SVSParameter(
        id=4, offset=0x2E, limits=[0, 180], limits_type=0, n_bytes=2, reset_id=9
    ),
    "POLARITY": SVSParameter(
        id=4, offset=0x30, limits=[0, 1], limits_type=1, n_bytes=2, reset_id=10
    ),
    "PORTTUNING": SVSParameter(
        id=4, offset=0x32, limits=[20, 30], limits_type=1, n_bytes=2, reset_id=11
    ),
    # The settings saved in each preset, laid out as the current ones are. Read
    # only to see whether anything was ever saved there
    "PRESET1EMPTY": SVSParameter(
        id=5, offset=0x0, limits=[None], limits_type=3, n_bytes=52, reset_id=-1
    ),
    "PRESET2EMPTY": SVSParameter(
        id=6, offset=0x0, limits=[None], limits_type=3, n_bytes=52, reset_id=-1
    ),
    "PRESET3EMPTY": SVSParameter(
        id=7, offset=0x0, limits=[None], limits_type=3, n_bytes=52, reset_id=-1
    ),
    "PRESET1NAME": SVSParameter(
        id=8, offset=0x0, limits=[""], limits_type=2, n_bytes=8, reset_id=13
    ),
    "PRESET2NAME": SVSParameter(
        id=9, offset=0x0, limits=[""], limits_type=2, n_bytes=8, reset_id=13
    ),
    "PRESET3NAME": SVSParameter(
        id=0xA, offset=0x0, limits=[""], limits_type=2, n_bytes=8, reset_id=13
    ),
    "PRESET1LOAD": SVSParameter(
        id=0x18, offset=0x1, limits=[None], limits_type=-1, n_bytes=0, reset_id=-1
    ),
    "PRESET2LOAD": SVSParameter(
        id=0x19, offset=0x1, limits=[None], limits_type=-1, n_bytes=0, reset_id=-1
    ),
    "PRESET3LOAD": SVSParameter(
        id=0x1A, offset=0x1, limits=[None], limits_type=-1, n_bytes=0, reset_id=-1
    ),
    "PRESET4LOAD": SVSParameter(
        id=0x1B, offset=0x1, limits=[None], limits_type=-1, n_bytes=0, reset_id=-1
    ),
    "PRESET1SAVE": SVSParameter(
        id=0x1C, offset=0x1, limits=[None], limits_type=-1, n_bytes=0, reset_id=-1
    ),
    "PRESET2SAVE": SVSParameter(
        id=0x1D, offset=0x1, limits=[None], limits_type=-1, n_bytes=0, reset_id=-1
    ),
    "PRESET3SAVE": SVSParameter(
        id=0x1E, offset=0x1, limits=[None], limits_type=-1, n_bytes=0, reset_id=-1
    ),
}


def bytes_to_hex_str(bytes_input: bytes) -> str:
    """Convert bytes to hex string."""
    return hexlify(bytes_input).decode("utf-8")


def svs_encode(ftype: str, param: str, data: Any = "") -> tuple[bytes, str]:
    """Encode a command frame for the SVS subwoofer.

    Returns tuple of (frame_bytes, metadata_string).
    """
    if ftype in ["SUB_INFO1", "SUB_INFO2", "SUB_INFO3"]:
        # Subwoofer info requests carry no parameter, just a single zero byte
        frame = b"\x00"
        frame = (
            FRAME_PREAMBLE
            + SVS_FRAME_TYPES[ftype]
            + (len(frame) + 7).to_bytes(2, "little")
            + frame
        )
        return (frame + crc_hqx(frame, 0).to_bytes(2, "little"), ftype)

    param_info = SVS_PARAMS.get(param)
    if param_info is None:
        _LOGGER.error("Unknown parameter: %s", param)
        return (b"", "")

    frame = b""

    if ftype == "PRESETLOADSAVE" and param_info.id >= 0x18:
        # Preset load/save frame
        frame = (
            param_info.id.to_bytes(4, "little")
            + param_info.offset.to_bytes(2, "little")
            + param_info.n_bytes.to_bytes(2, "little")
        )

    elif (
        ftype == "MEMWRITE"
        and param_info.id <= 0xA
        and param_info.limits_type != "group"
    ):
        # Memory write frame with data
        if isinstance(data, str) and len(data) > 0 and param_info.limits_type == 2:
            # String data (preset names)
            encoded_data = bytes(data.ljust(param_info.n_bytes, "\x00"), "utf-8")[
                : param_info.n_bytes
            ]
        elif isinstance(data, (int, float)):
            # Numeric data
            if param_info.limits_type == 1:
                # Discrete values - check if in allowed list
                if data not in param_info.limits:
                    _LOGGER.error("Value %s not in allowed values for %s", data, param)
                    return (b"", "")
            elif param_info.limits_type == 0:
                # Continuous values - check range
                if not (min(param_info.limits) <= data <= max(param_info.limits)):
                    _LOGGER.error("Value %s out of range for %s", data, param)
                    return (b"", "")

            # Encode numeric value (handles negative numbers)
            mask = 0 if data >= 0 else 0xFFFF
            encoded_data = ((int(10 * abs(data)) ^ mask) + (mask % 2)).to_bytes(
                2, "little"
            )
        else:
            _LOGGER.error("Invalid value type for %s: %s", param, type(data))
            return (b"", "")

        frame = (
            param_info.id.to_bytes(4, "little")
            + param_info.offset.to_bytes(2, "little")
            + param_info.n_bytes.to_bytes(2, "little")
            + encoded_data
        )

    elif ftype == "MEMREAD" and param_info.id <= 0xA:
        # Memory read frame
        frame = (
            param_info.id.to_bytes(4, "little")
            + param_info.offset.to_bytes(2, "little")
            + param_info.n_bytes.to_bytes(2, "little")
        )

    elif ftype == "RESET" and param_info.id <= 0xA:
        # Reset frame
        frame = param_info.reset_id.to_bytes(1, "little")

    else:
        _LOGGER.error("Unknown frame type: %s", ftype)
        return (b"", "")

    # Build complete frame with preamble, type, length, and CRC
    frame_type_bytes = SVS_FRAME_TYPES.get(ftype, b"")
    frame = (
        FRAME_PREAMBLE
        + frame_type_bytes
        + (len(frame) + 7).to_bytes(2, "little")
        + frame
    )
    frame = frame + crc_hqx(frame, 0).to_bytes(2, "little")

    # Build metadata string for logging
    meta = f"{ftype} [{param}] {data}" if data != "" else f"{ftype} [{param}]"

    return (frame, meta)


def svs_decode(frame: bytes) -> dict[str, Any]:
    """Decode a response frame from the SVS subwoofer.

    Returns dictionary with decoded values and frame metadata.
    """
    result: dict[str, Any] = {
        "FRAME_RECOGNIZED": False,
        "ATTRIBUTES": [],
        "VALIDATED_VALUES": {},
    }

    if len(frame) < 7:
        return result

    # Check preamble
    if frame[0] != int.from_bytes(FRAME_PREAMBLE, "little"):
        return result

    # Check frame length
    frame_length = int.from_bytes(frame[3:5], "little")
    if frame_length != len(frame):
        return result

    # Check CRC
    expected_crc = crc_hqx(frame[:-2], 0).to_bytes(2, "little")
    if frame[-2:] != expected_crc:
        _LOGGER.debug("CRC mismatch in frame")
        return result

    result["FRAME_RECOGNIZED"] = True

    # Identify frame type
    frame_type = "UNKNOWN"
    for key, value in SVS_FRAME_TYPES.items():
        if value == frame[1:3]:
            frame_type = key
            break

    result["FRAME_TYPE"] = frame_type

    # Strip preamble, type, length, and CRC for parsing
    payload = frame[5:-2]

    # Handle response frames with padding
    if "RESP" in frame_type and len(payload) >= 4:
        # Skip 4-byte padding
        payload = payload[4:]

    # Parse based on frame type
    if frame_type in ["MEMWRITE", "MEMREAD", "READ_RESP", "PRESETLOADSAVE"]:
        if len(payload) < 8:
            return result

        param_id = int.from_bytes(payload[:4], "little")
        mem_start = int.from_bytes(payload[4:6], "little")
        mem_size = int.from_bytes(payload[6:8], "little")
        data_payload = payload[8:]

        # Find matching parameters and decode values
        for offset in range(0, mem_size or 2, 2):
            for param_name, param_info in SVS_PARAMS.items():
                if param_info.limits_type == "group":
                    continue
                if param_info.id != param_id:
                    continue
                if (mem_start + offset) != param_info.offset:
                    continue

                # Found matching parameter
                result["ATTRIBUTES"].append(param_name)

                if (
                    frame_type in ["READ_RESP", "MEMWRITE"]
                    and len(data_payload) >= param_info.n_bytes
                ):
                    # Decode the value, and always step past its bytes so a
                    # rejected value cannot shift every value after it
                    raw_bytes = data_payload[: param_info.n_bytes]
                    data_payload = data_payload[param_info.n_bytes :]

                    if param_info.limits_type == 2:
                        # String value
                        # A bad byte must not stop the frame from decoding
                        value = raw_bytes.decode("utf-8", errors="replace").rstrip(
                            "\x00"
                        )
                    elif param_info.limits_type == 3:
                        # Memory that was never written is all 0xFF. The first
                        # four values (display and standby) are not part of a
                        # preset, so they are blank in a saved one too
                        value = not raw_bytes[8:].strip(b"\xff")
                    else:
                        # Numeric value
                        raw_int = int.from_bytes(raw_bytes, "little")
                        mask = 0 if raw_int < NEGATIVE_VALUE_THRESHOLD else 0xFFFF
                        value = (
                            ((-1) ** (mask % 2)) * ((raw_int - (mask % 2)) ^ mask) / 10
                        )

                        # Validate value
                        if param_info.limits_type == 1:
                            valid = value in param_info.limits
                        elif param_info.limits_type == 0:
                            valid = (
                                min(param_info.limits)
                                <= value
                                <= max(param_info.limits)
                            )
                        else:
                            valid = True
                        if not valid:
                            _LOGGER.debug(
                                "Ignoring out-of-range %s value: %s", param_name, value
                            )
                            break

                        # Convert to int if it's a whole number
                        if isinstance(value, float) and value == int(value):
                            value = int(value)

                    result["VALIDATED_VALUES"][param_name] = value

                break

    elif frame_type == "SUB_INFO2_RESP" and len(payload) > 1:
        sw_ver_len = payload[0]
        if len(payload) >= 1 + sw_ver_len:
            result["VALIDATED_VALUES"]["SW_VERSION"] = payload[
                1 : 1 + sw_ver_len
            ].decode("utf-8", errors="replace")
            result["ATTRIBUTES"].append("INFO2")

    elif frame_type == "SUB_INFO3_RESP" and len(payload) > 1:
        hw_ver_len = payload[0]
        if len(payload) >= 1 + hw_ver_len:
            result["VALIDATED_VALUES"]["HW_VERSION"] = payload[
                1 : 1 + hw_ver_len
            ].decode("utf-8", errors="replace")
            result["ATTRIBUTES"].append("INFO3")

    return result


# Smallest valid frame: preamble, type, length, and CRC
MIN_FRAME_LENGTH = 7

# Largest frame accepted; anything longer is treated as a corrupt length field
MAX_FRAME_LENGTH = 512


class FrameAssembler:
    """Splits the BLE notification stream into frames.

    A frame can be split across several notifications, and one notification
    can carry the end of one frame and the start of the next. The stream is
    buffered and cut into frames using the length field in each frame header,
    so frame boundaries do not have to line up with notification boundaries.
    """

    def __init__(self) -> None:
        """Initialize frame assembler."""
        self._buffer: bytes = b""

    def add_data(self, data: bytes) -> list[dict[str, Any]]:
        """Add received data and return every frame it completes.

        Args:
            data: Received BLE notification data.

        Returns:
            Decoded frames completed by this data, in the order received.
        """
        self._buffer += bytes(data)
        frames: list[dict[str, Any]] = []

        while self._buffer:
            start = self._buffer.find(FRAME_PREAMBLE)
            if start < 0:
                _LOGGER.debug(
                    "Discarding data with no frame start: %s",
                    bytes_to_hex_str(self._buffer),
                )
                self._buffer = b""
                break
            if start > 0:
                _LOGGER.debug(
                    "Discarding data before frame start: %s",
                    bytes_to_hex_str(self._buffer[:start]),
                )
                self._buffer = self._buffer[start:]

            # Wait for the length field
            if len(self._buffer) < 5:
                break
            length = int.from_bytes(self._buffer[3:5], "little")
            if not MIN_FRAME_LENGTH <= length <= MAX_FRAME_LENGTH:
                # Not a real frame start; look for the next one
                self._buffer = self._buffer[1:]
                continue

            # Wait for the rest of the frame
            if len(self._buffer) < length:
                break

            decoded = svs_decode(self._buffer[:length])
            if not decoded["FRAME_RECOGNIZED"]:
                # Bad CRC, so the preamble byte was not a frame start
                self._buffer = self._buffer[1:]
                continue

            _LOGGER.debug(
                "Received frame: %s %s",
                decoded.get("FRAME_TYPE", "UNKNOWN"),
                decoded.get("ATTRIBUTES", []),
            )
            frames.append(decoded)
            self._buffer = self._buffer[length:]

        return frames

    def reset(self) -> None:
        """Reset the frame assembler state."""
        self._buffer = b""
