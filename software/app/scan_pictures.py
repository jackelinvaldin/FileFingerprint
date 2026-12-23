"""Exact, bounded-memory queries for the existing 64-bit image pHash values."""

PAIR_LIMIT = 2000


def _edges(groups, distance):
    """Yield every qualifying pair of distinct representatives exactly once."""
    if distance == 0:
        by_value = {}
        for i, (value, _, _) in enumerate(groups):
            indices = by_value.setdefault(value, [])
            for j in indices:
                yield j, i, 0
            indices.append(i)
        return

    # Keep small galleries cheap on startup. The scalar path also accepts
    # legacy fingerprints wider than 64 bits without truncation.
    if len(groups) < 256 or any(v.bit_length() > 64 for v, _, _ in groups):
        for i, (value, _, _) in enumerate(groups):
            for j in range(i):
                delta = (groups[j][0] ^ value).bit_count()
                if delta <= distance:
                    yield j, i, delta
        return

    # NumPy is already required by ImageHash. Work one row at a time using
    # 17 bytes/representative (two uint64 arrays and one uint8 array). No
    # NxN matrix, approximate index, lower resolution or threshold change.
    import numpy as np
    values = np.fromiter((v for v, _, _ in groups), dtype=np.uint64, count=len(groups))
    xor = np.empty_like(values)
    counts = np.empty(len(groups), dtype=np.uint8)
    for i in range(1, len(groups)):
        np.bitwise_xor(values[:i], values[i], out=xor[:i])
        np.bitwise_count(xor[:i], out=counts[:i])
        if counts[:i].min() <= distance:
            for j in np.flatnonzero(counts[:i] <= distance):
                yield int(j), i, int(counts[j])


def picture_pairs(rows, distance):
    """Consume (id, exact group, pHash) rows. Expand verified copies on demand."""
    groups = []
    copies = {}
    count = 0
    for fid, gid, phash in rows:
        count += 1
        value = int(phash, 16)
        if gid:
            # Collapse only byte-verified members with a matching pHash.
            key = gid, value
            if key not in copies:
                copies[key] = []
                groups.append((value, gid, copies[key]))
            copies[key].append(fid)
        else:
            groups.append((value, None, (fid,)))
    del copies

    pairs = []
    for a, b, delta in _edges(groups, distance):
        if groups[a][1] and groups[a][1] == groups[b][1]:
            continue
        for right in groups[b][2]:
            for left in groups[a][2]:
                if len(pairs) == PAIR_LIMIT:
                    return count, pairs, True
                pairs.append((left, right, delta))
    return count, pairs, False

