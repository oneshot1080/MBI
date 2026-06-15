import asyncio
import time
import pytest
from core.llm_engine import RateLimiter

@pytest.mark.asyncio
async def test_rate_limiter_timing():
    # 5 requests per second -> 0.2s delay
    limiter = RateLimiter(5)
    
    start_time = time.perf_counter()
    
    # First call - should be immediate
    await limiter.wait()
    
    # Second call - should wait ~0.2s
    await limiter.wait()
    
    end_time = time.perf_counter()
    duration = end_time - start_time
    
    # Duration should be at least 0.2s (with some margin for execution time)
    assert duration >= 0.18  # Using 0.18 to avoid flakes but ensure it waited

@pytest.mark.asyncio
async def test_rate_limiter_multiple_calls():
    # 10 requests per second -> 0.1s delay
    limiter = RateLimiter(10)
    
    start_time = time.perf_counter()
    
    # 5 calls total
    for _ in range(5):
        await limiter.wait()
        
    end_time = time.perf_counter()
    duration = end_time - start_time
    
    # 4 intervals of 0.1s = 0.4s total wait
    assert duration >= 0.38
