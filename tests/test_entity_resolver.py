import pytest
import time
from utils.resolver import levenshtein_similarity, get_temporal_window, normalize_entities

def test_levenshtein_similarity():
    # Exact match
    assert levenshtein_similarity("PlugX", "PlugX") == 1.0
    # Case insensitive
    assert levenshtein_similarity("plugx", "PLUGX") == 1.0
    # Small variation
    assert levenshtein_similarity("PlugX v2", "PlugX") >= 0.6
    # Completely different
    assert levenshtein_similarity("PlugX", "Lumma") < 0.3

def test_clean_name():
    from utils.resolver import clean_name
    assert clean_name("PlugX RAT") == "plugx"
    assert clean_name("Lumma Stealer malware") == "lumma"
    assert clean_name("LockBit ransomware") == "lockbit"
    # Word boundary check
    assert clean_name("Brata") == "brata" # Should NOT be 'ba'
    # Hyphenated words are NOT treated as having boundaries, so they are preserved
    assert clean_name("RAT-Man") == "rat-man" # 'rat' is NOT removed because it's followed by a hyphen

def test_get_temporal_window():
    # April 23, 2026 is Thursday, Week 17 of 2026
    ts = 1776908870 # A timestamp around that time
    assert get_temporal_window(ts, 'week') == "2026_W17"
    assert get_temporal_window(ts, 'month') == "2026_M04"

def test_normalize_entities_new_and_repeat(tmp_path, monkeypatch):
    # Mock MASTER_LIST_PATH to use a temporary directory
    import os
    import utils.resolver
    test_file = os.path.join(tmp_path, "test_master_list.json")
    monkeypatch.setattr(utils.resolver, "MASTER_LIST_PATH", str(test_file))

    # 1. First time seeing PlugX
    res1 = normalize_entities(["PlugX RAT"], "malware")
    assert "PlugX RAT" in res1

    # 2. Second time seeing a variant
    res2 = normalize_entities(["plugx"], "malware")
    # Should resolve to the canonical "PlugX RAT"
    assert res2 == ["PlugX RAT"]

    # 3. Third time seeing something completely different
    res3 = normalize_entities(["Lumma Stealer"], "malware")
    assert "Lumma Stealer" in res3
    assert "PlugX RAT" not in res3
