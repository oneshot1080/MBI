#!/bin/bash

# =================================================================
# OMNI-TRACE OSINT SYSTEM - WSL DEPLOYMENT SCRIPT
# =================================================================

set -e

# Màu sắc cho log
GREEN='\033[0;32m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

echo -e "${BLUE}>>> Đang chuẩn bị môi trường WSL cho OMNI-TRACE...${NC}"

# 1. Cập nhật hệ thống
echo -e "${BLUE}>>> Cập nhật APT...${NC}"
sudo apt update && sudo apt install -y curl git python3-pip python3-venv

# 2. Cài đặt uv (Package manager siêu nhanh)
if ! command -v uv &> /dev/null
then
    echo -e "${BLUE}>>> Đang cài đặt uv...${NC}"
    curl -LsSf https://astral.sh/uv/install.sh | sh
    source $HOME/.cargo/env
else
    echo -e "${GREEN}>>> uv đã được cài đặt.${NC}"
fi

# 3. Tạo thư mục làm việc
PROJECT_DIR="omni_trace"
if [ ! -d "$PROJECT_DIR" ]; then
    mkdir "$PROJECT_DIR"
fi
cd "$PROJECT_DIR"

# 4. Khởi tạo môi trường ảo và cài đặt dependencies
echo -e "${BLUE}>>> Cài đặt Python 3.12 và các thư viện...${NC}"
uv venv --python 3.12
source .venv/bin/activate
uv pip install -e . || echo "Cảnh báo: Không tìm thấy pyproject.toml, thử cài đặt thủ công..."
uv pip install telethon aiohttp aiofiles python-dotenv

# 5. Thiết lập thư mục logs
mkdir -p logs data
touch logs/sni_notified_log.jsonl logs/mti_notified_log.jsonl logs/mti_malware_db.jsonl

# 6. Thiết lập file .env (Nếu chưa có)
if [ ! -f ".env" ]; then
    echo -e "${BLUE}>>> Thiết lập file .env...${NC}"
    cat <<EOF > .env
# Telegram API
TG_API_ID=
TG_API_HASH=
TG_BOT_TOKEN=
TG_AUDIT_BOT_TOKEN=
TG_USER_ID=

# LLM Configuration
GROQ_API_KEY=
EOF
    echo -e "${GREEN}>>> Đã tạo file .env. VUI LÒNG ĐIỀN API KEY CỦA BẠN VÀO FILE NÀY.${NC}"
fi

# 7. Tạo script chạy nhanh
cat <<EOF > run.sh
#!/bin/bash
source .venv/bin/activate
uv run main.py
EOF
chmod +x run.sh

echo -e "\n${GREEN}====================================================${NC}"
echo -e "${GREEN}CHÚC MỪNG! HỆ THỐNG ĐÃ SẴN SÀNG TRÊN WSL.${NC}"
echo -e "1. Chạy 'nano .env' để điền các API Key của bạn."
echo -e "2. Chạy './run.sh' để khởi động hệ thống."
echo -e "${GREEN}====================================================${NC}"
