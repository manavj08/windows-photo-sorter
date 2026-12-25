"""Exact-copy finder for the file organizer. Reads files, never changes them.

Steps (each one only looks at files the step before could not rule out):
  1. same size  ->  2. same first/last 64 KB  ->  3. same full SHA-256.
"""
import hashlib
import os
import re

CHUNK = 1 << 20
EDGE = 1 << 16
JUNK_FOLDERS = {"downloads", "temp", "tmp", "cache", "desktop", "recycle", "backup", "old"}
COPY_NAME = re.compile(r"(\(\d+\)|[\s_-]copy( \d+)?|\bcopy of\b|[\s_-]\d{1,2}$)", re.I)


def edge_hash(path, size):
    h = hashlib.sha1(str(size).encode())
    with open(path, "rb") as f:
        h.update(f.read(EDGE))
        if size > 2 * EDGE:
            f.seek(size - EDGE)
            h.update(f.read(EDGE))
    return h.hexdigest()


def full_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def find_exact(files, progress=None, check=None):
    """files: [(id, path, bytes)]. Returns [[id, id, ...], ...], one list per set of identical files (2 or more)."""
    progress = progress or (lambda *a: None)
    check = check or (lambda: None)
    by_size = {}
    for fid, path, size in files:
        if size > 0:
            by_size.setdefault(size, []).append((fid, path))
    work = [(size, g) for size, g in by_size.items() if len(g) > 1]
    todo = sum(len(g) for _, g in work)
    done, groups = 0, []
    for size, g in work:
        buckets = {}
        for fid, path in g:
            check()
            progress("hashing", done, todo, os.path.basename(path))
            done += 1
            try:
                buckets.setdefault(edge_hash(path, size), []).append((fid, path))
            except OSError:
                continue
        for same_edges in buckets.values():
            if len(same_edges) < 2:
                continue
            full = {}
            for fid, path in same_edges:
                check()
                try:
                    full.setdefault(full_hash(path), []).append(fid)
                except OSError:
                    continue
            groups += [ids for ids in full.values() if len(ids) > 1]
    progress("hashing", todo, todo, "")
    return groups


def keeper_rank(path, mtime):
    """Lower is better: a tidy name, a real folder (not Downloads/Temp), a short path, the oldest file."""
    p = os.path.normpath(path)
    stem = os.path.splitext(os.path.basename(p))[0]
    parts = [x.lower() for x in p.split(os.sep)[:-1]]
    return (bool(COPY_NAME.search(stem)), any(x in JUNK_FOLDERS for x in parts), len(parts), mtime or 0, len(p))


# ---------- near copies (documents): compare the text ----------
MIN_TEXT = 200
PERM = 64
BANDS = 16
_P = (1 << 61) - 1


def _shingles(text, k=5):
    words = re.findall(r"\w+", text.lower())
    if len(words) < k:
        return set()
    return {int.from_bytes(hashlib.blake2b(" ".join(words[i:i + k]).encode(), digest_size=8).digest(), "big") for i in range(len(words) - k + 1)}


def _params():
    import random
    r = random.Random(7)
    return [(r.randrange(1, _P), r.randrange(0, _P)) for _ in range(PERM)]


def find_near(docs, threshold=0.85, progress=None, check=None):
    """docs: [(id, text)]. Returns [(ids, lowest_similarity)] for sets of documents whose text is mostly the same.
    MinHash buckets pick candidate pairs; each pair is then verified on the real word-shingle overlap."""
    progress = progress or (lambda *a: None)
    check = check or (lambda: None)
    params, sets, buckets = _params(), {}, {}
    for n, (fid, text) in enumerate(docs):
        check()
        progress("comparing text", n, len(docs), "")
        sh = _shingles(text)
        if len(sh) < MIN_TEXT // 8:
            continue
        sets[fid] = sh
        sig = [min((a * x + b) % _P for x in sh) for a, b in params]
        rows = PERM // BANDS
        for band in range(BANDS):
            buckets.setdefault((band, tuple(sig[band * rows:(band + 1) * rows])), []).append(fid)
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    low, seen = {}, set()
    for ids in buckets.values():
        if len(ids) < 2 or len(ids) > 200:
            continue
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                a, b = ids[i], ids[j]
                if (a, b) in seen:
                    continue
                seen.add((a, b))
                sim = len(sets[a] & sets[b]) / len(sets[a] | sets[b])
                if sim >= threshold:
                    parent[find(a)] = find(b)
                    for x in (a, b):
                        low[x] = min(low.get(x, 1.0), sim)
    out = {}
    for x in low:
        out.setdefault(find(x), []).append(x)
    return [(ids, round(min(low[x] for x in ids), 2)) for ids in out.values() if len(ids) > 1]
