#!/usr/bin/env python3
"""Inspect known packet defaults without executing or modifying the recovered PE."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct

SOURCE_SHA256 = "0cc6d997406b72c0139c34fe1b9733690f7f732c15257a39c103092963177516"
RATE_TO_SERVER = 0x7F1184
RATE_TO_CLIENT = 0x7F118C
DIVISION_ADDRESS = 0x5E0A4C
DIVISION_BYTES = bytes.fromhex(
    "33d2b800040000f7f333d2a388117f00b800040000f7f639818c010000750839b990010000741889818c010000a1"
)


def inspect(path: Path) -> dict:
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != SOURCE_SHA256:
        raise ValueError("executable identity differs from the approved untouched 2015 profile")
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[:2] != b"MZ" or data[pe:pe + 4] != b"PE\0\0":
        raise ValueError("invalid PE identity")
    optional = pe + 24
    image_base = struct.unpack_from("<I", data, optional + 28)[0]
    optional_size = struct.unpack_from("<H", data, pe + 20)[0]
    sections = []
    for index in range(struct.unpack_from("<H", data, pe + 6)[0]):
        start = optional + optional_size + index * 40
        virtual_size, virtual_address, raw_size, raw_offset = struct.unpack_from("<IIII", data, start + 8)
        sections.append((virtual_address, virtual_size, raw_size, raw_offset))

    def read(address: int, size: int) -> bytes:
        relative = address - image_base
        for virtual_address, _, raw_size, raw_offset in sections:
            offset = relative - virtual_address
            if 0 <= offset and offset + size <= raw_size:
                result = data[raw_offset + offset:raw_offset + offset + size]
                if len(result) == size:
                    return result
        raise ValueError("code anchor is not backed by file bytes")

    if read(DIVISION_ADDRESS, len(DIVISION_BYTES)) != DIVISION_BYTES:
        raise ValueError("packet scheduler code anchor differs")
    rates = [struct.unpack("<I", read(address, 4))[0] for address in (RATE_TO_SERVER, RATE_TO_CLIENT)]
    if rates != [32, 13]:
        raise ValueError("packet-rate defaults differ")
    return {
        "schema": "ov.legacy-timing-static/v1",
        "executable_sha256": digest,
        "packet_rates": {"client_to_server": rates[0], "server_to_client_proposal": rates[1]},
        "packet_interval_formula": "integer 1024 / rate",
        "compiled_intervals_ms": [1024 // rate for rate in rates],
        "anchors": {"rate_to_server": hex(RATE_TO_SERVER), "rate_to_client": hex(RATE_TO_CLIENT),
                    "division": hex(DIVISION_ADDRESS), "division_bytes": DIVISION_BYTES.hex()},
        "simulation_tick": {"microseconds": 32000, "state": "provisional_not_proven_by_this_probe"},
        "dynamic_packet_trace": "not_measured",
        "historical_production_server": "unavailable",
        "rendering_independence": "not_proven_by_this_probe",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    args = parser.parse_args()
    print(json.dumps(inspect(args.executable), indent=2))


if __name__ == "__main__":
    main()
