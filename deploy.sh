#!/bin/sh
# =================================================================
# OMNI-TRACE OSINT SYSTEM (MB-SOC) - Deployment Script
# Optimized for postmarketOS (Alpine-based) + systemd + uv
# =================================================================
# add second line
set -e

# Configuration
PROJECT_NAME="simple_osint"
SERVICE_NAME="sni"
WORKING_DIR=$(pwd)
USER_NAME=$(whoami)

# Colors
GREEN='\033[0;32m'
BLUE='\033[0;34m'
RED='\033[0;31m'
NC='\033[0m'

log() { printf "${BLUE}>>> %s${NC}\n" "$1"; }
success() { printf "${GREEN}✔ %s${NC}\n" "$1"; }
error() { printf "${RED}✘ %s${NC}\n" "$1"; }

# 1. Dependency Management with uv
deploy_app() {
    log "Pulling latest changes from git..."
    if [ -d ".git" ]; then
        git pull
        success "Code updated."
    else
        log "Not a git repository, skipping git pull."
    fi

    log "Updating dependencies with uv..."
    if ! command -v uv > /dev/null 2>&1; then
        error "uv is not installed. Please install it first: curl -LsSf https://astral.sh/uv/install.sh | sh"
        exit 1
    fi
    uv sync
    success "Dependencies synced."

    log "Ensuring data and log directories exist..."
    mkdir -p logs data
    touch logs/system.log logs/system.err.log
    success "Directories prepared."
}

# 2. Systemd Service Setup
setup_services() {
    log "Configuring systemd service..."
    
    log "Creating $SERVICE_NAME.service..."
    sudo sh -c "cat <<EOF > /etc/systemd/system/$SERVICE_NAME.service
[Unit]
Description=OMNI-TRACE OSINT Monitor Service
After=network.target

[Service]
Type=simple
User=$USER_NAME
WorkingDirectory=$WORKING_DIR
ExecStart=$WORKING_DIR/.venv/bin/python main.py
Restart=always
RestartSec=5
StandardOutput=append:$WORKING_DIR/logs/system.log
StandardError=append:$WORKING_DIR/logs/system.err.log

[Install]
WantedBy=multi-user.target
EOF"

    sudo systemctl daemon-reload
    sudo systemctl enable $SERVICE_NAME
    success "Service configured and enabled."
}

# 3. Restart and Check
restart_all() {
    log "Restarting service..."
    sudo systemctl restart $SERVICE_NAME
    success "Service restarted."
}

health_check() {
    log "Checking system health..."
    
    if systemctl is-active --quiet $SERVICE_NAME; then
        success "Main Service is ACTIVE"
    else
        error "Main Service is INACTIVE"
    fi

    log "Checking Groq API connectivity..."
    if curl -s -I https://api.groq.com/openai/v1/models > /dev/null 2>&1; then
        success "Groq API is reachable."
    else
        error "Groq API is unreachable."
    fi
    
    printf "--- Last 5 lines of logs ---\n"
    if [ -f "logs/system.log" ]; then
        tail -n 5 logs/system.log
    fi
}

case "$1" in
    "init")
        deploy_app
        setup_services
        restart_all
        health_check
        ;;
    "sync")
        deploy_app
        restart_all
        ;;
    "restart")
        restart_all
        health_check
        ;;
    "check")
        health_check
        ;;
    "service")
        setup_services
        ;;
    *)
        printf "Usage: %s {init|sync|restart|check|service}\n" "$0"
        ;;
esac
