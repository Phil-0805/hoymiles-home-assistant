"""Tests for the dependency-free chart decoder."""

import importlib.util
from pathlib import Path
import struct
import unittest

MODULE = Path(__file__).parents[1] / "custom_components/hoymiles_home/protobuf.py"
SPEC = importlib.util.spec_from_file_location("hoymiles_protobuf", MODULE)
protobuf = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(protobuf)


def varint(value: int) -> bytes:
    result = bytearray()
    while value > 0x7F:
        result.append((value & 0x7F) | 0x80)
        value >>= 7
    result.append(value)
    return bytes(result)


def length_field(number: int, value: bytes) -> bytes:
    return varint((number << 3) | 2) + varint(len(value)) + value


class TestChartDecoder(unittest.TestCase):
    def test_latest_values(self):
        series = b"".join(
            (
                length_field(1, b"MODULE_POWER"),
                length_field(2, struct.pack("<fff", 31.4, 41.3, 42.2)),
                varint(3 << 3) + varint(34000100),
                varint(4 << 3) + varint(1),
            )
        )
        chart = length_field(1, b"09:05") + length_field(2, series)
        values = protobuf.latest_values(chart)
        self.assertAlmostEqual(values["MODULE_POWER"], 42.2, places=2)

    def test_rejects_truncated_data(self):
        with self.assertRaises(protobuf.ProtobufDecodeError):
            protobuf.decode_line_chart(b"\x0a\x05x")

    def test_nonfinite_latest_value_does_not_reuse_an_old_sample(self):
        for value in (float("nan"), float("inf"), -float("inf")):
            series = length_field(1, b"MODULE_POWER") + length_field(
                2, struct.pack("<ff", 100, value)
            )
            self.assertEqual(
                protobuf.latest_values(length_field(2, series)), {"MODULE_POWER": None}
            )

    def test_wrong_device_or_port_is_not_routed_to_requested_input(self):
        def series(device, port, value):
            return length_field(
                2,
                b"".join(
                    (
                        length_field(1, b"MODULE_POWER"),
                        length_field(2, struct.pack("<f", value)),
                        varint(3 << 3) + varint(device),
                        varint(4 << 3) + varint(port),
                    )
                ),
            )

        chart = series(99, 1, 42) + series(98, 1, 900) + series(99, 2, 800)
        self.assertEqual(
            protobuf.latest_values(chart, device_id=99, port=1), {"MODULE_POWER": 42}
        )

    def test_rejects_zero_field_number(self):
        with self.assertRaises(protobuf.ProtobufDecodeError):
            protobuf.decode_line_chart(b"\x00\x00")

    def test_rejects_invalid_wire_encodings(self):
        invalid_cases = {
            "unterminated varint": b"\x80" * 10,
            "truncated float": b"\x0d\x00",
            "truncated fixed64": b"\x09\x00",
            "unsupported wire type": b"\x0b",
            "misaligned packed float": length_field(2, length_field(2, b"xyz")),
        }
        for reason, payload in invalid_cases.items():
            with (
                self.subTest(reason=reason),
                self.assertRaises(protobuf.ProtobufDecodeError),
            ):
                protobuf.decode_line_chart(payload)

    def test_keeps_single_float_and_skips_unknown_fixed64_field(self):
        series = length_field(1, b"MODULE_POWER") + b"\x15" + struct.pack("<f", 42)
        chart = b"\x21" + b"\x00" * 8 + length_field(3, b"PV") + length_field(2, series)
        self.assertEqual(protobuf.decode_line_chart(chart)["type"], "PV")
        self.assertEqual(protobuf.latest_values(chart), {"MODULE_POWER": 42})

    def test_ignores_unnamed_series(self):
        self.assertEqual(protobuf.latest_values(length_field(2, b"")), {})

    def test_date_chart_rejects_excessive_axis_and_invalid_cutoff(self):
        label = length_field(1, b"08:00")
        with self.assertRaises(protobuf.ProtobufDecodeError) as oversized:
            protobuf.latest_module_samples(label * 10001, device_id=1, port=1)
        self.assertEqual(oversized.exception.reason, "oversized_axis")
        series = length_field(1, b"MODULE_POWER") + length_field(
            2, struct.pack("<f", 42)
        )
        with self.assertRaises(protobuf.ProtobufDecodeError) as invalid:
            protobuf.latest_module_samples(
                label + length_field(2, series),
                device_id=1,
                port=1,
                latest_time="24:00",
            )
        self.assertEqual(invalid.exception.reason, "invalid_cutoff")


if __name__ == "__main__":
    unittest.main()
