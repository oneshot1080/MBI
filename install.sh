#!/bin/bash

# simple_osint Smart Installer & Bootstrapper for WSL (Ubuntu)
# Version: 2.0 (Ollama Optimized)

set -e

REPO_URL="https://github.com/YourUsername/simple_osint.git" # <--- THAY LINK REPO CỦA BẠN VÀO ĐÂY
TARGET_DIR="$HOME/simple_osint"

echo "🚀 Bắt đầu quá trình thiết lập simple_osint System..."

# 1. Bật Systemd trên WSL (Nếu chưa có)
if [ ! -f "/etc/wsl.conf" ] || ! grep -q "systemd=true" /etc/wsl.conf; then
    echo "⚙️ Đang cấu hình Systemd cho WSL..."
    sudo bash -c 'cat <<EOT >> /etc/wsl.conf
[boot]
systemd=true
EOT'
    echo "⚠️ ĐÃ BẬT SYSTEMD. Vui lòng chạy lệnh 'wsl --shutdown' trên Windows PowerShell, sau đó khởi động lại WSL và chạy lại script này."
    exit 0
fi

# 2. Cập nhật hệ thống
echo "📦 Cập nhật package hệ thống..."
sudo apt-get update
sudo apt-get install -y python3-pip python3-venv git curl build-essential wget jq

# 3. Kiểm tra và Clone dự án
if [ ! -d "$TARGET_DIR/.git" ]; then
    echo "📥 Đang tải mã nguồn từ GitHub..."
    if [ "$REPO_URL" == "https://github.com/YourUsername/simple_osint.git" ]; then
        echo "❌ LỖI: Bạn chưa cập nhật REPO_URL trong file install.sh!"
        exit 1
    fi
    git clone "$REPO_URL" "$TARGET_DIR"
    cd "$TARGET_DIR"
else
    echo "✅ Mã nguồn đã tồn tại tại $TARGET_DIR."
    cd "$TARGET_DIR"
    git pull
fi

# 4. Cài đặt llama.cpp
if [ ! -d "llama.cpp" ]; then
    echo "📥 Đang tải và biên dịch llama.cpp..."
    sudo apt-get install -y cmake
    git clone https://github.com/ggerganov/llama.cpp
    cd llama.cpp
    cmake -B build -DGGML_CUDA=OFF # Tắt CUDA để mặc định chạy CPU, người dùng có thể sửa sau
    cmake --build build --config Release -j$(nproc)
    cd ..
else
    echo "✅ llama.cpp đã được cài đặt."
fi

# 5. Tải Model
echo "📂 Thiết lập model LLM..."
mkdir -p models
MODEL_PATH="models/Arcee-VyLinh.Q4_K_M.gguf"

if [ ! -f "$MODEL_PATH" ]; then
    echo "📥 Đang tải model Arcee-VyLinh (Q4_K_M) từ HuggingFace..."
    curl -L -o "$MODEL_PATH" https://huggingface.co/Arcee-AI/Arcee-VyLinh-GGUF/resolve/main/Arcee-VyLinh.Q4_K_M.gguf?download=true
fi

# 6. Thiết lập Python Virtual Environment
echo "🐍 Thiết lập môi trường Python..."
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install telethon aiofiles python-dotenv requests

# 7. Thiết lập Systemd Services
echo "🛠️ Cấu hình Systemd Services..."
USER_NAME=$(whoami)

# Service cho llama.cpp server
sudo bash -c "cat <<EOT > /etc/systemd/system/llama_server.service
[Unit]
Description=llama.cpp Server
After=network.target

[Service]
Type=simple
User=$USER_NAME
WorkingDirectory=$TARGET_DIR
ExecStart=$TARGET_DIR/llama.cpp/build/bin/llama-server -m $TARGET_DIR/$MODEL_PATH --port 8080 --host 0.0.0.0 -c 4096 --api-key \"\"
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOT"

# Service cho simple_osint
sudo bash -c "cat <<EOT > /etc/systemd/system/simple_osint.service
[Unit]
Description=simple_osint OSINT Monitor Service
After=network.target llama_server.service
Requires=llama_server.service

[Service]
Type=simple
User=$USER_NAME
WorkingDirectory=$TARGET_DIR
ExecStart=$TARGET_DIR/.venv/bin/python3 $TARGET_DIR/main.py
Restart=always
RestartSec=5
StandardOutput=append:$TARGET_DIR/logs/system.log
StandardError=append:$TARGET_DIR/logs/system.err.log

[Install]
WantedBy=multi-user.target
EOT"

sudo systemctl daemon-reload
sudo systemctl enable llama_server
sudo systemctl enable simple_osint

# 8. Khởi tạo file log và .env
mkdir -p logs
touch logs/system.log logs/system.err.log

if [ ! -f ".env" ]; then
    cp .env.example .env
    echo "📝 Đã tạo file .env. Vui lòng điền Token vào đó."
fi

echo ""
echo "✅ Cài đặt hoàn tất!"
echo "-------------------------------------------------------"
echo "Vị trí dự án: $TARGET_DIR"
echo "1. Chỉnh sửa file .env: nano $TARGET_DIR/.env"
echo "2. Khởi động hệ thống: sudo systemctl start simple_osint"
echo "3. Kiểm tra trạng thái: ./health_check.sh"
echo "-------------------------------------------------------"
