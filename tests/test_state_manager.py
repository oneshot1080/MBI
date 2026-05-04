import pytest
import os
import json
import asyncio
from core.state_manager import StateManager

@pytest.fixture
def state_file(tmp_path):
    return os.path.join(tmp_path, "state.json")

@pytest.mark.asyncio
async def test_load_state_non_existent(state_file):
    manager = StateManager(state_file)
    state = await manager.load_state()
    assert state == {}

@pytest.mark.asyncio
async def test_load_state_existing(state_file):
    initial_state = {"last_id": 123, "processed_count": 5}
    with open(state_file, "w") as f:
        json.dump(initial_state, f)
    
    manager = StateManager(state_file)
    state = await manager.load_state()
    assert state == initial_state

@pytest.mark.asyncio
async def test_save_state(state_file):
    manager = StateManager(state_file)
    new_state = {"last_id": 456}
    await manager.save_state(new_state)
    
    assert os.path.exists(state_file)
    with open(state_file, "r") as f:
        saved_state = json.load(f)
    assert saved_state == new_state

@pytest.mark.asyncio
async def test_load_after_save(state_file):
    manager = StateManager(state_file)
    state_to_save = {"key": "value"}
    await manager.save_state(state_to_save)
    
    loaded_state = await manager.load_state()
    assert loaded_state == state_to_save
