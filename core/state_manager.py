import json
import os
import aiofiles

class StateManager:
    def __init__(self, state_file: str):
        self.state_file = state_file

    async def load_state(self) -> dict:
        if not os.path.exists(self.state_file):
            return {}
        
        async with aiofiles.open(self.state_file, mode='r') as f:
            content = await f.read()
            if not content:
                return {}
            try:
                return json.loads(content)
            except json.JSONDecodeError:
                return {}

    async def save_state(self, state: dict):
        async with aiofiles.open(self.state_file, mode='w') as f:
            await f.write(json.dumps(state, indent=4))
