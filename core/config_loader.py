import json
import os
import re
from dotenv import load_dotenv

# Tải các biến môi trường từ file .env
load_dotenv()

CONFIG_PATH = os.path.join(os.path.dirname(__file__), '..', 'config.json')

def _resolve_env_vars(obj):
    """Đệ quy thay thế các placeholder dạng ${VAR_NAME} bằng giá trị từ env."""
    if isinstance(obj, dict):
        return {k: _resolve_env_vars(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [_resolve_env_vars(i) for i in obj]
    elif isinstance(obj, str):
        match = re.match(r'^\$\{(.*)\}$', obj)
        if match:
            env_var = match.group(1)
            val = os.getenv(env_var, obj)
            # Thử chuyển sang số nếu có thể
            if isinstance(val, str) and (val.isdigit() or (val.startswith('-') and val[1:].isdigit())):
                return int(val)
            return val
    return obj

def load_config():
    with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
        config = json.load(f)
    return _resolve_env_vars(config)

def save_config(config):
    with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
