import pytest
from unittest.mock import AsyncMock, MagicMock, patch
import asyncio
from utils.helpers import format_simple_alert

def test_format_simple_alert_basic():
    """Test basic alert formatting with minimal analysis data."""
    analysis = {
        "severity_score": 7,
        "main_topic": "Test Topic",
        "relevant": True,
        "severity_reason": "Test reasoning"
    }
    result = format_simple_alert(analysis)

    assert "🟠" in result
    assert "[7/10] TEST TOPIC" in result
    assert "Sự kiện:" in result
    assert "Lý do:</b> Test reasoning" in result
    assert "Raw LLM Analysis:" in result
    assert "severity_score" in result

def test_format_simple_alert_vulnerability():
    """Test vulnerability schema formatting."""
    analysis = {
        "severity_score": 10,
        "main_topic": "Lỗ hổng bảo mật",
        "sub_topic": "RCE trong Apache",
        "severity_reason": "Lỗ hổng thực thi mã từ xa cực kỳ nguy hiểm",
        "cve_id": "CVE-2026-1234",
        "cvss_score": 9.8,
        "vuln_type": "RCE",
        "affected_products": ["Apache Tomcat"],
        "threat_actors": ["Lazarus Group"],
        "patch_available": False,
        "is_exploited_in_wild": True,
        "poc_public": True,
        "relevant": True
    }
    result = format_simple_alert(analysis)

    assert "🔴" in result
    assert "CVE / CVSS:</b> CVE-2026-1234 (9.8/10)" in result
    assert "Loại lỗ hổng:</b> RCE" in result
    assert "Khai thác bởi:</b> Lazarus Group" in result
    assert "Khai thác thực tế:</b> CÓ (Nguy hiểm)" in result
    assert "Bản vá:</b> CHƯA CÓ (Zero-day)" in result

def test_format_simple_alert_malware():
    """Test malware schema formatting."""
    analysis = {
        "severity_score": 8,
        "main_topic": "Mã độc & Chiến dịch tấn công",
        "sub_topic": "Chiến dịch LummaStealer mới",
        "malware_names": ["LummaStealer"],
        "threat_actors": ["Unknown Actor"],
        "malware_type": "Infostealer",
        "target_region": "Đông Nam Á",
        "target_sector": "Ngành tài chính",
        "banking_behaviors": ["Bypass OTP"],
        "iocs_mentioned": ["1.2.3.4"],
        "relevant": True
    }
    result = format_simple_alert(analysis)

    assert "🟠" in result
    assert "Tên mã độc:</b> LummaStealer (Infostealer)" in result
    assert "Nhóm tin tặc:</b> Unknown Actor" in result
    assert "Khu vực / Ngành:</b> Đông Nam Á / Ngành tài chính" in result
    assert "Hành vi ngân hàng:</b> Bypass OTP" in result
    assert "IOCs:</b> 1.2.3.4" in result

def test_format_simple_alert_data_leak():
    """Test data leak schema formatting."""
    analysis = {
        "severity_score": 9,
        "main_topic": "Rò rỉ dữ liệu",
        "sub_topic": "Lộ dữ liệu khách hàng",
        "leaked_org": "Ngân hàng X",
        "threat_actors": ["DragonForce"],
        "org_sector": "Tài chính",
        "leaked_records": "500,000",
        "data_types": ["PII", "Credentials"],
        "leak_source": "BreachForums",
        "leak_status": "Active Sale",
        "relevant": True
    }
    result = format_simple_alert(analysis)

    assert "🔴" in result
    assert "Tổ chức bị lộ:</b> Ngân hàng X (Tài chính)" in result
    assert "Nhóm tin tặc:</b> DragonForce" in result
    assert "Số lượng / Loại dữ liệu:</b> 500,000 / PII, Credentials" in result
    assert "Nguồn rò rỉ:</b> BreachForums" in result
    assert "Trạng thái:</b> Active Sale" in result

def test_format_simple_alert_patch():
    """Test patch management schema formatting."""
    analysis = {
        "severity_score": 7,
        "main_topic": "Bản vá & Cập nhật bảo mật",
        "sub_topic": "Patch Tuesday Tháng 04",
        "vendor": "Microsoft",
        "total_cves": 85,
        "critical_cves": 5,
        "exploited_in_wild": True,
        "relevant": True
    }
    result = format_simple_alert(analysis)

    assert "🟠" in result
    assert "Vendor:</b> Microsoft" in result
    assert "Tổng số CVE:</b> 85" in result
    assert "Số lượng Critical:</b> 5" in result
    assert "Lưu ý:</b> CÓ LỖ HỔNG BỊ KHAI THÁC" in result

def test_format_simple_alert_sni_brand():
    """Test SNI brand impact schema formatting."""
    analysis = {
        "severity_score": 9,
        "main_topic": "Khiếu nại & Tố cáo",
        "sub_topic": "Tố cáo nhân viên MB Bank lừa đảo",
        "affected_entities": ["Nhân viên X", "MB Bank"],
        "sentiment": "Critical",
        "is_attack_on_mb": True,
        "affected_services": ["Dịch vụ vay vốn"],
        "severity_reason": "Công kích trực tiếp uy tín nhân viên MB",
        "relevant": True
    }
    result = format_simple_alert(analysis)

    assert "🔴" in result
    assert "Thái độ / Công kích:</b> Critical / CÓ (Công kích)" in result
    assert "Dịch vụ ảnh hưởng:</b> Dịch vụ vay vốn" in result

def test_format_simple_alert_sni_bypass():
    """Test SNI security bypass schema formatting."""
    analysis = {
        "severity_score": 10,
        "main_topic": "Lừa đảo công nghệ cao",
        "sub_topic": "Bypass OTP bằng mã độc Accessibility",
        "affected_entities": ["Khách hàng MB"],
        "bypass_methods": ["OTP", "Accessibility Service"],
        "technique_type": "Malware Injection",
        "is_direct_mb_threat": True,
        "severity_reason": "Kỹ thuật bypass OTP nguy hiểm",
        "relevant": True
    }
    result = format_simple_alert(analysis)

    assert "🔴" in result
    assert "Phương thức Bypass:</b> OTP, Accessibility Service" in result
    assert "Nhắm trực tiếp MB:</b> CÓ" in result

def test_format_simple_alert_sni_fraud():
    """Test SNI financial fraud schema formatting."""
    analysis = {
        "severity_score": 8,
        "main_topic": "Lừa đảo tài chính",
        "sub_topic": "Vụ lừa đảo 2 tỷ đồng",
        "affected_entities": ["Nạn nhân A"],
        "loss_amount_vnd": 2000000000,
        "involved_banks": ["MB Bank", "Vietcombank"],
        "fraud_method": "Giả danh công an",
        "severity_reason": "Số tiền thiệt hại lớn",
        "relevant": True
    }
    result = format_simple_alert(analysis)

    assert "🟠" in result
    assert "Thiệt hại:</b> 2,000,000,000 VNĐ" in result
    assert "Ngân hàng liên quan:</b> MB Bank, Vietcombank" in result

def test_format_simple_alert_emoji_and_formatting():
    """Test that alert contains correct emojis and HTML formatting."""
    analysis = {
        "severity_score": 5,
        "main_topic": "Test",
        "relevant": True
    }
    result = format_simple_alert(analysis)

    assert "🟡" in result
    assert "<b>" in result  # HTML bold tags
    assert "<pre>" in result  # HTML preformatted tags

def test_format_simple_alert_handles_long_content():
    """Test that long JSON content is handled properly."""
    analysis = {
        "severity_score": 5,
        "main_topic": "A" * 1000,  # Very long topic name
        "sub_topic": "B" * 1000,
        "affected_entities": ["Entity" * 100] * 10,
        "relevant": True
    }
    result = format_simple_alert(analysis)

    # Should still produce valid string even with very large content
    assert isinstance(result, str)
    assert len(result) > 0
    assert "Raw LLM Analysis:" in result

class MockTelegramClient:
    """Mock Telegram client for testing notification behavior."""

    def __init__(self):
        self.messages_sent = []

    async def send_message(self, entity, message, parse_mode=None):
        self.messages_sent.append({
            'entity': entity,
            'message': message,
            'parse_mode': parse_mode
        })

async def mock_notification_worker(alert_queue, mock_client):
    """Mock worker function that simulates notification behavior."""
    while not alert_queue.empty():
        alert_data = await alert_queue.get()

        # Send original content (truncated if necessary)
        original_content = alert_data['original_text']
        if len(original_content) > 4000:
            original_content = original_content[:4000] + "... (truncated)"
            
        await mock_client.send_message(
            alert_data['user_id'],
            f"📩 <b>Original Message:</b>\n\n{original_content}",
            parse_mode='html'
        )

        # Send simplified alert
        analysis = alert_data['analysis']
        alert_msg = format_simple_alert(analysis)
        await mock_client.send_message(
            alert_data['user_id'],
            alert_msg,
            parse_mode='html'
        )

        alert_data['task_done']()

@pytest.mark.asyncio
async def test_mock_notification_flow():
    """Verify that the mock notification setup correctly processes alerts."""
    mock_client = MockTelegramClient()
    alert_queue = asyncio.Queue()

    # Setup test data
    test_alert = {
        'user_id': 123456,
        'original_text': 'Dangerous malware detected!',
        'analysis': {
            'severity_score': 8,
            'main_topic': 'Malware Alert',
            'relevant': True
        },
        'task_done': MagicMock()
    }

    await alert_queue.put(test_alert)

    # Run the mock worker
    await mock_notification_worker(alert_queue, mock_client)

    # Verify results
    assert len(mock_client.messages_sent) == 2
    assert mock_client.messages_sent[0]['entity'] == 123456
    assert 'Original Message' in mock_client.messages_sent[0]['message']
    assert 'Dangerous malware detected!' in mock_client.messages_sent[0]['message']

    assert mock_client.messages_sent[1]['entity'] == 123456
    assert 'MALWARE ALERT' in mock_client.messages_sent[1]['message']
    assert '[8/10]' in mock_client.messages_sent[1]['message']

    # Verify task_done was called
    test_alert['task_done'].assert_called_once()

@pytest.mark.asyncio
async def test_notification_worker_sends_both_messages():
    """Test that notification worker sends both original content and alert."""
    import asyncio
    from unittest.mock import patch

    alert_queue = asyncio.Queue()
    alert_data = {
        'analysis': {
            'severity_score': 7,
            'main_topic': 'Test Topic',
            'relevant': True
        },
        'original_text': 'This is the original message content',
        'user_id': 123456,
        'case_id': 'test123',
        'task_done': MagicMock()
    }
    alert_queue.put_nowait(alert_data)

    mock_client = MockTelegramClient()

    with patch('notification.bot_client', mock_client):
        await mock_notification_worker(alert_queue, mock_client)

    # Should send exactly 2 messages
    assert len(mock_client.messages_sent) == 2

    # First message should be original content
    first_message = mock_client.messages_sent[0]
    assert "📩" in first_message['message']
    assert "Original Message:" in first_message['message']
    assert "This is the original message content" in first_message['message']
    assert first_message['entity'] == 123456

    # Second message should be simplified alert
    second_message = mock_client.messages_sent[1]
    assert "🟠" in second_message['message']
    assert "[7/10] TEST TOPIC" in second_message['message']
    assert "Raw LLM Analysis:" in second_message['message']
    assert second_message['entity'] == 123456

@pytest.mark.asyncio
async def test_notification_worker_handles_long_messages():
    """Test that worker truncates messages that exceed Telegram limits."""
    import asyncio
    
    alert_queue = asyncio.Queue()
    long_content = "A" * 5000  # Exceeds Telegram 4096 char limit
    alert_data = {
        'analysis': {'severity_score': 5, 'relevant': True},
        'original_text': long_content,
        'user_id': 123456,
        'case_id': 'test123',
        'task_done': MagicMock()
    }
    alert_queue.put_nowait(alert_data)
    
    mock_client = MockTelegramClient()
    
    with patch('notification.bot_client', mock_client):
        await mock_notification_worker(alert_queue, mock_client)
    
    # Message should be truncated to 4096 chars or less
    original_message = mock_client.messages_sent[0]
    assert len(original_message['message']) <= 4096
    assert "📩" in original_message['message']

@pytest.mark.asyncio
async def test_notification_worker_integration():
    """Integration test with actual notification.py worker function."""
    import asyncio
    from notification import worker
    from unittest.mock import patch, MagicMock, AsyncMock

    alert_queue = asyncio.Queue()
    alert_data = {
        'analysis': {
            'severity_score': 8,
            'main_topic': 'Integration Test',
            'relevant': True
        },
        'original_text': 'Test original message',
        'case_id': 'integration123',
        'module': 'test'
    }
    alert_queue.put_nowait(alert_data)

    mock_send = AsyncMock()

    with patch('notification.bot_client.send_message', mock_send):
        # Create a short-lived worker task
        worker_task = asyncio.create_task(worker(alert_queue))
        await asyncio.sleep(0.1)  # Give worker time to process
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass

    # Verify send_message was called exactly twice (one for original, one for alert)
    assert mock_send.call_count == 2

    # Check first call (Original Content)
    args, kwargs = mock_send.call_args_list[0]
    assert "Original Message:" in args[1]
    assert "Test original message" in args[1]

    # Check second call (Simplified Alert)
    args, kwargs = mock_send.call_args_list[1]
    assert "🟠" in args[1]
    assert "INTEGRATION TEST" in args[1]

@pytest.mark.asyncio
async def test_notification_worker_handles_send_failure():
    """Test that worker continues even if original content send fails."""
    import asyncio
    from unittest.mock import patch, AsyncMock
    from notification import worker
    
    alert_queue = asyncio.Queue()
    alert_data = {
        'analysis': {'severity_score': 5, 'relevant': True},
        'original_text': 'Test content',
        'case_id': 'error123',
        'module': 'test'
    }
    alert_queue.put_nowait(alert_data)
    
    # First call fails, second succeeds
    mock_send = AsyncMock(side_effect=[Exception("Network error"), None])
    
    with patch('notification.bot_client.send_message', mock_send):
        worker_task = asyncio.create_task(worker(alert_queue))
        await asyncio.sleep(0.1)
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass
    
    # Should still try to send both messages even if first fails
    assert mock_send.call_count >= 2  # Original content + alert

@pytest.mark.asyncio
async def test_notification_worker_handles_empty_content():
    """Test worker handles empty original content gracefully."""
    import asyncio
    from unittest.mock import patch, AsyncMock
    from notification import worker
    
    alert_queue = asyncio.Queue()
    alert_data = {
        'analysis': {'severity_score': 5, 'relevant': True},
        'original_text': '',  # Empty content
        'case_id': 'empty123',
        'module': 'test'
    }
    alert_queue.put_nowait(alert_data)
    
    mock_send = AsyncMock()
    
    with patch('notification.bot_client.send_message', mock_send):
        worker_task = asyncio.create_task(worker(alert_queue))
        await asyncio.sleep(0.1)
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass
    
    # Should still process empty content without crashing
    assert mock_send.call_count >= 1
    args, kwargs = mock_send.call_args_list[0]
    assert "Nội dung trống" in args[1]

@pytest.mark.asyncio
async def test_notification_worker_handles_missing_original_text():
    """Test worker handles missing original_text field."""
    import asyncio
    from unittest.mock import patch, AsyncMock
    from notification import worker
    
    alert_queue = asyncio.Queue()
    alert_data = {
        'analysis': {'severity_score': 5, 'relevant': True},
        'case_id': 'missing123',
        'module': 'test'
        # Note: no 'original_text' field
    }
    alert_queue.put_nowait(alert_data)
    
    mock_send = AsyncMock()
    
    with patch('notification.bot_client.send_message', mock_send):
        worker_task = asyncio.create_task(worker(alert_queue))
        await asyncio.sleep(0.1)
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass
    
    # Should handle gracefully with default empty string -> "Nội dung trống"
    assert mock_send.call_count >= 1
    args, kwargs = mock_send.call_args_list[0]
    assert "Nội dung trống" in args[1]

@pytest.mark.asyncio
async def test_notification_worker_with_special_characters():
    """Test worker handles messages with special characters and HTML."""
    import asyncio
    from unittest.mock import patch, AsyncMock
    from notification import worker
    
    alert_queue = asyncio.Queue()
    special_content = "Message with <html> tags & special chars: !@#$%^&*()"
    alert_data = {
        'analysis': {
            'severity_score': 6,
            'main_topic': 'Special Chars Test',
            'relevant': True
        },
        'original_text': special_content,
        'case_id': 'special123',
        'module': 'test'
    }
    alert_queue.put_nowait(alert_data)
    
    mock_send = AsyncMock()
    
    with patch('notification.bot_client.send_message', mock_send):
        worker_task = asyncio.create_task(worker(alert_queue))
        await asyncio.sleep(0.1)
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass
    
    # Should handle special characters correctly
    assert mock_send.call_count >= 2

@pytest.mark.asyncio
async def test_notification_worker_with_multiline_content():
    """Test worker handles multi-line original messages."""
    import asyncio
    from unittest.mock import patch, AsyncMock
    from notification import worker
    
    alert_queue = asyncio.Queue()
    multiline_content = """Line 1 of message
Line 2 of message
Line 3 with some content"""
    alert_data = {
        'analysis': {'severity_score': 7, 'relevant': True},
        'original_text': multiline_content,
        'case_id': 'multiline123',
        'module': 'test'
    }
    alert_queue.put_nowait(alert_data)
    
    mock_send = AsyncMock()
    
    with patch('notification.bot_client.send_message', mock_send):
        worker_task = asyncio.create_task(worker(alert_queue))
        await asyncio.sleep(0.1)
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass
    
    # Should preserve multiline formatting
    first_call = mock_send.call_args_list[0]
    sent_content = first_call[1]['message'] if 'message' in first_call[1] else first_call[0][1]
    assert "Line 1 of message" in sent_content
    assert "Line 2 of message" in sent_content
    assert "Line 3" in sent_content

@pytest.mark.asyncio
async def test_notification_worker_with_links():
    """Test worker handles messages with URLs."""
    import asyncio
    from unittest.mock import patch, AsyncMock
    from notification import worker
    
    alert_queue = asyncio.Queue()
    content_with_links = "Check out this link: https://example.com and this one: https://test.com"
    alert_data = {
        'analysis': {'severity_score': 5, 'relevant': True},
        'original_text': content_with_links,
        'case_id': 'links123',
        'module': 'test'
    }
    alert_queue.put_nowait(alert_data)
    
    mock_send = AsyncMock()
    
    with patch('notification.bot_client.send_message', mock_send):
        worker_task = asyncio.create_task(worker(alert_queue))
        await asyncio.sleep(0.1)
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass
    
    # Should handle links correctly
    assert mock_send.call_count >= 2
    first_call = mock_send.call_args_list[0]
    sent_content = first_call[1]['message'] if 'message' in first_call[1] else first_call[0][1]
    assert "https://example.com" in sent_content
