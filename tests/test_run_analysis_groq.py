import pytest
from unittest.mock import patch, MagicMock, AsyncMock
import asyncio
from core.base_processor import BaseProcessor

@pytest.mark.asyncio
async def test_run_analysis_enforces_groq_success():
    """Test that run_analysis uses groq_server when configured correctly."""
    mock_config = {
        "groq_server": {
            "url": "https://api.groq.com/openai/v1/chat/completions",
            "api_key": "valid_key",
            "model": "llama3-70b-8192"
        },
        "llama_server": {
            "url": "http://localhost:8080/v1/chat/completions",
            "api_key": "",
            "model": "arcee-vylinh"
        },
        "monitored_topics": {
            "test_module": {"Topic": ["SubTopic"]}
        }
    }
    
    with patch("core.base_processor.load_config", return_value=mock_config), \
         patch("core.base_processor.analyze_message", new_callable=AsyncMock) as mock_analyze:
        
        processor = BaseProcessor("test_module")
        await processor.run_analysis("test text", system_prompt="prompt")
        
        # Verify it called analyze_message with groq_server config
        mock_analyze.assert_called_once()
        args, kwargs = mock_analyze.call_args
        assert args[1] == mock_config["groq_server"]

@pytest.mark.asyncio
async def test_run_analysis_fails_on_missing_api_key():
    """Test that run_analysis returns None when Groq API key is missing."""
    mock_config = {
        "groq_server": {
            "url": "https://api.groq.com/openai/v1/chat/completions",
            "api_key": "",
            "model": "llama3-70b-8192"
        },
        "llama_server": {
            "url": "http://localhost:8080/v1/chat/completions",
            "api_key": "some_key",
            "model": "arcee-vylinh"
        }
    }
    
    with patch("core.base_processor.load_config", return_value=mock_config), \
         patch("core.base_processor.analyze_message", new_callable=AsyncMock) as mock_analyze:
        
        processor = BaseProcessor("test_module")
        result = await processor.run_analysis("test text", system_prompt="prompt")
        
        assert result is None
        mock_analyze.assert_not_called()

@pytest.mark.asyncio
async def test_run_analysis_fails_on_placeholder_api_key():
    """Test that run_analysis returns None when Groq API key is a placeholder."""
    mock_config = {
        "groq_server": {
            "url": "https://api.groq.com/openai/v1/chat/completions",
            "api_key": "${GROQ_API_KEY}",
            "model": "llama3-70b-8192"
        }
    }
    
    with patch("core.base_processor.load_config", return_value=mock_config), \
         patch("core.base_processor.analyze_message", new_callable=AsyncMock) as mock_analyze:
        
        processor = BaseProcessor("test_module")
        result = await processor.run_analysis("test text", system_prompt="prompt")
        
        assert result is None
        mock_analyze.assert_not_called()

@pytest.mark.asyncio
async def test_run_analysis_no_fallback_to_llama():
    """Test that run_analysis does not fall back to llama_server even if it is configured."""
    mock_config = {
        "groq_server": {
            "url": "https://api.groq.com/openai/v1/chat/completions",
            "api_key": "",
            "model": "llama3-70b-8192"
        },
        "llama_server": {
            "url": "http://localhost:8080/v1/chat/completions",
            "api_key": "valid_local_key",
            "model": "arcee-vylinh"
        }
    }
    
    with patch("core.base_processor.load_config", return_value=mock_config), \
         patch("core.base_processor.analyze_message", new_callable=AsyncMock) as mock_analyze:
        
        processor = BaseProcessor("test_module")
        result = await processor.run_analysis("test text", system_prompt="prompt")
        
        assert result is None
        mock_analyze.assert_not_called()
