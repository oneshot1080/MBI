# Hỗ trợ Local Model Fine-Tuned riêng cho MBI (v2 — 4 Core Rules + Tags)

Nhánh/tính năng này cho phép chạy mô hình ngôn ngữ local đã được **fine-tune chuyên biệt cho MBI** (`Qwen3.5-2B Q4_K_M`, `1.32 GB` VRAM) trên phần cứng phổ thông như Intel Arc A370M 4GB VRAM, mà vẫn giữ nguyên đường dẫn dự phòng Cloud cho `synthesize` và failover.

## Kiến trúc hoạt động

1. **Hybrid Compact Prompt (`extract_local_ft.md` + `{{ hybrid_rules }}`):**
   - Nén prompt hệ thống còn ~700–1.000 token (giữ danh sách 4 Core Rules động từ `rules.toml`, lược bỏ danh mục dài và block JSON Schema thô), kết hợp định dạng user turn gọn `Message ID: <id>\n<raw_text>`.
2. **Sparse Early-Exit JSON v2 Codec (`mbi/adapters/analysis/sparse_codec.py`):**
   - Tin bị loại trừ (`"d": "E"`) dừng ngay ở `{"a":[{"id":...,"d":"E"}]}` (~17 tokens).
   - Tin đạt chuẩn (`"d": "M"`) chỉ xuất các trường có dữ liệu: `r` (rules), `g` (tags), `s` (summary), `c` (CVEs/identifiers), `p` (vendors/products), `m` (malware), `t` (actors), `v` (victims), `rc` (release_cycle), `adv` (advisory_id), sau đó MBI mở rộng về chuẩn `extraction.schema.json` kèm `identity_by_rule` dạng `dict[rule_id, dict]`.
3. **Parallel Auto-Split (`max_messages_per_request = 1`, `max_concurrency = 2`):**
   - Tách từng chunk thành các request đơn tin gửi song song tới `llama-server` (`-np 2 -kvu`, tắt CPU JSON grammar ở `temperature = 0.0`), đạt ~36 tin/phút trên Arc A370M.
   - Giới hạn `stages = ["extract"]` để `synthesize` và failover khi local tắt/lỗi tự động đi qua Cloud API.
4. **Stage-1 Gatekeeper ONNX A1 tùy chọn (`[gatekeeper]` trong `models.toml`):**
   - Dùng `intfloat/multilingual-e5-small` ONNX INT8 + `LogisticRegression` pure-JSON (~20 ms/tin trên CPU, `0` VRAM) + Hard-pass regex (`CVE-2025..2029`, `KEV`, `0-day`, `ransomware`, `vietnam`, `banking`, `swift`) để chặn trước tin `excluded` rõ ràng (fail-open hoàn toàn nếu thiếu file model).
   - Hiệu quả đo trên mẫu vận hành 511 tin (2026-11, threshold `0.045415`): bắt 125/252 tin `excluded` (~50 %), giảm ~25 % số tin và ~25 % bytes gửi LLM; 158 tin bypass qua hard-pass.
   - Rà độ lệch giữa artifact đã commit và dữ liệu hiện tại (read-only, exit code 1 nếu cần train lại):
     ```bash
     python tools/finetune/eval/check_gatekeeper_drift.py --profile mti
     ```

## Bố cục thư mục

| Thư mục | Nội dung |
|---|---|
| `data/` | Xuất dataset & nhãn: `export_dataset.py` (từ `state.sqlite`), `export_x_gold.py` (từ gold labels JSON), `x_gold_label.py`, `check_ft_dataset.py` |
| `train/` | `train_unsloth_qwen35.py` (LoRA SFT), `train_gatekeeper.py` (e5-small + LogReg) |
| `eval/` | `eval_local_ft.py` (gate 8 metric), `check_gatekeeper_drift.py`, `benchmark_x_mti.py` |
| `serve/` | `smoke_local_serve.py` (kiểm parity prompt train↔serve), `run_local_server.sh` (wrapper compose `local-llm`) |
| `colab/` | `_colab_bootstrap.py`, `preflight_colab.py`, `run_colab_x_mti.sh` |

Hai script xuất dataset phục vụ hai nguồn khác nhau và **không thay thế nhau**:
`export_dataset.py` đọc `state.sqlite` của profile đang chạy; `export_x_gold.py` đọc bộ gold
labels đã adjudicate trong `data/x-mti-news/work/gold_labeling/`.

## Quy trình re-train & triển khai nhanh

1. **Xuất dataset Sparse v2 từ DB vận hành hiện tại (`state.sqlite`):**
   ```bash
   python tools/finetune/data/export_dataset.py --profile mti --out-dir data/finetune
   ```
2. **Train lại bộ lọc Stage-1 Gatekeeper A1 trực tiếp trên CPU (~5 giây):**
   ```bash
   python tools/finetune/train/train_gatekeeper.py --profile mti --out-dir models/gatekeeper
   ```
3. **Train LoRA bằng `uv` + Unsloth (ví dụ trên Colab T4) và xuất `Q4_K_M` GGUF:**
   ```bash
   python tools/finetune/train/train_unsloth_qwen35.py \
     --model_id unsloth/Qwen3.5-2B \
     --out_name qwen35-2b-mbi-v2-ft \
     --train_file data/finetune/train.jsonl
   ```
4. **Bật server local qua compose service `local-llm`** (định nghĩa `llama-server` nằm duy nhất trong `docker-compose.yml`; model lấy từ `LOCAL_LLM_MODEL_FILE` trong `.env`), rồi copy `config/models.local-ft.example.toml` thành `config/models.toml` (hoặc `config/profiles/mti/models.toml`):
   ```bash
   tools/finetune/serve/run_local_server.sh start   # stop | logs
   ```

## Đánh giá model local trước khi bật `enabled = true`

`eval_local_ft.py` chấm một `llama-server` (hoặc file responses đã lưu) trên `test.jsonl` và
**tự fail (exit 1)** nếu model không đạt ngưỡng, để quyết định "2B đã đủ chưa" bằng số liệu:

```bash
# 1) Bật llama-server với GGUF vừa train (đặt LOCAL_LLM_MODEL_FILE trong .env)
tools/finetune/serve/run_local_server.sh start

# 2) Chấm trên tập test (301 mẫu, 293 cụm tách biệt hoàn toàn với train)
python tools/finetune/eval/eval_local_ft.py \
  --base-url http://127.0.0.1:18080/v1 \
  --out data/x-mti-news/work/gold_labeling/eval_local_ft_report.json
```

- Metric + ngưỡng mặc định: `schema_valid_rate ≥ 0,99`, `disp_f1 ≥ 0,90`, `rule_acc ≥ 0,85`,
  `cve_recall ≥ 0,95`, `cve_precision ≥ 0,95`, `vuln_source_cve_recall ≥ 0,95`,
  `summary_ok_rate ≥ 0,90`, `msgs_per_min ≥ 30` (đổi bằng `--min-<metric>`; `--no-gate` để chỉ báo cáo).
- `--responses-file` để chấm lại output đã lưu mà không cần server (bỏ qua gate throughput).
- `--save-responses PATH` ghi lại output thô của model (JSONL `{message_id, response}`) để lần sau
  chấm lại bằng `--responses-file` khi nhãn gold thay đổi, không cần chạy lại GPU.
- Chuẩn tự kiểm: nhãn gold của chính bộ test phải đạt **1,0 ở mọi gate** — nếu không, lỗi nằm ở
  thước đo chứ không phải ở model. Baseline đã lưu: `eval_gold_baseline.json`.
- Còn `entity_grounded_rate` chỉ để tham khảo (nhãn vendor/product được chuẩn hoá nên khớp
  chuỗi tuyệt đối sẽ báo sai).

### Xuất dataset và so sánh nhiều model trên cùng tập test

```bash
# Xuất lại train/test từ gold đã review (khoá cứng message_id của test.jsonl đang có,
# nên model mới luôn được chấm trên đúng 301 mẫu như các phiên bản trước)
python tools/finetune/data/export_x_gold.py

# Bảng so sánh nhiều run (report .json của eval, hoặc .jsonl responses đã lưu)
python tools/finetune/eval/benchmark_x_mti.py \
  --run mti_baseline=data/x-mti-news/work/gold_labeling/eval_baseline_mti_regold.json \
  --run xmti_v1=data/x-mti-news/work/gold_labeling/eval_xmti_v1_regold.json \
  --run xmti_v2=data/x-mti-news/work/gold_labeling/eval_xmti_v2.json
```

`export_x_gold.py` kiểm định 100% nhãn qua `expand_sparse_extraction` rồi mới ghi file, và assert
không lọt `dedup_cluster_id`/`tweet_id` giữa train và test. `benchmark_x_mti.py` in bảng markdown
kèm Δ so với run baseline (✅ cải thiện, ⚠️ kém đi) và ghi `benchmark_<ts>.json` + `BENCHMARK_<ts>.md`.

### Baseline đo được (2026-12-01, Arc A370M, container `local-llm`)

GGUF `qwen35-2b-mbi-v2-ft` (train trên kênh `mti`) chấm trên `x-mti-news/test.jsonl` (301 mẫu):

| Metric | Đo được | Ngưỡng |
|---|---|---|
| `schema_valid_rate` | 1,00 | ≥ 0,99 |
| `disp_f1` | 0,595 | ≥ 0,90 |
| `rule_acc` | 0,392 | ≥ 0,85 |
| `cve_recall` | 0,762 | ≥ 0,95 |
| `cve_precision` | 0,593 (7 CVE bịa) | ≥ 0,95 |
| `summary_ok_rate` | 0,457 | ≥ 0,90 |
| `msgs_per_min` | 52,0 (p50 1,32 s) | ≥ 30 |

Nghĩa là: JSON luôn hợp lệ và tốc độ dư sức, nhưng **chuyển kênh thì lệch nặng** — model dự đoán
`excluded` 196/301 trong khi gold chỉ 102, riêng `cyber-intrusion` gold bị đoán thành `E` **96/140**.
Đây là lý do phải fine-tune riêng cho `x-mti-news` thay vì dùng lại model của `mti`.
Chi tiết: `data/x-mti-news/work/gold_labeling/eval_baseline_mti_model.json`.

## Preflight bắt buộc trước khi train trên Colab

Ba bước, tất cả đều **fail-fast** để không đốt cả lượt train rồi mới phát hiện lỗi:

Đường **một lệnh** (khuyến nghị) — script tự tạo session, cài env, upload tools+dữ liệu, chạy
preflight + smoke, rồi (với `train`) chạy full train và tải GGUF + lock file về:

```bash
# kiểm tra hợp đồng dữ liệu offline trước (không cần GPU)
python tools/finetune/data/check_ft_dataset.py \
  --file data/x-mti-news/finetune/train.jsonl \
  --test-file data/x-mti-news/finetune/test.jsonl \
  --system-prompt data/x-mti-news/finetune/system_prompt.txt --max-seq-length 2560

bash tools/finetune/colab/run_colab_x_mti.sh preflight        # GPU T4, có smoke 50 dòng
bash tools/finetune/colab/run_colab_x_mti.sh train --gpu L4   # chạy thật + tải GGUF
```

Nếu muốn làm thủ công từng bước, nhớ: `colab exec` **không nhận code qua tham số**, chỉ chạy
được file (`-f`), và tham số truyền qua `--env KEY=VALUE` (lặp lại cho nhiều biến):

```bash
colab new -s mbi-x-ft --gpu T4
colab install -s mbi-x-ft -r tools/finetune/requirements-finetune.txt
colab upload -s mbi-x-ft data/x-mti-news/finetune/train_upload.jsonl /content/train.jsonl
tar czf /tmp/mbi_ft_tools.tar.gz tools/finetune/{check_ft_dataset,preflight_colab,train_unsloth_qwen35,_colab_bootstrap}.py
colab upload -s mbi-x-ft /tmp/mbi_ft_tools.tar.gz /content/mbi_ft_tools.tar.gz
colab exec -s mbi-x-ft --timeout 5400 -f tools/finetune/colab/_colab_bootstrap.py \
  --env MBI_MODE=preflight \
  --env MBI_SHA256=495fe82e7dffc7f1f2df433f25081c37dbf4b1bc9141a49ef0cf980803bed6d7
```

`check_ft_dataset.py` bắt: sai shape message, system prompt khác nhau giữa các dòng (mất
train/serve parity), JSON assistant không qua được `sparse_codec`, dòng `E` có `s`/`r`, dòng `M`
thiếu `s`, rule/tag lạ, **CVE trong `c` không có trong nguồn**, `message_id` trùng, rò rỉ
cụm/`tweet_id` giữa train–test, và số dòng vượt ngân sách token.

`preflight_colab.py` bắt: thiếu gói/GPU, sha256 lệch với file local, chat template không đặt câu
trả lời sau marker `<|im_start|>assistant`, độ dài token thật vượt `--max-seq-length`, và — với
`--smoke` — chạy thử 50 dòng hết đường **train → merge → export Q4_K_M**.

### Đo token thật ở local bằng `uv` (không cần torch/GPU)

`transformers` + `tokenizers` + `jinja2` là đủ để tải tokenizer và render chat template;
`torch` chỉ cần khi train. Dùng `uv` với một venv riêng để không đụng `.venv` của runtime:

```bash
# venv riêng chỉ để đo token (không có torch, ~vài chục MB)
uv venv .venv-tokenizer --python 3.14
uv pip install --python .venv-tokenizer/bin/python transformers tokenizers jinja2 jsonschema

PYTHONPATH=$PWD .venv-tokenizer/bin/python tools/finetune/data/check_ft_dataset.py \
  --file data/x-mti-news/finetune/train.jsonl \
  --test-file data/x-mti-news/finetune/test.jsonl \
  --system-prompt data/x-mti-news/finetune/system_prompt.txt \
  --tokenizer unsloth/Qwen3.5-2B --max-seq-length 2560
```

Hoặc cài thẳng vào `.venv` hiện có (lưu ý `uv sync` sau này có thể gỡ ra vì không nằm trong
`pyproject.toml`):

```bash
uv pip install --python .venv/bin/python transformers tokenizers jinja2
```

**Kết quả đo thật (Qwen3.5 tokenizer, `unsloth/Qwen3.5-2B`, 2026-12-01):**

| Split | Rows | Token p50 | p95 | max | Vượt 2.560 |
|---|---|---|---|---|---|
| train | 2.699 | 1.331 | 1.381 | 1.544 | 0 |
| test | 301 | 1.328 | 1.379 | 1.437 | 0 |

`--max_seq_length 2560` thừa ~40% headroom; 2.048 cũng đủ nhưng giữ 2.560 cho an toàn.
Template render đúng dạng `assistant\n thinking\n\n</think>\n\n{json}`, khớp marker mà
`train_unsloth_qwen35._detect_response_markers` dò.
