import json
import os
import aiofiles

class StateManager:
    def __init__(self, state_file: str):
        self.state_file = state_file

    async def load_state(self) -> dict:
        try:
            async with aiofiles.open(self.state_file, mode='r') as f:
                content = await f.read()
                if not content:
                    return {}
                return json.loads(content)
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    async def save_state(self, state: dict):
        dir_name = os.path.dirname(self.state_file)
        if dir_name:
            os.makedirs(dir_name, exist_ok=True)
            
        async with aiofiles.open(self.state_file, mode='w') as f:
            await f.write(json.dumps(state, indent=4))
