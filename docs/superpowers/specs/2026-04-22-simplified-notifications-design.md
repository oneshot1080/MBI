# Simplified Notification System Design

## Overview

This design implements a simplified notification system for the MB-SOC OSINT platform that sends users only essential information (severity score and LLM response) alongside the original message content from monitored Telegram channels.

**Date:** 2026-04-22  
**Author:** Claude Code  
**Status:** Design Phase  

## Problem Statement

The current notification system sends rich, formatted alerts with multiple fields (severity, topic, entities, etc.). Users want a simpler approach:
- Alert messages should contain ONLY severity score and LLM response
- Include original message content for context
- No complex forwarding logic needed due to bot permission limitations

## Solution Approach

**Approach 1 Selected:** Extend Notification Component with Content Transmission

Rather than forwarding messages (which requires complex permissions), the bot will:
1. Send the original message content directly
2. Follow with a simplified alert containing only severity score and LLM JSON

## Architecture

### Current Flow
```
Worker → Alert Queue → Notification → User (formatted rich alert)
```

### New Flow
```
Worker → Alert Queue → Notification → User (original content + simplified alert)
```

### Key Changes
1. Simplified `format_alert()` function - only shows severity_score + LLM JSON
2. Enhanced notification worker - sends original message content before simplified alert
3. Leverages existing bot client for both operations (no new permissions needed)
4. Maintains existing data flow through alert_queue

## Component Changes

### 1. Simplified Alert Formatter

**File:** `utils/helpers.py`

**New Function:**
```python
def format_simple_alert(analysis):
    """Format alert with only severity_score and LLM JSON response."""
    score = analysis.get('severity_score', 0)
    llm_json = json.dumps(analysis, ensure_ascii=False, indent=2)
    
    return (
        f"⚠️ <b>Severity Score: {score}/10</b>\n"
        f"📊 <b>LLM Analysis:</b>\n"
        f"<pre>{llm_json}</pre>"
    )
```

**Rationale:** Simplifies alert to only essential information as requested by user.

### 2. Enhanced Notification Worker

**File:** `notification.py`

**Updated Function:**
```python
async def worker(alert_queue):
    """Lấy cảnh báo từ asyncio.Queue và gửi qua Telegram Bot"""
    logger.info(f"Notification Worker: Đang lắng nghe alert_queue...")
    
    while True:
        try:
            alert_data = await alert_queue.get()
            
            target_user_id = int(config['telegram']['my_user_id'])
            
            # 1. Send original message content
            original_content = alert_data['original_text']
            try:
                await bot_client.send_message(
                    target_user_id, 
                    f"📩 <b>Original Message:</b>\n\n{original_content}",
                    parse_mode='html'
                )
                logger.info("Đã gửi nội dung tin nhắn gốc")
            except Exception as e:
                logger.warning(f"Failed to send original content: {e}")
            
            # 2. Send simplified alert
            analysis = alert_data['analysis']
            try:
                alert_msg = format_simple_alert(analysis)
                await bot_client.send_message(target_user_id, alert_msg, parse_mode='html')
                logger.info(f"Đã gửi cảnh báo tới Telegram (Case: {alert_data.get('case_id')})")
            except Exception as e:
                logger.critical(f"Failed to send alert: {e}")
            
            alert_queue.task_done()
                
        except Exception as e:
            logger.error(f"Lỗi trong Notification Worker: {e}", exc_info=True)
            await asyncio.sleep(1)
```

**Rationale:** Sends both messages sequentially with proper error handling for each.

### 3. Data Flow Updates

**Files:** `listenner.py`, `worker.py`

**Changes Required:**
- No structural changes needed - `original_text` is already available in `alert_data`
- Existing data flow preserves message content through the pipeline

**Data Structure (Existing):**
```python
alert_data = {
    "analysis": {...},  # LLM result
    "original_text": "...",  # Already available
    "case_id": "...",
    "module": "...",
    "timestamp": ...,
    "metadata": {...}
}
```

## Error Handling

### Message Sending Failures

**Original Content Failures:**
- **Network errors**: Log warning and continue with alert
- **Content too long**: Truncate at 4096 characters (Telegram limit)
- **Empty content**: Send placeholder text "Nội dung trống"

**Alert Failures:**
- **Critical failure**: Log as critical - this is the primary notification
- **Retry logic**: One retry attempt before giving up
- **Fallback**: Consider alternative notification methods if alert fails

### Error Recovery Strategy
```python
try:
    # Send original message content
    content = alert_data['original_text'][:4096]  # Truncate if needed
    await bot_client.send_message(target_user_id, f"📩 <b>Original Message:</b>\n\n{content}")
except Exception as e:
    logger.warning(f"Failed to send original content: {e}")
    # Continue with alert regardless
    
try:
    # Send simplified alert
    alert_msg = format_simple_alert(analysis)
    await bot_client.send_message(target_user_id, alert_msg, parse_mode='html')
except Exception as e:
    logger.critical(f"Failed to send alert: {e}")
    # Alert user through alternative means if critical
```

### Content Handling
- **Very long messages**: Truncate at 4096 characters (Telegram API limit)
- **Special characters**: Preserve HTML formatting where possible
- **Empty content**: Handle gracefully with "Nội dung trống" placeholder
- **Media messages**: Handle text description only

## Testing Strategy

### Unit Tests

**Test Coverage:**
- `format_simple_alert()` with various LLM responses
- JSON formatting and HTML rendering
- Message content truncation logic (4096 char limit)
- Error handling paths (empty content, special characters)
- Edge cases (empty analysis, missing fields)

**Test File:** `tests/test_simplified_notifications.py`

### Integration Tests

**Test Scenarios:**
- Full notification pipeline with mock Telegram client
- Verify both messages are sent in correct order (content → alert)
- Test with different message lengths and formats
- Test error recovery when one message fails
- Test data flow from worker through queues to notification

**Test Environment:** Mock Telegram client, isolated queues

### Manual Testing

**Real-World Testing:**
- Test with actual Telegram messages from monitored channels
- Verify original content formatting is preserved
- Confirm alerts contain only severity_score + LLM JSON
- Test with various message types (text, links, special chars)
- Test performance with high message volumes

**Test Areas:**
- ✅ Simplified alert format accuracy
- ✅ Original content transmission
- ✅ Message ordering (content first, then alert)
- ✅ Error handling robustness
- ✅ Long message handling (truncation)
- ✅ Special character preservation

## Implementation Phases

### Phase 1: Simplified Alert Format
**Duration:** 1-2 hours

**Tasks:**
- Create `format_simple_alert()` function in `utils/helpers.py`
- Test with sample LLM responses
- Verify JSON rendering works correctly
- Unit tests for the new function

**Success Criteria:** Alert displays only severity score and LLM JSON correctly.

### Phase 2: Content Transmission
**Duration:** 2-3 hours

**Tasks:**
- Update `notification.py` worker to send original message content
- Add message truncation logic (4096 char limit)
- Add error handling for content sending
- Test with various message lengths

**Success Criteria:** Original message content is sent before alert, proper truncation for long messages.

### Phase 3: Combined Notification
**Duration:** 2-3 hours

**Tasks:**
- Implement sequential sending (content → alert)
- Add error handling for both message sends
- Add logging for debugging issues
- Test complete notification flow

**Success Criteria:** Both messages sent correctly, proper error handling for failures.

### Phase 4: Integration & Polish
**Duration:** 2-3 hours

**Tasks:**
- Full end-to-end testing with real data
- Optimize for performance with high message volumes
- Add comprehensive logging
- Handle edge cases (empty content, special characters)

**Success Criteria:** System works reliably in production with real Telegram channels.

**Total Duration:** 7-11 hours

## Configuration & Permissions

### Bot Requirements
- **Send messages**: Bot needs permission to send messages to target user
- **Read access**: Access to receive alerts from queue system
- **No forwarding permissions needed**: Simplified design avoids complex permissions

### Configuration Updates
**No changes needed** - existing `config.json` structure supports this:
- `telegram.bot_token` already configured
- `telegram.my_user_id` already configured
- Alert data structure already contains `original_text`

### Environment Setup
```bash
# Ensure bot token is valid in config.json
# Ensure my_user_id is correctly configured
# No additional setup required
```

## Benefits & Trade-offs

### Benefits
- **Simplified UX**: Users receive only essential information (score + analysis)
- **Complete context**: Original message content provides full context
- **No permission issues**: Avoids complex channel administration permissions
- **Cleaner implementation**: Simpler code structure without forwarding logic
- **Better error handling**: More control over message formatting and delivery
- **Reliability**: Fewer points of failure in the notification pipeline

### Trade-offs
- **Two messages per alert**: Users receive two separate messages instead of one
- **No media forwarding**: Only text content is transmitted
- **Manual correlation**: Users mentally connect original content with analysis

## Expected User Experience

### Message Flow
1. **First Message**: `📩 Original Message: [content from monitored channel]`
2. **Second Message**: `⚠️ Severity Score: X/10` + `📊 LLM Analysis: [JSON]`

### Example Output

**Message 1 (Original Content):**
```
📩 <b>Original Message:</b>

Breaking: New zero-day vulnerability discovered in Vercel platform affecting thousands of websites. Security researchers are investigating the impact and potential exploitation methods.
```

**Message 2 (Simplified Alert):**
```
⚠️ <b>Severity Score: 9/10</b>
📊 <b>LLM Analysis:</b>
{
  "relevant": true,
  "main_topic": "Lỗ hổng bảo mật",
  "sub_topic": "Zero-day Cloud Platform",
  "affected_entities": ["Vercel", "Thousands of websites"],
  "malware_names": [],
  "target_region": "Toàn cầu",
  "severity_score": 9,
  "severity_reason": "Zero-day trên nền tảng Cloud lớn Vercel",
  "is_data_leak": false
}
```

## Performance Considerations

### Message Rate
- **Current system**: Handles high message volumes through queue system
- **New system**: Same throughput, just different message format
- **No performance impact**: Same number of messages, just simpler content

### Telegram API Limits
- **Rate limiting**: Implement backoff if Telegram limits are hit
- **Message size**: Truncate at 4096 characters to respect API limits
- **Error recovery**: Retry logic for failed sends

### Monitoring
- Track success rate of message delivery
- Monitor for Telegram API rate limit issues
- Log forwarding failures for debugging

## Future Enhancements

### Potential Improvements
- **Message bundling**: Optionally combine content and alert in single message
- **HTML formatting**: Enhanced rendering of original content
- **Filter options**: User preferences for which channels trigger notifications
- **Rate limiting**: Throttle notifications during high-volume events
- **Analytics**: Track notification open rates and user engagement

### Extensibility
- Design allows easy addition of more alert formats
- Modular formatting functions for different use cases
- Pluggable error handling strategies

## Conclusion

This design provides a clean, simplified notification system that meets user requirements while leveraging existing infrastructure. The approach avoids complex permission requirements, provides clear user experience with separate messages for content and analysis, and maintains reliability through robust error handling.

The implementation can be completed in phases with each phase independently testable, reducing risk and ensuring quality throughout development.