"""Train and serialize the Stage-1 ONNX + LogisticRegression Gatekeeper (Option A1)."""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any

MBI_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(MBI_ROOT) not in sys.path:
    sys.path.insert(0, str(MBI_ROOT))

from mbi.adapters.analysis.gatekeeper import load_linear_artifact  # noqa: E402


def _load_from_jsonl(path: Path) -> tuple[list[str], list[int]]:
    texts: list[str] = []
    labels: list[int] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        meta = row["meta"]
        user_txt = row["messages"][1]["content"]
        raw = user_txt.split("\n", 1)[1] if user_txt.startswith("Message ID:") and "\n" in user_txt else user_txt
        disp = meta.get("disposition") or meta.get("gt_disposition")
        if not disp:
            raise KeyError("Row meta missing 'disposition' / 'gt_disposition'")
        texts.append(raw)
        labels.append(1 if str(disp) == "matched" else 0)
    return texts, labels


def _load_from_sqlite(db_path: Path) -> tuple[list[str], list[int]]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT r.raw_text, o.decision
        FROM raw_messages r
        JOIN observations o ON r.message_id = o.message_id
        WHERE r.raw_text IS NOT NULL AND LENGTH(TRIM(r.raw_text)) > 0
          AND o.decision != 'uncertain'
        ORDER BY r.message_id ASC
        """
    ).fetchall()
    conn.close()
    texts: list[str] = []
    labels: list[int] = []
    for r in rows:
        dec = str(r["decision"])
        if dec == "excluded":
            labels.append(0)
        elif dec in ("new_incident", "material_update", "duplicate", "duplicate_observation"):
            labels.append(1)
        else:
            continue
        texts.append(str(r["raw_text"]))
    return texts, labels


def _ensure_encoder_files(out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    onnx_out = out_dir / "e5_small_int8.onnx"
    tok_out = out_dir / "e5_tokenizer.json"
    if onnx_out.is_file() and tok_out.is_file():
        return onnx_out, tok_out

    from huggingface_hub import hf_hub_download
    from onnxruntime.quantization import QuantType, quantize_dynamic

    tok_src = Path(hf_hub_download("intfloat/multilingual-e5-small", "onnx/tokenizer.json"))
    shutil.copy2(tok_src, tok_out)
    fp32_src = Path(hf_hub_download("intfloat/multilingual-e5-small", "onnx/model.onnx"))
    quantize_dynamic(
        model_input=str(fp32_src),
        model_output=str(onnx_out),
        weight_type=QuantType.QInt8,
        op_types_to_quantize=["MatMul", "Gemm"],
    )
    return onnx_out, tok_out


def main() -> None:
    p = argparse.ArgumentParser(description="Train Stage-1 A1 Gatekeeper (e5-small ONNX + LogReg pure JSON)")
    p.add_argument("--profile", default="mti", help="Profile under config/profiles & data/<profile>")
    p.add_argument("--input-jsonl", default="", help="Optional training JSONL path instead of state.sqlite")
    p.add_argument("--out-dir", default=str(MBI_ROOT / "models" / "gatekeeper"))
    p.add_argument(
        "--out-name",
        default="",
        help="Optional output JSON filename inside --out-dir (default: <profile>_a1_classifier.json).",
    )
    p.add_argument("--min-recall", type=float, default=0.99, help="Target OOF positive recall for threshold selection")
    p.add_argument("--threads", type=int, default=4)
    args = p.parse_args()

    import numpy as np
    import onnxruntime as ort
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score
    from sklearn.model_selection import StratifiedKFold
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from tokenizers import Tokenizer

    out_dir = Path(args.out_dir)
    onnx_path, tok_path = _ensure_encoder_files(out_dir)
    if args.input_jsonl:
        texts, labels = _load_from_jsonl(Path(args.input_jsonl))
    else:
        texts, labels = _load_from_sqlite(MBI_ROOT / "data" / args.profile / "state.sqlite")
    y = np.array(labels, dtype=np.int64)

    tok = Tokenizer.from_file(str(tok_path))
    tok.enable_truncation(max_length=512)
    tok.enable_padding(pad_id=1, pad_token="<pad>")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = max(1, args.threads)
    sess = ort.InferenceSession(str(onnx_path), sess_options=opts, providers=["CPUExecutionProvider"])
    in_names = {i.name for i in sess.get_inputs()}

    embs = []
    for start in range(0, len(texts), 32):
        batch = [f"query: {t}" for t in texts[start : start + 32]]
        encs = tok.encode_batch(batch)
        ids = np.array([e.ids for e in encs], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encs], dtype=np.int64)
        feed: dict[str, Any] = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in in_names:
            feed["token_type_ids"] = np.zeros_like(ids, dtype=np.int64)
        last_hidden = sess.run(None, feed)[0]
        m = mask[:, :, None].astype(np.float32)
        pooled = (last_hidden * m).sum(axis=1) / np.clip(m.sum(axis=1), 1e-9, None)
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        embs.append((pooled / np.clip(norms, 1e-12, None)).astype(np.float32))
    X = np.vstack(embs)

    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    best_c, best_auc, best_oof = 1.0, -1.0, np.zeros(len(y), dtype=np.float64)
    for c in (0.1, 0.25, 1.0, 4.0):
        oof = np.zeros(len(y), dtype=np.float64)
        for tr_i, va_i in skf.split(X, y):
            pipe = make_pipeline(StandardScaler(), LogisticRegression(C=c, max_iter=2000, random_state=42))
            pipe.fit(X[tr_i], y[tr_i])
            oof[va_i] = pipe.predict_proba(X[va_i])[:, 1]
        auc = float(roc_auc_score(y, oof))
        if auc > best_auc:
            best_auc, best_c, best_oof = auc, c, oof

    pos_probs = sorted(float(p) for label, p in zip(y, best_oof) if label == 1)
    max_fn = int(len(pos_probs) * max(0.0, 1.0 - args.min_recall))
    threshold = max(0.0, round(pos_probs[min(len(pos_probs) - 1, max_fn)] - 1e-6, 6))

    scaler = StandardScaler().fit(X)
    clf = LogisticRegression(C=best_c, max_iter=2000, random_state=42).fit(scaler.transform(X), y)

    artifact = {
        "model_id": "intfloat/multilingual-e5-small",
        "query_prefix": "query: ",
        "max_length": 512,
        "best_c": best_c,
        "oof_roc_auc": round(best_auc, 4),
        "threshold": threshold,
        "train_samples": len(y),
        "train_positive": int(y.sum()),
        "scaler_mean": [round(float(v), 8) for v in scaler.mean_.tolist()],
        "scaler_scale": [round(float(v), 8) for v in scaler.scale_.tolist()],
        "coef": [round(float(v), 8) for v in clf.coef_[0].tolist()],
        "intercept": round(float(clf.intercept_[0]), 8),
    }
    filename = args.out_name or f"{args.profile.replace('-', '_')}_a1_classifier.json"
    cls_path = out_dir / filename
    cls_path.write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    load_linear_artifact(cls_path)
    print(
        f"Saved A1 gatekeeper -> {cls_path} | samples={len(y)} (pos={int(y.sum())}) | "
        f"best_C={best_c} oof_auc={best_auc:.4f} threshold={threshold}"
    )


if __name__ == "__main__":
    main()
