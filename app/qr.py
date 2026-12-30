"""Generador de códigos QR (texto corto, corrección de errores nivel M).

Alcanza para la dirección del control remoto (hasta 106 letras) sin instalar nada.
"""

# versión: (bytes de corrección por bloque, tamaños de los bloques de datos)
_BLOCKS = {
    1: (10, [16]),
    2: (16, [28]),
    3: (26, [44]),
    4: (18, [32, 32]),
    5: (24, [43, 43]),
    6: (16, [27, 27, 27, 27]),
}
_MASKS = [
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: r * c % 2 + r * c % 3 == 0,
    lambda r, c: (r * c % 2 + r * c % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + r * c % 3) % 2 == 0,
]


def _gf_mul(a, b):
    result = 0
    while b:
        if b & 1:
            result ^= a
        a = (a << 1) ^ (0x11D if a & 0x80 else 0)
        b >>= 1
    return result


def _ec_bytes(data, count):
    """Bytes de corrección Reed-Solomon."""
    gen, root = [1], 1
    for _ in range(count):
        gen = [a ^ _gf_mul(b, root) for a, b in zip(gen + [0], [0] + gen)]
        root = _gf_mul(root, 2)
    rest = list(data) + [0] * count
    for i in range(len(data)):
        lead = rest[i]
        for j, g in enumerate(gen):
            rest[i + j] ^= _gf_mul(g, lead)
    return rest[len(data):]


def _codewords(text):
    raw = text.encode("utf-8")
    for version, (ec, blocks) in _BLOCKS.items():
        capacity = sum(blocks)
        if len(raw) + 2 <= capacity:
            break
    else:
        raise ValueError("texto demasiado largo para el código QR")
    bits = "0100" + f"{len(raw):08b}" + "".join(f"{b:08b}" for b in raw) + "0000"
    data = [int(bits[i:i + 8], 2) for i in range(0, len(bits) - len(bits) % 8, 8)]
    data += [(0xEC, 0x11)[i % 2] for i in range(capacity - len(data))]
    parts, pos = [], 0
    for size in blocks:
        parts.append(data[pos:pos + size])
        pos += size
    extra = [_ec_bytes(part, ec) for part in parts]
    # Los bloques van intercalados: un byte de cada uno
    return version, [b for col in zip(*parts) for b in col] + [b for col in zip(*extra) for b in col]


def _penalty(grid):
    size, score = len(grid), 0
    lines = ["".join("1" if v else "0" for v in row) for row in grid]
    for line in lines + ["".join(col) for col in zip(*lines)]:
        run = 1
        for a, b in zip(line, line[1:] + " "):
            if a == b:
                run += 1
            else:
                score += run - 2 if run >= 5 else 0
                run = 1
        for pattern in ("10111010000", "00001011101"):
            score += 40 * sum(line.startswith(pattern, i) for i in range(size - 10))
    for r in range(size - 1):
        for c in range(size - 1):
            if grid[r][c] == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3
    dark = sum(map(sum, grid)) * 100 // (size * size)
    return score + 10 * (abs(dark - 50) // 5)


def matrix(text):
    """Cuadrícula de True/False (True = negro) del código QR."""
    version, words = _codewords(text)
    size = 17 + 4 * version
    grid = [[None] * size for _ in range(size)]

    def finder(row, col):
        for r in range(row - 1, row + 8):
            for c in range(col - 1, col + 8):
                if 0 <= r < size and 0 <= c < size:
                    ring = max(abs(r - row - 3), abs(c - col - 3))
                    grid[r][c] = ring in (0, 1, 3)

    finder(0, 0)
    finder(0, size - 7)
    finder(size - 7, 0)
    for i in range(8, size - 8):
        grid[6][i] = grid[i][6] = i % 2 == 0
    if version > 1:
        mid = size - 7
        for r in range(mid - 2, mid + 3):
            for c in range(mid - 2, mid + 3):
                grid[r][c] = max(abs(r - mid), abs(c - mid)) != 1

    # Dónde va la información de formato (dos copias)
    copy1 = [(8, i) for i in (0, 1, 2, 3, 4, 5, 7, 8)] + [(i, 8) for i in (7, 5, 4, 3, 2, 1, 0)]
    copy2 = [(size - 1 - i, 8) for i in range(7)] + [(8, size - 8 + i) for i in range(8)]
    for r, c in copy1 + copy2:
        grid[r][c] = False
    grid[size - 8][8] = True

    free = []
    col, up = size - 1, True
    while col > 0:
        if col == 6:
            col -= 1
        for step in range(size):
            row = size - 1 - step if up else step
            free += [(row, c) for c in (col, col - 1) if grid[row][c] is None]
        col, up = col - 2, not up
    bits = "".join(f"{w:08b}" for w in words).ljust(len(free), "0")

    best = None
    for number, mask in enumerate(_MASKS):
        trial = [row[:] for row in grid]
        for (r, c), bit in zip(free, bits):
            trial[r][c] = (bit == "1") != mask(r, c)
        value = rest = number  # el nivel M se codifica como 00
        for _ in range(10):
            rest = (rest << 1) ^ (0x537 if rest & 0x200 else 0)
        code = f"{(value << 10 | rest) ^ 0x5412:015b}"
        for cells in (copy1, copy2):
            for (r, c), bit in zip(cells, code):
                trial[r][c] = bit == "1"
        score = _penalty(trial)
        if best is None or score < best[0]:
            best = score, trial
    return best[1]


def svg(text):
    """El código QR como imagen SVG, con su margen blanco."""
    grid = matrix(text)
    size = len(grid) + 8
    path = "".join(f"M{c + 4} {r + 4}h1v1h-1z" for r, row in enumerate(grid) for c, on in enumerate(row) if on)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" shape-rendering="crispEdges">'
            f'<rect width="{size}" height="{size}" fill="#fff"/><path d="{path}"/></svg>')
