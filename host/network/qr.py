"""QR Code encoder (ISO/IEC 18004), byte mode, error correction level M.

No network calls and no third-party library. The SVG is a set of rectangles
plus one background rectangle: no images, scripts, or external references.
Text longer than 512 characters is rejected.
"""

from __future__ import annotations

MAX_QR_CHARS = 512
_QUIET = 4

# Error correction M block groups: (block count, data codewords, ec codewords).
# ISO/IEC 18004 Table 9, level M only. Index is the QR version.
_ECC_M: tuple[tuple[tuple[int, int, int], ...], ...] = (
    (),
    ((1, 16, 10),),
    ((1, 28, 16),),
    ((1, 44, 26),),
    ((2, 32, 18),),
    ((2, 43, 24),),
    ((4, 27, 16),),
    ((4, 31, 18),),
    ((2, 38, 22), (2, 39, 22)),
    ((3, 36, 22), (2, 37, 22)),
    ((4, 43, 26), (1, 44, 26)),
    ((1, 50, 30), (4, 51, 30)),
    ((6, 36, 22), (2, 37, 22)),
    ((8, 37, 22), (1, 38, 22)),
    ((4, 40, 24), (5, 41, 24)),
    ((5, 41, 24), (5, 42, 24)),
    ((7, 45, 28), (3, 46, 28)),
    ((10, 46, 28), (1, 47, 28)),
    ((9, 43, 26), (4, 44, 26)),
    ((3, 44, 26), (11, 45, 26)),
    ((3, 41, 26), (13, 42, 26)),
    ((17, 42, 26),),
    ((17, 46, 28),),
    ((4, 47, 28), (14, 48, 28)),
    ((6, 45, 28), (14, 46, 28)),
    ((8, 47, 28), (13, 48, 28)),
    ((19, 46, 28), (4, 47, 28)),
    ((22, 45, 28), (3, 46, 28)),
    ((3, 45, 28), (23, 46, 28)),
    ((21, 45, 28), (7, 46, 28)),
    ((19, 47, 28), (10, 48, 28)),
    ((2, 46, 28), (29, 47, 28)),
    ((10, 46, 28), (23, 47, 28)),
    ((14, 46, 28), (21, 47, 28)),
    ((14, 46, 28), (23, 47, 28)),
    ((12, 47, 28), (26, 48, 28)),
    ((6, 47, 28), (34, 48, 28)),
    ((29, 46, 28), (14, 47, 28)),
    ((13, 46, 28), (32, 47, 28)),
    ((40, 47, 28), (7, 48, 28)),
    ((18, 47, 28), (31, 48, 28)),
)

# Alignment-pattern centers. Index is version - 1. Version 1 has none.
_ALIGN: tuple[tuple[int, ...], ...] = (
    (),
    (6, 18),
    (6, 22),
    (6, 26),
    (6, 30),
    (6, 34),
    (6, 22, 38),
    (6, 24, 42),
    (6, 26, 46),
    (6, 28, 50),
    (6, 30, 54),
    (6, 32, 58),
    (6, 34, 62),
    (6, 26, 46, 66),
    (6, 26, 48, 70),
    (6, 26, 50, 74),
    (6, 30, 54, 78),
    (6, 30, 56, 82),
    (6, 30, 58, 86),
    (6, 34, 62, 90),
    (6, 28, 50, 72, 94),
    (6, 26, 50, 74, 98),
    (6, 30, 54, 78, 102),
    (6, 28, 54, 80, 106),
    (6, 32, 58, 84, 110),
    (6, 30, 58, 86, 114),
    (6, 34, 62, 90, 118),
    (6, 26, 50, 74, 98, 122),
    (6, 30, 54, 78, 102, 126),
    (6, 26, 52, 78, 104, 130),
    (6, 30, 56, 82, 108, 134),
    (6, 34, 60, 86, 112, 138),
    (6, 30, 58, 86, 114, 142),
    (6, 34, 62, 90, 118, 146),
    (6, 30, 54, 78, 102, 126, 150),
    (6, 24, 50, 76, 102, 128, 154),
    (6, 28, 54, 80, 106, 132, 158),
    (6, 32, 58, 84, 110, 136, 162),
    (6, 26, 54, 82, 110, 138, 166),
    (6, 30, 58, 86, 114, 142, 170),
)

_EXP = [0] * 512
_LOG = [0] * 256


def _init_gf() -> None:
    value = 1
    for i in range(255):
        _EXP[i] = value
        _LOG[value] = i
        value <<= 1
        if value & 0x100:
            value ^= 0x11D
    for i in range(255, 512):
        _EXP[i] = _EXP[i - 255]


_init_gf()
_GEN_CACHE: dict[int, list[int]] = {}


def qr_svg(text: str) -> str:
    """Return a self-contained SVG QR for ``text`` (at most 512 characters)."""
    modules = qr_modules(text)
    size = len(modules) + _QUIET * 2
    parts = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
            'shape-rendering="crispEdges">'
        ),
        f'<rect width="{size}" height="{size}" fill="#ffffff"/>',
    ]
    for row, line in enumerate(modules):
        for col, dark in enumerate(line):
            if dark:
                parts.append(
                    f'<rect x="{col + _QUIET}" y="{row + _QUIET}" '
                    'width="1" height="1" fill="#000000"/>'
                )
    parts.append("</svg>")
    svg = "".join(parts)
    return svg


def qr_modules(text: str) -> list[list[bool]]:
    """Return the module matrix, True for dark, without a quiet zone."""
    if not isinstance(text, str):
        raise TypeError("QR text must be a string.")
    if len(text) > MAX_QR_CHARS:
        raise ValueError("QR text is limited to 512 characters.")
    payload = text.encode("utf-8")
    version = _smallest_version(len(payload))
    codewords = _final_codewords(payload, version)
    return _render(codewords, version)


def version_bits(version: int) -> int:
    """18-bit version information (ISO/IEC 18004 Annex D)."""
    rem = version << 12
    for i in range(17, 11, -1):
        if rem & (1 << i):
            rem ^= 0x1F25 << (i - 12)
    return (version << 12) | (rem & 0xFFF)


def _format_bits(mask: int) -> int:
    """15-bit format information for error level M and ``mask``."""
    data = mask & 7
    rem = data << 10
    for i in range(14, 9, -1):
        if rem & (1 << i):
            rem ^= 0x537 << (i - 10)
    return ((data << 10) | (rem & 0x3FF)) ^ 0x5412


def _smallest_version(nbytes: int) -> int:
    for version in range(1, 41):
        count_bits = 8 if version <= 9 else 16
        needed = 4 + count_bits + 8 * nbytes
        if needed <= _data_codeword_count(version) * 8:
            return version
    raise ValueError("QR text is too long to encode.")


def _data_codeword_count(version: int) -> int:
    return sum(count * data for count, data, _ec in _ECC_M[version])


def _final_codewords(payload: bytes, version: int) -> list[int]:
    capacity = _data_codeword_count(version)
    count_bits = 8 if version <= 9 else 16
    bits: list[int] = []

    def put(value: int, length: int) -> None:
        for shift in range(length - 1, -1, -1):
            bits.append((value >> shift) & 1)

    put(0b0100, 4)
    put(len(payload), count_bits)
    for byte in payload:
        put(byte, 8)
    capacity_bits = capacity * 8
    terminator = min(4, capacity_bits - len(bits))
    bits.extend([0] * terminator)
    while len(bits) % 8 != 0:
        bits.append(0)
    pads = (0xEC, 0x11)
    pad_index = 0
    while len(bits) + 8 <= capacity_bits:
        put(pads[pad_index], 8)
        pad_index ^= 1
    if len(bits) != capacity_bits:
        raise RuntimeError("QR data padding did not fill the codeword capacity")
    data: list[int] = []
    for index in range(0, len(bits), 8):
        value = 0
        for bit in bits[index : index + 8]:
            value = (value << 1) | bit
        data.append(value)
    return _interleave(data, version)


def _interleave(data: list[int], version: int) -> list[int]:
    groups = _ECC_M[version]
    ec_len = groups[0][2]
    blocks: list[list[int]] = []
    ecc: list[list[int]] = []
    offset = 0
    for count, data_len, this_ec in groups:
        if this_ec != ec_len:
            raise RuntimeError("QR block groups disagree on the EC length")
        for _ in range(count):
            block = data[offset : offset + data_len]
            offset += data_len
            blocks.append(block)
            ecc.append(_reed_solomon(block, ec_len))
    if offset != len(data):
        raise RuntimeError("QR data was not split across every block")
    out: list[int] = []
    longest = max(len(block) for block in blocks)
    for index in range(longest):
        for block in blocks:
            if index < len(block):
                out.append(block[index])
    for index in range(ec_len):
        for block in ecc:
            out.append(block[index])
    return out


def _reed_solomon(data: list[int], nsym: int) -> list[int]:
    generator = _generator(nsym)
    msg = list(data) + [0] * nsym
    for index in range(len(data)):
        coef = msg[index]
        if coef == 0:
            continue
        for gen_index, gen_coef in enumerate(generator):
            msg[index + gen_index] ^= _mul(gen_coef, coef)
    return msg[-nsym:]


def _generator(nsym: int) -> list[int]:
    cached = _GEN_CACHE.get(nsym)
    if cached is not None:
        return cached
    poly = [1]
    for i in range(nsym):
        poly = _poly_mul(poly, [1, _EXP[i]])
    _GEN_CACHE[nsym] = poly
    return poly


def _poly_mul(left: list[int], right: list[int]) -> list[int]:
    out = [0] * (len(left) + len(right) - 1)
    for i, a in enumerate(left):
        if a == 0:
            continue
        for j, b in enumerate(right):
            if b:
                out[i + j] ^= _mul(a, b)
    return out


def _mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _render(codewords: list[int], version: int) -> list[list[bool]]:
    size = 17 + 4 * version
    modules = [[False] * size for _ in range(size)]
    function = [[False] * size for _ in range(size)]
    _reserve_format(modules, function, size)
    if version >= 7:
        _reserve_version(modules, function, size)
    _draw_finders(modules, function, size)
    _draw_timing(modules, function, size)
    _draw_alignment(modules, function, version)
    _mark(modules, function, 4 * version + 9, 8, True)

    bits = _codeword_bits(codewords)
    free = sum(1 for row in function for cell in row if not cell)
    remainder = free - len(bits)
    if not 0 <= remainder <= 7:
        raise RuntimeError("QR function patterns do not leave room for the codewords")
    _place_bits(modules, function, bits + [0] * remainder)

    best_mask = 0
    best_score = None
    best: list[list[bool]] | None = None
    for mask in range(8):
        candidate = _apply_mask(modules, function, mask)
        score = _penalty(candidate)
        if best_score is None or score < best_score:
            best_score = score
            best_mask = mask
            best = candidate
    if best is None:
        raise RuntimeError("QR mask selection failed")
    _draw_format(best, best_mask)
    _draw_version(best, version)
    return best


def _codeword_bits(codewords: list[int]) -> list[int]:
    bits: list[int] = []
    for word in codewords:
        for shift in range(7, -1, -1):
            bits.append((word >> shift) & 1)
    return bits


def _mark(
    modules: list[list[bool]],
    function: list[list[bool]],
    row: int,
    col: int,
    dark: bool,
) -> None:
    modules[row][col] = dark
    function[row][col] = True


def _reserve_format(
    modules: list[list[bool]], function: list[list[bool]], size: int
) -> None:
    for i in range(9):
        _mark(modules, function, i, 8, False)
        _mark(modules, function, 8, i, False)
    for i in range(8):
        _mark(modules, function, size - 1 - i, 8, False)
        _mark(modules, function, 8, size - 1 - i, False)


def _reserve_version(
    modules: list[list[bool]], function: list[list[bool]], size: int
) -> None:
    for i in range(6):
        for offset in range(3):
            _mark(modules, function, i, size - 11 + offset, False)
            _mark(modules, function, size - 11 + offset, i, False)


def _draw_finders(
    modules: list[list[bool]], function: list[list[bool]], size: int
) -> None:
    _finder(modules, function, 0, 0)
    _finder(modules, function, 0, size - 7)
    _finder(modules, function, size - 7, 0)


def _finder(
    modules: list[list[bool]],
    function: list[list[bool]],
    top: int,
    left: int,
) -> None:
    for dr in range(7):
        for dc in range(7):
            border = dr in (0, 6) or dc in (0, 6)
            core = 2 <= dr <= 4 and 2 <= dc <= 4
            _mark(modules, function, top + dr, left + dc, border or core)
    if top == 0 and left == 0:
        for i in range(8):
            _mark(modules, function, 7, i, False)
            _mark(modules, function, i, 7, False)
        return
    if top == 0:
        for i in range(8):
            _mark(modules, function, 7, left - 1 + i, False)
            _mark(modules, function, i, left - 1, False)
        return
    for i in range(8):
        _mark(modules, function, top - 1, i, False)
        _mark(modules, function, top - 1 + i, 7, False)


def _draw_timing(
    modules: list[list[bool]], function: list[list[bool]], size: int
) -> None:
    dark = True
    for i in range(8, size - 8):
        _mark(modules, function, 6, i, dark)
        _mark(modules, function, i, 6, dark)
        dark = not dark


def _draw_alignment(
    modules: list[list[bool]], function: list[list[bool]], version: int
) -> None:
    positions = _ALIGN[version - 1]
    if not positions:
        return
    low, high = positions[0], positions[-1]
    skip = {(low, low), (low, high), (high, low)}
    for row_c in positions:
        for col_c in positions:
            if (row_c, col_c) in skip:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    border = abs(dr) == 2 or abs(dc) == 2
                    center = dr == 0 and dc == 0
                    _mark(modules, function, row_c + dr, col_c + dc, border or center)


def _place_bits(
    modules: list[list[bool]], function: list[list[bool]], bits: list[int]
) -> None:
    size = len(modules)
    index = 0
    for right in range(size - 1, 0, -2):
        if right <= 6:
            right -= 1
        for vertical in range(size):
            for shift in (0, 1):
                col = right - shift
                upward = ((right & 2) == 0) ^ (col < 6)
                row = (size - 1 - vertical) if upward else vertical
                if function[row][col]:
                    continue
                modules[row][col] = bool(bits[index])
                index += 1
    if index != len(bits):
        raise RuntimeError("QR bit placement did not cover the data region")


def _apply_mask(
    modules: list[list[bool]], function: list[list[bool]], mask: int
) -> list[list[bool]]:
    size = len(modules)
    out = [row[:] for row in modules]
    for row in range(size):
        for col in range(size):
            if function[row][col]:
                continue
            if _mask_on(mask, row, col):
                out[row][col] = not out[row][col]
    return out


def _mask_on(mask: int, row: int, col: int) -> bool:
    if mask == 0:
        return (row + col) % 2 == 0
    if mask == 1:
        return row % 2 == 0
    if mask == 2:
        return col % 3 == 0
    if mask == 3:
        return (row + col) % 3 == 0
    if mask == 4:
        return (row // 2 + col // 3) % 2 == 0
    if mask == 5:
        return (row * col) % 2 + (row * col) % 3 == 0
    if mask == 6:
        return ((row * col) % 2 + (row * col) % 3) % 2 == 0
    return ((row + col) % 2 + (row * col) % 3) % 2 == 0


def _penalty(modules: list[list[bool]]) -> int:
    size = len(modules)
    score = 0
    for row in modules:
        score += _run_penalty(row)
    for col in range(size):
        score += _run_penalty([modules[row][col] for row in range(size)])
    for row in range(size - 1):
        for col in range(size - 1):
            value = modules[row][col]
            if (
                value == modules[row][col + 1]
                and value == modules[row + 1][col]
                and value == modules[row + 1][col + 1]
            ):
                score += 3
    pattern = [True, False, True, True, True, False, True]
    for row in modules:
        score += _finder_penalty(row, pattern)
    for col in range(size):
        score += _finder_penalty([modules[row][col] for row in range(size)], pattern)
    dark = sum(sum(1 for cell in row if cell) for row in modules)
    percent = (dark * 100) / (size * size)
    score += 10 * int(abs(percent - 50) // 5)
    return score


def _run_penalty(line: list[bool]) -> int:
    score = 0
    run = 1
    for index in range(1, len(line)):
        if line[index] == line[index - 1]:
            run += 1
            continue
        if run >= 5:
            score += 3 + (run - 5)
        run = 1
    if run >= 5:
        score += 3 + (run - 5)
    return score


def _finder_penalty(line: list[bool], pattern: list[bool]) -> int:
    score = 0
    window = len(pattern)
    last = len(line) - window
    index = 0
    while index <= last:
        if line[index : index + window] != pattern:
            index += 1
            continue
        before = line[max(0, index - 4) : index]
        after = line[index + window : index + window + 4]
        if (len(before) == 4 and not any(before)) or (
            len(after) == 4 and not any(after)
        ):
            score += 40
        index += 4
    return score


def _draw_format(modules: list[list[bool]], mask: int) -> None:
    bits = _format_bits(mask)
    size = len(modules)
    v_offset = 0
    h_offset = 0
    for i in range(8):
        low = bool((bits >> i) & 1)
        high = bool((bits >> (14 - i)) & 1)
        if i == 6:
            v_offset = 1
            h_offset = 1
        modules[i + v_offset][8] = low
        modules[8][i + h_offset] = high
        modules[8][size - 1 - i] = low
        modules[size - 1 - i][8] = high
    modules[size - 8][8] = True


def _draw_version(modules: list[list[bool]], version: int) -> None:
    if version < 7:
        return
    info = version_bits(version)
    size = len(modules)
    for i in range(6):
        bit0 = bool((info >> (i * 3)) & 1)
        bit1 = bool((info >> (i * 3 + 1)) & 1)
        bit2 = bool((info >> (i * 3 + 2)) & 1)
        modules[size - 11][i] = bit0
        modules[size - 10][i] = bit1
        modules[size - 9][i] = bit2
        modules[i][size - 11] = bit0
        modules[i][size - 10] = bit1
        modules[i][size - 9] = bit2
