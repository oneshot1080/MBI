import pytest
from modules.sni.processor import SNIProcessor
from modules.mti.processor import MTIProcessor

def test_processors_instantiation():
    sni = SNIProcessor()
    mti = MTIProcessor()
    assert sni.module_name == "sni"
    assert mti.module_name == "mti"

@pytest.mark.asyncio
async def test_base_processor_duplicate_logic():
    # Kiểm tra logic duplicate mà không cần LLM
    sni = SNIProcessor()
    case_id = "test_case_123"
    
    # Đảm bảo cache sạch cho case_id này (giả lập bằng cách gọi is_duplicate)
    # is_duplicate đọc từ file processed_cases.json
    
    # Cập nhật cache
    sni.update_cache(case_id, "Test text")
    
    # Bây giờ phải là duplicate
    assert sni.is_duplicate(case_id) is True
