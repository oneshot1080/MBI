# Operations Runbook

## Deployment

### Production Deployment
1. Ensure all tests pass: `pytest`
2. Run the installer script: `./install.sh`
3. Verify services are running:
   ```bash
   sudo systemctl status llama_server
   sudo systemctl status simple_osint
   ```

### Environment Variables
Ensure the following are set in the `.env` file in the production directory:
- `TG_API_ID`
- `TG_API_HASH`
- `TG_BOT_TOKEN`
- `TG_AUDIT_BOT_TOKEN`
- `TG_USER_ID`

## Monitoring

### Health Check
- Command: `./health_check.sh`
- Expected: All services "RUNNING" or "ACTIVE"

### Logs
- System logs: `logs/system.log`
- Error logs: `logs/system.err.log`
- Llama server logs: `journalctl -u llama_server`
- Main service logs: `journalctl -u simple_osint`

## Common Issues

### Issue: llama.cpp Server is DOWN
**Symptoms:** `./health_check.sh` reports server is DOWN, LLM analysis fails.
**Solution:**
1. Manually restart: `sudo systemctl restart llama_server`
2. Check logs: `journalctl -u llama_server -e`
3. Verify model file exists: `ls -l models/Arcee-VyLinh.Q4_K_M.gguf`

### Issue: Telegram Connection Failure
**Symptoms:** Logs show connection timeouts or authentication errors.
**Solution:**
1. Verify `TG_API_ID` and `TG_API_HASH` in `.env`.
2. Ensure the server has outbound internet access to Telegram servers.
3. Check if the session file is corrupted (e.g., `bot_session.session`).

### Issue: High CPU/Memory Usage
**Symptoms:** System becomes unresponsive, llama_server crashes.
**Solution:**
1. Monitor resources: `top` or `htop`.
2. Check `llama_server` parameters in `/etc/systemd/system/llama_server.service`.
3. Consider reducing context size (`-c`) or using a smaller model.

## Rollback Procedures

### Quick Rollback
```bash
# Revert code to previous git commit
git checkout HEAD^
sudo systemctl restart simple_osint
```

### Dependency Rollback
```bash
# Revert uv/pip environment
# (Assuming a snapshot or previous state exists)
pip install -r requirements.txt.old
```
