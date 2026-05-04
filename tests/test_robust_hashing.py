import pytest
from utils.helpers import generate_robust_case_id, normalize_string

def test_normalize_string():
    assert normalize_string("MB Bank") == "mb bank"
    assert normalize_string("  MB   Bank  ") == "mb bank"
    assert normalize_string("MB-Bank!@#") == "mbbank"
    assert normalize_string(None) == "unknown"

def test_hashing_stability_vulnerability():
    analysis1 = {
        "main_topic": "Lỗ hổng bảo mật",
        "cve_id": "CVE-2026-1234",
        "severity_reason": "Lý do 1"
    }
    analysis2 = {
        "main_topic": "Lỗ hổng bảo mật",
        "cve_id": "CVE-2026-1234",
        "severity_reason": "Lý do 2 khác biệt hoàn toàn"
    }
    
    hash1 = generate_robust_case_id(analysis1, 'vulnerability')
    hash2 = generate_robust_case_id(analysis2, 'vulnerability')
    
    # Hash must be identical despite reason change
    assert hash1 == hash2

def test_hashing_differentiation_malware():
    analysis_lumma = {
        "main_topic": "Mã độc",
        "malware_names": ["Lumma Stealer"],
        "threat_actors": []
    }
    analysis_redline = {
        "main_topic": "Mã độc",
        "malware_names": ["RedLine Stealer"],
        "threat_actors": []
    }
    
    hash1 = generate_robust_case_id(analysis_lumma, 'malware')
    hash2 = generate_robust_case_id(analysis_redline, 'malware')
    
    # Different malware names must produce different hashes
    assert hash1 != hash2

def test_hashing_stability_case_insensitive():
    analysis1 = {
        "main_topic": "Mã độc",
        "malware_names": ["Lumma Stealer"],
        "threat_actors": ["APT28"]
    }
    analysis2 = {
        "main_topic": "MÃ ĐỘC",
        "malware_names": ["lumma stealer"],
        "threat_actors": ["apt28"]
    }
    
    hash1 = generate_robust_case_id(analysis1, 'malware')
    hash2 = generate_robust_case_id(analysis2, 'malware')
    
    assert hash1 == hash2

def test_hashing_stability_sorted_lists():
    analysis1 = {
        "main_topic": "Mã độc",
        "malware_names": ["A", "B"],
        "threat_actors": ["X", "Y"]
    }
    analysis2 = {
        "main_topic": "Mã độc",
        "malware_names": ["B", "A"],
        "threat_actors": ["Y", "X"]
    }
    
    hash1 = generate_robust_case_id(analysis1, 'malware')
    hash2 = generate_robust_case_id(analysis2, 'malware')
    
    assert hash1 == hash2
