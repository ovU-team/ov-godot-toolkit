"""2015 PersistInfo v19 PNG/raw-DEFLATE decoding; no world association.

Source readers: container 0x65c6b0, common word 0x65b720, terrain 0x65b7e0,
interior 0x65c240; inflateInit2(-15) at 0x425444. Unknown words stay opaque.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import hashlib
import struct
import zlib

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_PAGE_PIXELS = 4096 * 4096
# The original reads a cache with no size cap, so none is imposed here. Hostile input stays bounded by what the file
# itself declares and then delivers: each page by its own width * height (at most MAX_PAGE_PIXELS), each interior payload
# by the group counts it states, and the artifacts of the whole cache by the sum of those declared sizes (decode_lightmap's
# `allowed`). DEFLATE cannot deliver more than 1032 bytes per compressed byte, so a file of S bytes decodes to O(1032 * S).
MAX_ITEMS = 1_000_000


class LightmapError(ValueError):
    """Malformed/unsupported cache: no partial decoded result is returned."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Reader:
    """Bounded cursor; spans are half-open offsets in this named stream."""
    data: bytes
    label: str = "file"
    pos: int = 0

    def fail(self, message: str) -> None:
        raise LightmapError(f"{self.label}@{self.pos}: {message}")

    def take(self, size: int) -> bytes:
        if size < 0 or size > len(self.data) - self.pos:
            self.fail(f"truncated: need {size} bytes")
        start = self.pos
        self.pos += size
        return self.data[start:self.pos]

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def count(self, minimum_bytes: int = 0) -> int:
        value = self.u32()
        if value > MAX_ITEMS or value * minimum_bytes > len(self.data) - self.pos:
            self.fail(f"invalid count {value}")
        return value

    def words(self) -> list[int]:
        return [self.u32() for _ in range(self.count(4))]

    def finish(self) -> None:
        if self.pos != len(self.data):
            self.fail(f"trailing data: {len(self.data) - self.pos} bytes")


def inflate_exact(data: bytes, wbits: int, limit: int, label: str) -> bytes:
    """One complete stream with bounded expansion and no compressed suffix."""
    try:
        stream = zlib.decompressobj(wbits)
        raw = stream.decompress(data, limit + 1)
        if len(raw) > limit or stream.unconsumed_tail:
            raise LightmapError(f"{label}: decompression limit exceeded")
        if not stream.eof or stream.unused_data:
            raise LightmapError(f"{label}: incomplete stream or trailing compressed data")
        return raw
    except zlib.error as exc:
        raise LightmapError(f"{label}: invalid compressed stream: {exc}") from exc


def inflate_interior_payload(compressed: bytes, label: str) -> bytes:
    """Raw DEFLATE of an interior chunk's tail, bounded by the sizes the stream states about itself.

    The tail is flag u32, count u32, count group sizes, then for each group size * 4 bytes of normals and, with the
    flag, a copy word and (copy 0) another size * 4 bytes of alarm colours (0x65c240). The first 8 + 4 * count bytes
    are inflated first, the rest is limited to what those sizes allow, so a stream that claims more than it can
    deliver, or more than the declared groups hold, is refused before it is expanded.
    Cost: O(R) time and memory for R inflated bytes, R at most 8 + 8 * count + 8 * sum(sizes).
    """
    try:
        stream = zlib.decompressobj(-15)
        head = stream.decompress(compressed, 8)
        if len(head) < 8:
            raise LightmapError(f"{label}: truncated tail header")
        flag, count = struct.unpack("<II", head)
        if count > MAX_ITEMS:
            raise LightmapError(f"{label}: invalid group count {count}")
        words = stream.decompress(stream.unconsumed_tail, 4 * count) if count else b""  # max_length 0 would mean unbounded
        if len(words) < 4 * count:
            raise LightmapError(f"{label}: truncated group sizes")
        sizes = struct.unpack(f"<{count}I", words)
        allowed = sum(sizes) * 4 * (2 if flag else 1) + (4 * count if flag else 0)
        rest = stream.decompress(stream.unconsumed_tail, allowed + 1)
        if len(rest) > allowed or stream.unconsumed_tail:
            raise LightmapError(f"{label}: stream holds more than its group counts declare")
        if not stream.eof or stream.unused_data:
            raise LightmapError(f"{label}: incomplete stream or trailing compressed data")
        return head + words + rest
    except zlib.error as exc:
        raise LightmapError(f"{label}: invalid compressed stream: {exc}") from exc


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    distances = (abs(p - a), abs(p - b), abs(p - c))
    return (a, b, c)[distances.index(min(distances))]


def read_png(reader: Reader) -> tuple[dict, bytes, bytes]:
    """Consume framed E2-profile PNG: RGB8/noninterlaced, top-first numeric RGB.

    CRC, IDAT framing, exact expansion length and all five PNG filters are
    checked. Other encodings/chunks fail explicitly instead of guessing.
    """
    start = reader.pos
    if reader.take(8) != PNG_SIGNATURE:
        reader.fail("expected PNG signature at framed page boundary")
    header = None
    idat = bytearray()
    saw_idat = False
    png_chunks = []
    while True:
        chunk_start = reader.pos
        length = struct.unpack(">I", reader.take(4))[0]
        kind = reader.take(4)
        payload = reader.take(length)
        crc = struct.unpack(">I", reader.take(4))[0]
        if zlib.crc32(kind + payload) & 0xffffffff != crc:
            reader.fail("PNG CRC mismatch")
        png_chunks.append({"type": kind.decode("ascii", errors="replace"), "span": [chunk_start, reader.pos]})
        if header is None and kind != b"IHDR":
            reader.fail("PNG IHDR must be first")
        if kind == b"IHDR":
            if header is not None or length != 13:
                reader.fail("invalid PNG IHDR")
            header = struct.unpack(">IIBBBBB", payload)
            width, height, depth, color, compression, filtering, interlace = header
            if width == 0 or height == 0 or width * height > MAX_PAGE_PIXELS:
                reader.fail("invalid PNG dimensions")
            if (depth, color, compression, filtering, interlace) != (8, 2, 0, 0, 0):
                reader.fail("unsupported PNG profile: require RGB8 noninterlaced")
        elif kind == b"IDAT":
            saw_idat = True
            idat.extend(payload)
        elif kind == b"IEND":
            if length or not saw_idat:
                reader.fail("invalid PNG IEND or missing IDAT")
            break
        else:
            reader.fail(f"unsupported PNG chunk {kind!r}")
    stride = width * 3
    filtered = inflate_exact(bytes(idat), 15, height * (stride + 1), "PNG IDAT")
    if len(filtered) != height * (stride + 1):
        reader.fail("PNG decompressed size mismatch")
    rgb = bytearray(width * height * 3)
    for y in range(height):
        offset = y * (stride + 1)
        mode = filtered[offset]
        if mode > 4:
            reader.fail("invalid PNG filter")
        row = bytearray(filtered[offset + 1:offset + 1 + stride])
        previous = rgb[(y - 1) * stride:y * stride] if y else bytes(stride)
        if mode:
            for x in range(stride):
                a = row[x - 3] if x >= 3 else 0
                b = previous[x]
                c = previous[x - 3] if x >= 3 else 0
                if mode == 1:
                    predictor = a
                elif mode == 2:
                    predictor = b
                elif mode == 3:
                    predictor = (a + b) // 2
                else:
                    predictor = _paeth(a, b, c)
                row[x] = (row[x] + predictor) & 255
        rgb[y * stride:(y + 1) * stride] = row
    png, pixels = reader.data[start:reader.pos], bytes(rgb)
    return ({"span": [start, reader.pos], "width": width, "height": height,
             "pixel_format": "RGB8", "row_order": "top_first", "png_sha256": sha256(png),
             "rgb_sha256": sha256(pixels), "png_chunks": png_chunks}, png, pixels)


def terrain_words(rgb: bytes) -> bytes:
    """0x65b8b0: byte triples (B, G, R) packed without masks into little-endian u16 B<<11|G<<6|R<<1|1."""
    if len(rgb) % 3:
        raise LightmapError("terrain RGB length is not a multiple of three")
    out = bytearray(len(rgb) // 3 * 2)
    for pixel in range(len(rgb) // 3):
        b, g, r = rgb[pixel * 3:pixel * 3 + 3]
        word = (((((b << 5) | g) << 5) | r) << 1 | 1) & 0xffff
        struct.pack_into("<H", out, pixel * 2, word)
    return bytes(out)


@dataclass
class DecodedLightmap:
    """Complete inventory and relative artifact bytes, returned only on success."""
    inventory: dict
    artifacts: dict[str, bytes] = field(default_factory=dict)


def decode_lightmap(data: bytes, source_name: str = "") -> DecodedLightmap:
    """Decode v19 PNG/raw-DEFLATE; reject unexplained bytes or unsupported variants.

    Limits bound count/decompression allocation by what the file declares (see the module header); there is no fixed
    total cap. Memory is O(P + G) for P declared page pixels and G declared group bytes. Identity/array/group semantics
    are not inferred from successful byte framing.
    """
    reader = Reader(data)
    version = reader.u32()
    if version != 19:
        reader.fail(f"unsupported version {version}")
    count = reader.count(8)
    if count == 0:
        reader.fail("chunk count must be nonzero")
    artifacts: dict[str, bytes] = {}
    chunks = []
    decoded_bytes = 0
    allowed = 0  # artifact bytes the file has declared so far (its page areas and payload sizes)

    def add_artifact(path: str, payload: bytes) -> str:
        nonlocal decoded_bytes
        decoded_bytes += len(payload)
        if decoded_bytes > allowed:
            reader.fail("decoded artifacts exceed the sizes the file declares")
        artifacts[path] = payload
        return path

    def page(ordinal: int, index: int, is_terrain: bool = False) -> dict:
        nonlocal allowed
        meta, png, rgb = read_png(reader)
        # png file, rgb8 page, and the terrain page's packed u16 words: 1 + 3 + 2 bytes per declared pixel at most.
        allowed += len(png) + 5 * meta["width"] * meta["height"]
        prefix = f"chunks/{ordinal:03d}/page-{index:03d}"
        meta["png_file"] = add_artifact(prefix + ".png", png)
        meta["rgb_file"] = add_artifact(prefix + ".rgb8", rgb)
        if is_terrain:
            if (meta["width"], meta["height"]) != (512, 512):
                reader.fail("terrain PNG must be 512 by 512")
            packed = terrain_words(rgb)
            meta["packed_u16_file"] = add_artifact(prefix + ".u16le", packed)
            meta["packed_u16_sha256"] = sha256(packed)
        return meta

    for ordinal in range(count):
        start = reader.pos
        kind, identity = reader.u32(), reader.u32()
        if kind not in (0, 1, 2):
            reader.fail(f"unsupported chunk type {kind}")
        chunk = {"ordinal": ordinal, "type": kind, "kind": ("mission", "interior", "terrain")[kind],
                 "identity_word": identity, "common_span": [start, reader.pos], "pages": []}
        if kind == 2:
            chunk["pages"].append(page(ordinal, 0, True))
        elif kind == 1:
            length_pos = reader.pos
            block_size = reader.u32()
            block_start = reader.pos
            block_end = block_start + block_size
            if block_end > len(data):
                reader.fail("truncated interior map block")
            chunk["map_block_span"] = [block_start, block_end]
            chunk["map_length_span"] = [length_pos, block_start]
            for name in ("opaque_words_0c", "opaque_words_18"):
                field_start = reader.pos
                chunk[name] = reader.words()
                chunk[name + "_span"] = [field_start, reader.pos]
            page_count = reader.count(57)
            for index in range(page_count):
                chunk["pages"].append(page(ordinal, index))
            if reader.pos != block_end:
                reader.fail("interior map block length mismatch")
            compressed_length_pos = reader.pos
            compressed_size = reader.u32()
            compressed_start = reader.pos
            compressed = reader.take(compressed_size)
            raw = inflate_interior_payload(compressed, "interior raw DEFLATE")
            # payload.bin, plus the group files cut from it (normals and alarm copies, at most the payload again twice over).
            allowed += 3 * len(raw)
            tail = Reader(raw, f"chunk[{ordinal}] decompressed")
            flag = tail.u32()
            if flag not in (0, 1):
                tail.fail("unsupported alarm-present flag")
            counts = tail.words()
            counts_end = tail.pos
            if sum(counts) * 4 > len(raw) - tail.pos:
                tail.fail("invalid color-group counts")
            groups = []
            for index, size in enumerate(counts):
                normal_start = tail.pos
                normal = tail.take(size * 4)
                prefix = f"chunks/{ordinal:03d}/group-{index:03d}"
                group = {"count": size, "normal_span": [normal_start, tail.pos],
                         "normal_file": add_artifact(prefix + ".rgba8", normal),
                         "normal_sha256": sha256(normal)}
                if flag:
                    copy_start = tail.pos
                    copy = tail.u32()
                    if copy not in (0, 1):
                        tail.fail("unsupported alarm-copy flag")
                    group["alarm_copy_normal"] = bool(copy)
                    group["alarm_copy_flag_span"] = [copy_start, tail.pos]
                    alarm_start = tail.pos
                    alarm = normal if copy else tail.take(size * 4)
                    group["alarm_span"] = [alarm_start, tail.pos]
                    group["alarm_file"] = add_artifact(prefix + "-alarm.rgba8", alarm)
                    group["alarm_sha256"] = sha256(alarm)
                groups.append(group)
            tail.finish()
            chunk.update({"compressed_length_span": [compressed_length_pos, compressed_start],
                          "compressed_span": [compressed_start, reader.pos], "compression": "raw_deflate",
                          "compressed_sha256": sha256(compressed), "decompressed_bytes": len(raw),
                          "decompressed_file": add_artifact(f"chunks/{ordinal:03d}/payload.bin", raw),
                          "decompressed_sha256": sha256(raw), "alarm_present": bool(flag),
                          "alarm_flag_span": [0, 4], "group_counts_span": [4, counts_end],
                          "group_counts": counts, "groups": groups})
        chunk["span"] = [start, reader.pos]
        chunk["sha256"] = sha256(data[start:reader.pos])
        chunks.append(chunk)
    reader.finish()
    inventory = {"schema": "ov.lightmap-decoded/v1", "source": {"name": source_name,
                 "bytes": len(data), "sha256": sha256(data)}, "version": version,
                 "declared_chunk_count": count, "decoded_chunk_count": len(chunks),
                 "header_span": [0, 8], "consumed_bytes": reader.pos, "chunks": chunks,
                 "page_count": sum(len(c["pages"]) for c in chunks),
                 "supported_variant": "version19_png_rgb8_raw_deflate",
                 "unresolved": ["identity_word semantics", "opaque word-array semantics",
                                "color group association", "raw bitmap variant"]}
    return DecodedLightmap(inventory, artifacts)
