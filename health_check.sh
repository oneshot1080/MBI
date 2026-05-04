#!/bin/bash

echo "🏥 Checking simple_osint System Health..."

# 1. Check llama.cpp Server (8080)
if curl -s http://127.0.0.1:8080/v1/models > /dev/null; then
    echo "✅ llama.cpp Server is RUNNING"
else
    echo "❌ llama.cpp Server is DOWN. Restarting..."
    sudo systemctl restart llama_server
fi

# 2. Check simple_osint Service
if systemctl is-active --quiet simple_osint; then
    echo "✅ simple_osint Service is ACTIVE"
else
    echo "❌ simple_osint Service is INACTIVE. Restarting..."
    sudo systemctl restart simple_osint
fi

# 3. Check llama.cpp logs
if journalctl -u llama_server -n 10 | grep -q "HTTP server listening"; then
    echo "✅ llama.cpp Server is READY"
else
    echo "⚠️ llama.cpp Server might still be loading or has issues."
fi

echo "-----------------------------------"
systemctl status simple_osint --no-pager
