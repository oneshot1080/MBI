import pytest
import os
from core.state_manager import StateManager

@pytest.fixture
def state_file(tmp_path):
    return os.path.join(tmp_path, "invalid.json")

@pytest.mark.asyncio
async def test_load_state_invalid_json(state_file):
    with open(state_file, "w") as f:
        f.write("invalid json")
    
    manager = StateManager(state_file)
    state = await manager.load_state()
    assert state == {}

@pytest.mark.asyncio
async def test_load_state_empty_file(state_file):
    with open(state_file, "w") as f:
        f.write("")
    
    manager = StateManager(state_file)
    state = await manager.load_state()
    assert state == {}
