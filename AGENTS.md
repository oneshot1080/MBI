# MTI_LOCAL — môi trường hiện hành

- Repository này chạy native trên Linux (đã chuyển từ Windows sang Linux native) hoặc containerized qua Docker.
- Dữ liệu hiện hành: `data/<profile>/`; job history: `data/admin/jobs.sqlite`. Tra cứu hệ thống này dùng DB local, không SSH tới host cũ.
- Entry points: `python start.py` (Linux/Docker); `Start-MBI.ps1` chỉ dành cho máy Windows cũ. Console loopback `127.0.0.1:8501`, realtime theo phiên mặc định cho `mti`.
- Local/offline không đồng nghĩa không mạng hoặc không side effects: Telegram/analyzer/web vẫn dùng providers; không khởi runtime để kiểm tra docs.
- Deployment chuẩn hoá bằng Docker/Compose; production-named types/helpers và plan/spec cũ là capability/tài liệu kế thừa.
- Giữ nguyên các thay đổi chưa commit của người dùng; không đồng bộ source/state hoặc sửa runtime chỉ để cập nhật docs.

# CodeGraph — Code Intelligence

This project is indexed by CodeGraph (`.codegraph/`). Prefer graph queries over blind grep.

- Before editing a function or tracing callers, run `codegraph explore "<question>"` or `codegraph impact <symbol>` from the project root; MCP equivalent: `codegraph_explore` (server: `codegraph serve --mcp`).
- Search symbols: `codegraph query`; callers/callees: `codegraph callers|callees <symbol>`; blast radius: `codegraph impact <symbol>`.
- Re-index after large changes: `codegraph index`; check staleness: `codegraph status`.
