import hashlib


def fingerprint(model_name, texts):
    """Short code identifying exactly which texts were embedded, in which order, by which model.

    Changing one character in one chunk, reordering, adding or removing a chunk, or switching
    model all give a different fingerprint. Stored next to the vector cache so a cache built
    from different chunks is detected, not silently reused.
    """
    h = hashlib.sha256(model_name.encode("utf-8"))
    for t in texts:
        h.update(b"\x00")               # separator: ["ab", "c"] and ["a", "bc"] must differ
        h.update(t.encode("utf-8"))
    return h.hexdigest()[:16]
