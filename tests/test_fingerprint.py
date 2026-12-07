from src.fingerprint import fingerprint

M = "BAAI/bge-m3"
BASE = ["Aftale om el-installatørydelser", "Kontraktstart 1. december 2026"]


def test_same_input_same_fingerprint():
    assert fingerprint(M, BASE) == fingerprint(M, list(BASE))


def test_one_character_changes_it():
    changed = [BASE[0], BASE[1].replace("2026", "2027")]
    assert fingerprint(M, changed) != fingerprint(M, BASE)


def test_order_matters():
    assert fingerprint(M, BASE[::-1]) != fingerprint(M, BASE)


def test_adding_a_chunk_changes_it():
    assert fingerprint(M, BASE + ["ny chunk"]) != fingerprint(M, BASE)


def test_model_matters():
    assert fingerprint("intfloat/multilingual-e5-small", BASE) != fingerprint(M, BASE)


def test_boundaries_matter():
    assert fingerprint(M, ["ab", "c"]) != fingerprint(M, ["a", "bc"])
