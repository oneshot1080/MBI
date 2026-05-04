import pytest
import asyncio
from core.base_processor import BaseProcessor

class MockProcessor(BaseProcessor):
    async def run(self, text):
        return {"relevant": True}

@pytest.mark.asyncio
async def test_prepare_text_simplified():
    processor = MockProcessor("test")
    
    text = "Check this out! https://example.com/malware #security #threat\nKey points: some bad stuff\nAffected: everyone"
    message_data = {"text": text}
    
    orig, trans = await processor._prepare_text(message_data)
    
    # 1. First URL should be extracted
    assert message_data["source_url"] == "https://example.com/malware"
    
    # 2. Hashtags should be removed
    assert "#security" not in trans
    assert "#threat" not in trans
    
    # 3. URL should NOT be removed (as per Task 3 details "DO NOT strip URLs")
    # Wait, the prompt says: "Remove fragile regex and hardcoded URLs... strip ONLY hashtags and extra whitespace."
    # And "DO NOT strip URLs or specific sections like 'Key points'."
    assert "https://example.com/malware" in trans
    
    # 4. "Key points" section should NOT be removed
    assert "Key points:" in trans
    assert "some bad stuff" in trans
    
    # 5. Extra whitespace should be cleaned
    # (Checking if it's still readable and doesn't have double spaces if we had them)
    text_with_spaces = "Word1  Word2 #hash"
    _, trans_spaces = await processor._prepare_text({"text": text_with_spaces})
    assert trans_spaces == "Word1 Word2"

@pytest.mark.asyncio
async def test_should_skip_by_content_always_false():
    processor = MockProcessor("test")
    # Should now return False even for previously skipped links
    recap_link = "https://www.hendryadrian.com/cybersecurity-news-daily-recap-something"
    assert processor._should_skip_by_content(recap_link) is False
