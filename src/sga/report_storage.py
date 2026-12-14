"""Lossless compression for large, server-generated site reports."""

import base64
import json
import zlib

MAX_EXPANDED_BYTES = 250_000_000


def pack_report(report, *, allow_compression=False):
    raw = json.dumps(report).encode()
    if len(raw) <= 24_000_000:
        return report
    if (not report.get("full_site") and not allow_compression) or len(
        raw
    ) > MAX_EXPANDED_BYTES:
        raise ValueError("Report exceeds storage capacity")
    packed = {
        "sga_storage_encoding": "zlib-base64-v1",
        "data": base64.b64encode(zlib.compress(raw)).decode("ascii"),
    }
    if len(json.dumps(packed).encode()) > 24_000_000:
        raise ValueError("Report exceeds storage capacity")
    return packed


def unpack_report(report):
    if (
        not isinstance(report, dict)
        or report.get("sga_storage_encoding") != "zlib-base64-v1"
    ):
        return report
    decoder = zlib.decompressobj()
    raw = decoder.decompress(
        base64.b64decode(report["data"], validate=True), MAX_EXPANDED_BYTES + 1
    )
    if len(raw) > MAX_EXPANDED_BYTES or not decoder.eof or decoder.unused_data:
        raise ValueError("Stored report exceeds expansion limits or is invalid")
    return json.loads(raw)
