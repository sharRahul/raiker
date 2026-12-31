"""A QR code for one short text, drawn here so the text is sent to nobody.

The text is a one-time link that joins a device to the owner's account, so it
must not reach an online QR service. Byte mode, error correction M, versions 1
to 10 (213 bytes), as ISO/IEC 18004 defines them.
"""

from __future__ import annotations

#: Error-correction codewords per block, and blocks, for level M by version.
_ECC = (0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26)
_BLOCKS = (0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5)
_MASKS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)


def _raw_bits(version: int) -> int:
    bits = (16 * version + 128) * version + 64
    if version >= 2:
        aligns = version // 7 + 2
        bits -= (25 * aligns - 10) * aligns - 55
        if version >= 7:
            bits -= 36
    return bits


def _data_codewords(version: int) -> int:
    return _raw_bits(version) // 8 - _ECC[version] * _BLOCKS[version]


def _multiply(x: int, y: int) -> int:
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _divisor(degree: int) -> list[int]:
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _multiply(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _multiply(root, 2)
    return result


def _remainder(data: list[int], divisor: list[int]) -> list[int]:
    result = [0] * len(divisor)
    for byte in data:
        factor = byte ^ result.pop(0)
        result.append(0)
        result = [value ^ _multiply(part, factor) for value, part in zip(result, divisor, strict=True)]
    return result


def _codewords(payload: bytes, version: int) -> list[int]:
    capacity = _data_codewords(version) * 8
    bits = [0, 1, 0, 0]
    width = 8 if version <= 9 else 16
    bits += [(len(payload) >> i) & 1 for i in reversed(range(width))]
    bits += [(byte >> i) & 1 for byte in payload for i in reversed(range(8))]
    bits += [0] * min(4, capacity - len(bits))
    bits += [0] * (-len(bits) % 8)
    data = [int("".join(map(str, bits[i : i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = (0xEC, 0x11)
    data += [pad[i % 2] for i in range(capacity // 8 - len(data))]

    blocks, ecc = _BLOCKS[version], _ECC[version]
    raw = _raw_bits(version) // 8
    short_blocks, short_length = blocks - raw % blocks, raw // blocks
    divisor, pieces, at = _divisor(ecc), [], 0
    for index in range(blocks):
        size = short_length - ecc + (0 if index < short_blocks else 1)
        part = data[at : at + size]
        at += size
        pieces.append((part, _remainder(part, divisor)))
    longest = max(len(part) for part, _ in pieces)
    out = [part[i] for i in range(longest) for part, _ in pieces if i < len(part)]
    return out + [check[i] for i in range(ecc) for _, check in pieces]


def _penalty(rows: list[list[bool]]) -> int:
    size, score = len(rows), 0
    for lines in (rows, [list(column) for column in zip(*rows, strict=True)]):
        for line in lines:
            run = 1
            for i in range(1, size + 1):
                if i < size and line[i] == line[i - 1]:
                    run += 1
                else:
                    score += run - 2 if run >= 5 else 0
                    run = 1
            text = "".join("1" if cell else "0" for cell in line)
            for pattern in ("10111010000", "00001011101"):
                score += 40 * sum(text.startswith(pattern, i) for i in range(size - 10))
    for y in range(size - 1):
        for x in range(size - 1):
            if rows[y][x] == rows[y][x + 1] == rows[y + 1][x] == rows[y + 1][x + 1]:
                score += 3
    dark = sum(map(sum, rows))
    return score + 10 * ((abs(dark * 20 - size * size * 10) + size * size - 1) // (size * size) - 1)


def runs(rows: list[str]) -> list[list[int]]:
    """Each row as the lengths of its dark and light runs in turn, dark first.

    Sent like this because every response masks long opaque strings, and a row
    of ones and zeros is one.
    """
    out = []
    for row in rows:
        lengths, dark = [0], True
        for cell in row:
            if (cell == "1") != dark:
                lengths.append(0)
                dark = not dark
            lengths[-1] += 1
        out.append(lengths)
    return out


def encode(text: str) -> list[str]:
    """The code as rows of ``1`` (dark) and ``0``, without its quiet margin."""
    payload = text.encode("utf-8")
    for version in range(1, 11):
        if 4 + (8 if version <= 9 else 16) + 8 * len(payload) <= _data_codewords(version) * 8:
            break
    else:
        raise ValueError("qr_text_too_long")
    size = version * 4 + 17
    cells = [[False] * size for _ in range(size)]
    fixed = [[False] * size for _ in range(size)]

    def put(x: int, y: int, dark: bool) -> None:
        if 0 <= x < size and 0 <= y < size:
            cells[y][x], fixed[y][x] = dark, True

    for i in range(size):
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                put(cx + dx, cy + dy, max(abs(dx), abs(dy)) not in (2, 4))
    if version >= 2:
        count = version // 7 + 2
        step = (version * 8 + count * 3 + 5) // (count * 4 - 4) * 2
        places = [6, *reversed([size - 7 - i * step for i in range(count - 1)])]
        last = len(places) - 1
        for i, cx in enumerate(places):
            for j, cy in enumerate(places):
                if (i, j) not in ((0, 0), (0, last), (last, 0)):
                    for dy in range(-2, 3):
                        for dx in range(-2, 3):
                            put(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
    if version >= 7:
        rest = version
        for _ in range(12):
            rest = (rest << 1) ^ ((rest >> 11) * 0x1F25)
        for i in range(18):
            dark = bool(((version << 12 | rest) >> i) & 1)
            put(size - 11 + i % 3, i // 3, dark)
            put(i // 3, size - 11 + i % 3, dark)

    def put_format(mask: int) -> None:
        rest = mask  # level M is 00, so the data is the mask alone
        for _ in range(10):
            rest = (rest << 1) ^ ((rest >> 9) * 0x537)
        bits = [bool((((mask << 10 | rest) ^ 0x5412) >> i) & 1) for i in range(15)]
        for i in range(6):
            put(8, i, bits[i])
        put(8, 7, bits[6])
        put(8, 8, bits[7])
        put(7, 8, bits[8])
        for i in range(9, 15):
            put(14 - i, 8, bits[i])
        for i in range(8):
            put(size - 1 - i, 8, bits[i])
        for i in range(8, 15):
            put(8, size - 15 + i, bits[i])
        put(8, size - 8, True)

    put_format(0)
    stream = [(byte >> i) & 1 for byte in _codewords(payload, version) for i in reversed(range(8))]
    at = 0
    for right in (right if right > 6 else right - 1 for right in range(size - 1, 0, -2)):
        for step in range(size):
            for x in (right, right - 1):
                y = size - 1 - step if ((right + 1) & 2) == 0 else step
                if not fixed[y][x] and at < len(stream):
                    cells[y][x] = bool(stream[at])
                    at += 1
    data_cells = [(x, y) for y in range(size) for x in range(size) if not fixed[y][x]]
    best: tuple[int, list[str]] | None = None
    for number, mask in enumerate(_MASKS):
        put_format(number)
        rows = [row[:] for row in cells]
        for x, y in data_cells:
            rows[y][x] ^= mask(x, y)
        score = _penalty(rows)
        if best is None or score < best[0]:
            best = (score, ["".join("1" if cell else "0" for cell in row) for row in rows])
    assert best is not None  # noqa: S101 - eight masks were tried
    return best[1]
