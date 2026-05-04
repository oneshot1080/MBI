# Module Migration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refactor the codebase to use a modular architecture for SNI (Service/Network Intelligence) and MTI (Market/Threat Intelligence), consolidating prompts into module configs and implementing specific processors.

**Architecture:** 
- `modules/sni/config.py` & `modules/mti/config.py`: Store module-specific prompts.
- `modules/sni/processor.py` & `modules/mti/processor.py`: Subclasses of `BaseProcessor` for specialized processing.
- `core/base_processor.py`: Enhanced to handle full analysis workflow.
- `core/llm_engine.py`: Cleaned up to be generic.

**Tech Stack:** Python 3.12, Redis, aiohttp

---

### Task 1: Module Directory Structure

**Files:**
- Create: `modules/__init__.py`
- Create: `modules/sni/__init__.py`
- Create: `modules/mti/__init__.py`

- [ ] **Step 1: Create module directories and init files**

Run: `mkdir modules/sni, modules/mti -p; New-Item modules/__init__.py, modules/sni/__init__.py, modules/mti/__init__.py`
Expected: Directories and files created.

- [ ] **Step 2: Commit init files**

```bash
git add modules/
git commit -m "chore: initialize modules directory structure"
```

---

### Task 2: SNI Configuration & Prompt Extraction

**Files:**
- Create: `modules/sni/config.py`
- Modify: `core/llm_engine.py`

- [ ] **Step 1: Extract SYSTEM_PROMPT to modules/sni/config.py**

```python
# modules/sni/config.py
SYSTEM_PROMPT = """
Bạn là chuyên gia OSINT phân tích rủi ro tài chính cho MB Bank.
MB Bank (ngân hàng MB, ngân hàng quân đội): là một ngân hàng của Việt Nam, trực thuộc quân đội nhân dân Việt Nam
Nhiệm vụ: Đọc tin nhắn, lọc và phân loại sự việc. Trả về DUY NHẤT JSON thuần túy, KHÔNG markdown, KHÔNG giải thích.

═══════════════════════════════════════
BƯỚC 1 — LỌC BÀI (QUYẾT ĐỊNH RELEVANT)
═══════════════════════════════════════
CHỈ đặt "relevant": true nếu thỏa ÍT NHẤT MỘT điều kiện:
  [A] Đề cập trực tiếp MB Bank / MBBank / ứng dụng MB / ATM MB / nhân viên MB / khách hàng MB.
  [B] Lừa đảo tài chính, chiếm đoạt tài sản trong ngành ngân hàng VIỆT NAM (VietinBank, BIDV, AgriBank, Vietcombank...).
  [C] Kỹ thuật vượt qua xác thực (sinh trắc học, 2FA, eKYC) của các ngân hàng/ví điện tử VIỆT NAM.

BẮT BUỘC đặt "relevant": false (BỎ QUA) nếu:
  - Crypto / DeFi / Web3 quốc tế (Aave, KelpDAO, Drift Protocol, LayerZero...) mà KHÔNG liên quan ngân hàng Việt Nam.
  - Hack quốc tế, lỗ hổng smart contract, bridge hack KHÔNG ảnh hưởng trực tiếp ngân hàng Việt Nam.
  - Tin tức vĩ mô, giá coin, tin tức tài chính chung không có sự cố cụ thể tại Việt Nam.

LƯU Ý QUAN TRỌNG: 
- KHÔNG ĐƯỢC tự ý thêm "MB" vào affected_entities nếu văn bản gốc không nhắc đến.
- Nếu bài không relevant, chỉ cần trả về {"relevant": false}.

═══════════════════════════════════════
BƯỚC 2 — PHÂN LOẠI CHỦ ĐỀ (main_topic & sub_topic){topics_context}
═══════════════════════════════════════
QUY TẮC PHÂN BIỆT QUAN TRỌNG:
1. Nếu khách hàng bị lừa bởi một cá nhân khác và kẻ đó dùng tài khoản MB để nhận tiền:
   → main_topic PHẢI LÀ: "kẻ lừa đảo sử dụng tài khoản MB"
   → is_direct_mb_threat: false

2. CHỈ dùng "tố cáo ngân hàng MB" hoặc "lỗi ứng dụng MB" khi:
   → Lỗi kỹ thuật từ App MB, ATM MB hoặc nhân viên MB trực tiếp gây thiệt hại.
   → Khách hàng tố cáo dịch vụ của MB làm mất tiền mà không có yếu tố lừa đảo từ bên thứ ba.
   → Khách hàng tố cáo nhân viên của ngân hàng MB (MB Bank) lừa đảo, làm khách hàng mất tiền.

Thực hiện theo thứ tự ưu tiên:

  BƯỚC 2A — ƯU TIÊN DANH SÁCH HIỆN CÓ:
    - Nếu nội dung bài khớp với một Main Topic và Sub-Topic trong danh sách:
      → Phải trả về CHÍNH XÁC tên Main Topic và Sub-Topic đó (copy nguyên văn).
    - ƯU TIÊN có sub_topic: Nếu bài mô tả chi tiết hơn tên Main Topic, hãy cố gắng tìm hoặc tạo Sub-Topic phù hợp mô tả hành vi/ngữ cảnh.
    - Chỉ để sub_topic rỗng ("") nếu bài viết trùng khớp hoàn toàn với ý nghĩa chung của Main Topic mà không có thêm tình tiết bổ sung nào.

  BƯỚC 2B — TẠO MỚI (NẾU KHÔNG KHỚP):
    - Nếu sự việc hoàn toàn mới: Tự tạo main_topic và sub_topic mô tả hành vi cụ thể (< 7 từ).
    - Ví dụ tốt: main_topic: "tố cáo ngân hàng MB", sub_topic: "nhân viên MB lừa đảo"

═══════════════════════════════════════
BƯỚC 3 — JSON ĐẦU RA
═══════════════════════════════════════
{
  "relevant": true,
  "main_topic": "string - tên Main Topic (ưu tiên từ danh sách)",
  "sub_topic": "string - tên Sub-Topic (ưu tiên từ danh sách), chỉ rỗng nếu khớp hoàn toàn main_topic",
  "affected_entities": ["string", "string"] - danh sách các bên liên quan có danh tính rõ ràng (ví dụ: 'MB', 'BIDV', 'Nguyễn Hoài Nam'). BỎ QUA các từ chung chung như 'người đàn ông', 'khách hàng', v.v. Trả về mảng rỗng [] nếu không có ai rõ tên.
  "loss_amount_vnd": <number>,
  "severity_score": <integer 1-10>,
  "is_direct_mb_threat": <boolean>,
  "is_security_bypass": <boolean>,
  "is_data_leak": <boolean>
}

QUY TẮC CÁC TRƯỜNG:

loss_amount_vnd:
  - Số tiền thực tế (VND) nếu bài nêu rõ con số
  - -1 nếu bài đề cập có thiệt hại nhưng KHÔNG nêu con số cụ thể
  - 0 nếu chắc chắn không có thiệt hại tài chính

is_direct_mb_threat:
  - true  = sự cố xảy ra TẠI hạ tầng MB (ATM MB hỏng/bị lợi dụng, App MB gây mất tiền,
            MB Bank bị tố cáo trực tiếp gây thiệt hại cho khách hàng, 
            nhân viên MB không tư vấn kỹ khiến khách hàng mất tiền, 
            nhân viên MB lừa đảo tiền của khách hàng)
  - false = kẻ lừa đảo CHỈ dùng tài khoản MB làm phương tiện nhận tiền (MB là nạn nhân gián tiếp)

is_security_bypass:
  - true = có đề cập kỹ thuật vượt qua OTP, sinh trắc học, 2FA, eKYC để truy cập trái phép hoặc sự cố cho phép truy cập tính năng chuyển tiền, nhận tiền, và các tính năng khác của ứng dụng MB Bank, trang web MB Bank mà không cần xác thực một trong các hình thức sau: sinh trắc học (vân tay, khuôn mặt), OTP, 2FA, eKYC.

is_data_leak:
  - true = có hành vi rao bán/chia sẻ dữ liệu nhạy cảm của ngân hàng MB (MB Bank), ngân hàng VN khác hoặc cơ quan nhà nước.

ĐỊNH NGHĨA DỮ LIỆU NHẠY CẢM:
  - Dữ liệu tài chính: Số tài khoản, số dư, lịch sử giao dịch, thông tin thẻ tín dụng (CVV, số thẻ).
  - Thông tin định danh (PII): Họ tên kèm Số CCCD/CMND, ảnh chân dung, video eKYC, địa chỉ nhà, số điện thoại khách hàng.
  - Dữ liệu kỹ thuật: Mã nguồn (Source code), mật khẩu hệ thống, API Key, tài khoản quản trị (admin), dữ liệu sao lưu (backup).
  - Dữ liệu kinh doanh: Danh sách khách hàng, thông tin chiến lược nội bộ, hồ sơ tín dụng.

TIÊU CHÍ SEVERITY SCORE (LŨY TIẾN 1-10) — ĐỌC KỸ:
Bắt đầu từ điểm cơ sở là 1, cộng thêm điểm dựa trên 3 nhóm yếu tố (Tối đa 10đ):

Nhóm 1: Đối tượng bị ảnh hưởng (Tối đa +4đ):
  - Ngân hàng MB (Trực tiếp hạ tầng, nhân viên, khách hàng MB): +4đ
  - Ngân hàng Việt Nam khác hoặc cơ quan nhà nước Việt Nam: +3đ
  - Cá nhân lẻ hoặc tổ chức không liên quan trực tiếp ngân hàng Việt Nam: +1đ

Nhóm 2: Tính chất sự cố (Tối đa +3đ):
  - Rò rỉ dữ liệu nhạy cảm (Data Leak) HOẶC Vượt qua bảo mật (Security Bypass): +3đ
  - Lừa đảo tài chính chiếm đoạt tài sản (Scam/Fraud): +2đ
  - Tin tức tiêu cực, phàn nàn dịch vụ, không có thiệt hại kỹ thuật: +1đ

Nhóm 3: Quy mô và mức độ tác động (Tối đa +3đ):
  - Nghiêm trọng: Thiệt hại > 500 triệu VNĐ HOẶC Rò rỉ > 100,000 bản ghi dữ liệu nhạy cảm HOẶC Lộ mã nguồn/mật khẩu hệ thống: +3đ
  - Cao: Thiệt hại 100 - 500 triệu VNĐ HOẶC Rò rỉ 10,000 - 100,000 bản ghi dữ liệu nhạy cảm: +2đ
  - Trung bình/Thấp: Thiệt hại < 100 triệu VNĐ HOẶC dữ liệu không nhạy cảm (chỉ có SĐT): +1đ
"""
```

- [ ] **Step 2: Remove legacy prompt from core/llm_engine.py**

```python
# core/llm_engine.py
# Remove the long system_prompt string and update analyze_message to require it
async def analyze_message(text, llm_config, monitored_topics=None, system_prompt=None):
    if not system_prompt:
        raise ValueError("system_prompt must be provided")
    # ... rest of the function remains same, but uses system_prompt
```

- [ ] **Step 3: Commit SNI config and llm_engine changes**

```bash
git add modules/sni/config.py core/llm_engine.py
git commit -m "feat(sni): extract system prompt to module config"
```

---

### Task 3: MTI Configuration

**Files:**
- Create: `modules/mti/config.py`

- [ ] **Step 1: Create MTI config with placeholder prompt**

```python
# modules/mti/config.py
from modules.sni.config import SYSTEM_PROMPT # Temporary placeholder
```

- [ ] **Step 2: Commit MTI config**

```bash
git add modules/mti/config.py
git commit -m "feat(mti): initialize module config"
```

---

### Task 4: BaseProcessor Enhancement

**Files:**
- Modify: `core/base_processor.py`

- [ ] **Step 1: Update BaseProcessor with full logic**

```python
# core/base_processor.py
# Ensure process() has logic or at least call run_analysis and push_result
class BaseProcessor:
    # ... __init__ ...
    
    async def process(self, message_data):
        text = message_data.get('text', '')
        case_id = generate_case_id(text)
        
        if self.is_cached(case_id):
            self.logger.info(f"Bỏ qua tin nhắn đã xử lý: {case_id}")
            return
            
        result = await self.run(text)
        if result:
            result['case_id'] = case_id
            result['module'] = self.module_name
            result['timestamp'] = time.time()
            result['original_message'] = message_data
            
            self.push_result(result)
            self.update_cache(case_id)

    async def run(self, text):
        raise NotImplementedError("Subclasses must implement run method")
```

- [ ] **Step 2: Commit BaseProcessor changes**

```bash
git add core/base_processor.py
git commit -m "refactor: enhance BaseProcessor with standardized workflow"
```

---

### Task 5: SNI & MTI Processors

**Files:**
- Create: `modules/sni/processor.py`
- Create: `modules/mti/processor.py`

- [ ] **Step 1: Implement SNIProcessor**

```python
# modules/sni/processor.py
from core.base_processor import BaseProcessor
from modules.sni.config import SYSTEM_PROMPT

class SNIProcessor(BaseProcessor):
    def __init__(self):
        super().__init__("SNI")

    async def run(self, text):
        return await self.run_analysis(text, SYSTEM_PROMPT)
```

- [ ] **Step 2: Implement MTIProcessor**

```python
# modules/mti/processor.py
from core.base_processor import BaseProcessor
from modules.mti.config import SYSTEM_PROMPT

class MTIProcessor(BaseProcessor):
    def __init__(self):
        super().__init__("MTI")

    async def run(self, text):
        return await self.run_analysis(text, SYSTEM_PROMPT)
```

- [ ] **Step 3: Commit processors**

```bash
git add modules/sni/processor.py modules/mti/processor.py
git commit -m "feat: implement SNI and MTI processors"
```
