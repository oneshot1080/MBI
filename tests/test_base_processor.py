import pytest
import collections
import os
import json
from core.base_processor import BaseProcessor

class MockProcessor(BaseProcessor):
    async def process(self, data):
        return data

@pytest.fixture
def processor():
    return MockProcessor("test_module")

def test_lru_cache_initialization(processor):
    """Test that LRU cache is initialized correctly."""
    assert isinstance(processor.processed_uids, collections.OrderedDict)
    assert processor.max_cache_size == 10000

def test_lru_cache_limit(processor):
    """Test that LRU cache respects the maximum size."""
    processor.max_cache_size = 5
    
    for i in range(10):
        processor.update_cache(f"id_{i}", f"text_{i}")
        
    assert len(processor.processed_uids) == 5
    # The first 5 should be gone
    for i in range(5):
        assert not processor.is_duplicate(f"id_{i}")
    # The last 5 should be present
    for i in range(5, 10):
        assert processor.is_duplicate(f"id_{i}")

def test_lru_cache_order_update(processor):
    """Test that accessing a duplicate moves it to the end (most recent)."""
    processor.max_cache_size = 3
    
    processor.update_cache("id_1", "text_1")
    processor.update_cache("id_2", "text_2")
    processor.update_cache("id_3", "text_3")
    
    # Cache: [id_1, id_2, id_3]
    
    # Access id_1, it should become most recent
    assert processor.is_duplicate("id_1") is True
    
    # Cache should now be [id_2, id_3, id_1] internally (id_1 at the end)
    
    processor.update_cache("id_4", "text_4")
    
    # id_2 should be evicted as it was the oldest
    assert processor.is_duplicate("id_2") is False
    assert processor.is_duplicate("id_3") is True
    assert processor.is_duplicate("id_1") is True
    assert processor.is_duplicate("id_4") is True

def test_load_processed_uids(tmp_path):
    """Test that UIDs are correctly loaded from file and respect cache size."""
    # Setup log file
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    log_file = log_dir / "test_module_notified_log.jsonl"
    
    uids = [f"id_{i}" for i in range(20)]
    with open(log_file, "w", encoding='utf-8') as f:
        for uid in uids:
            f.write(json.dumps({"case_id": uid}) + "\n")
            
    # Create processor in the tmp_path context
    import os
    original_cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        class LocalMockProcessor(MockProcessor):
            def __init__(self, name):
                # Avoid calling base __init__ to avoid config loading errors if any, 
                # but we need it for _load_processed_uids
                self.module_name = name.lower()
                self.logger = collections.namedtuple('Logger', ['info', 'error', 'debug'])(
                    info=lambda x: None, error=lambda x: None, debug=lambda x: None
                )
                self.max_cache_size = 10
                self.processed_uids = collections.OrderedDict()
                self._load_processed_uids()
                
        proc = LocalMockProcessor("test_module")
        
        assert len(proc.processed_uids) == 10
        # Should contain the last 10
        for i in range(10, 20):
            assert f"id_{i}" in proc.processed_uids
        # Should NOT contain the first 10
        for i in range(0, 10):
            assert f"id_{i}" not in proc.processed_uids
            
        # Verify LRU order (id_10 is oldest)
        first_key = next(iter(proc.processed_uids))
        assert first_key == "id_10"
        
    finally:
        os.chdir(original_cwd)
