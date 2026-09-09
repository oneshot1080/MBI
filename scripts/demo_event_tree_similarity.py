#!/usr/bin/env python3
"""Read-only spike: find incident cards that share a conservative event tree.

This does not modify SQLite or production configuration. It demonstrates
whether a profile-specific semantic event tree could consolidate existing
one-source incidents without relying on free-text symptom equality.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def _normalise(value: str) -> str:
    text = unicodedata.normalize("NFD", value.lower().replace("đ", "d"))
    text = "".join(char for char in text if unicodedata.category(char) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _text(features: dict[str, Any]) -> str:
    profile = features.get("profile_data", {})
    parts = [str(profile.get("service", "")), str(profile.get("symptom", ""))]
    parts.extend(str(value) for value in features.get("impact", ()))
    parts.extend(str(item.get("value", "")) for item in features.get("facts", ()) if isinstance(item, dict))
    return _normalise(" ".join(parts))


def _first_match(text: str, patterns: tuple[tuple[str, tuple[str, ...]], ...]) -> str:
    return next((name for name, words in patterns if any(word in text for word in words)), "unknown")


def _sni_tree(features: dict[str, Any]) -> tuple[str, ...] | None:
    profile = features.get("profile_data", {})
    service = _normalise(str(profile.get("service", "")))
    text = _text(features)
    outcome = _first_match(text, (
        ("crash", ("bi vang", "tu thoat", "crash", "thoat ung dung", "da thoat")),
        ("login-failure", ("khong dang nhap", "dang nhap loi", "loi dang nhap", "dang nhap i ach")),
        ("transfer-pending", ("chua nhan duoc", "lenh treo", "bi treo", "chuyen khoan khong toi")),
        ("unauthorised-charge", ("tu dong cai", "bi tru tien", "khong tham gia")),
        ("performance-degradation", ("bi lag", "chay cham", "tai cham", "cham")),
        ("unavailable", ("khong vao duoc", "mat ket noi", "khong tai duoc", "timeout")),
    ))
    operation = "network" if "mang he thong" in text else _first_match(text, (
        ("login", ("dang nhap", "mat khau", "van tay", "khuon mat", "xac thuc")),
        ("transfer", ("chuyen tien", "chuyen khoan", "nguoi thu huong", "giao dich")),
        ("payment", ("thanh toan", "qr", "the tin dung", "pos")),
        ("application", ("ung dung", "app", "mbbank")),
    ))
    if outcome == "crash":
        operation = "application"
    if not service or operation == "unknown" or outcome == "unknown":
        return None
    subject = "insurance" if "bao hiem" in text else "generic"
    return service, operation, outcome, subject


def _mti_tree(features: dict[str, Any]) -> tuple[str, ...] | None:
    identifiers = tuple(_normalise(str(value)) for value in features.get("identifiers", ()) if str(value).strip())
    products = tuple(_normalise(str(value)) for value in features.get("vendors_products", ()) if str(value).strip())
    malware = tuple(_normalise(str(value)) for value in features.get("malware", ()) if str(value).strip())
    text = _text(features)
    subject = identifiers[0] if identifiers else (products[0] if products else (malware[0] if malware else ""))
    event = _first_match(text, (
        ("vulnerability", ("cve", "lo hong", "vulnerability")),
        ("malware", ("malware", "botnet", "ransomware", "stealer")),
        ("advisory", ("advisory", "ban va", "patch", "patch tuesday")),
    ))
    impact = _first_match(text, (
        ("rce", ("rce", "arbitrary code", "thuc thi ma", "remote code")),
        ("privilege-escalation", ("leo thang dac quyen", "privilege escalation", "lpe")),
        ("active-exploitation", ("dang duoc khai thac", "exploited in the wild", "active exploitation")),
    ))
    if not subject or event == "unknown":
        return None
    return subject, event, impact


@dataclass(frozen=True)
class Observation:
    message_id: int
    incident_id: str | None
    rules: tuple[str, ...]
    tree: tuple[str, ...]
    summary: str


def _load(database: Path, profile: str) -> list[Observation]:
    tree_builder = _sni_tree if profile == "sni" else _mti_tree
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        rows = connection.execute(
            "SELECT message_id, incident_id, features_json FROM observations WHERE incident_id IS NOT NULL"
        ).fetchall()
    observations: list[Observation] = []
    for message_id, incident_id, raw in rows:
        features = json.loads(raw)
        tree = tree_builder(features)
        rules = tuple(sorted(str(value) for value in features.get("matched_rule_ids", ()) if str(value)))
        if tree is None or not rules:
            continue
        profile_data = features.get("profile_data", {})
        summary = str(profile_data.get("symptom", "")) or "; ".join(str(item) for item in features.get("impact", ()))
        observations.append(Observation(int(message_id), incident_id, rules, tree, summary))
    return observations


def _self_check() -> None:
    same_a = {"profile_data": {"service": "MB Bank App", "symptom": "Ứng dụng chậm và hay lỗi đăng nhập"}}
    same_b = {"profile_data": {"service": "MB Bank App", "symptom": "Đăng nhập ì ạch, ứng dụng bị lag"}}
    distinct = {"profile_data": {"service": "MB Bank App", "symptom": "Chuyển tiền bị treo"}}
    network_slow = {"profile_data": {"service": "MB Bank App", "symptom": "mạng hệ thống chậm"}}
    app_lag = {"profile_data": {"service": "MB Bank App", "symptom": "ứng dụng bị lag, không vào được app"}}
    crash = {"profile_data": {"service": "MBBank Mobile App", "symptom": "app vừa vào đã thoát và phải thử nhiều lần mới đăng nhập được"}}
    insurance_charge = {"profile_data": {"service": "MB Bank App", "symptom": "bị trừ tiền bảo hiểm dù không tham gia"}}
    unknown_charge = {"profile_data": {"service": "MB Bank App", "symptom": "app bị trừ tiền không rõ lý do"}}
    assert _sni_tree(same_a) == _sni_tree(same_b) == ("mb bank app", "login", "login-failure", "generic")
    assert _sni_tree(same_a) != _sni_tree(distinct)
    assert _sni_tree(network_slow) != _sni_tree(app_lag)
    assert _sni_tree(crash) == ("mbbank mobile app", "application", "crash", "generic")
    assert _sni_tree(insurance_charge) != _sni_tree(unknown_charge)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--profile", choices=("mti", "sni"), default="sni")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args()
    if args.self_check:
        _self_check()
        print("self-check: OK")
        return
    if args.database is None:
        parser.error("--database is required unless --self-check is used")

    grouped: dict[tuple[tuple[str, ...], tuple[str, str, str]], list[Observation]] = defaultdict(list)
    for item in _load(args.database, args.profile):
        grouped[(item.rules, item.tree)].append(item)
    candidates = [items for items in grouped.values() if len({item.incident_id for item in items}) > 1]
    candidates.sort(key=lambda items: (-len(items), items[0].tree, items[0].rules))

    print(f"profile={args.profile} candidate_groups={len(candidates)}")
    for index, items in enumerate(candidates[:args.limit], start=1):
        print(f"\n[{index}] rules={','.join(items[0].rules)} tree={' > '.join(items[0].tree)}")
        print(f"messages={len(items)} current_incidents={len({item.incident_id for item in items})}")
        for item in items:
            print(f"  #{item.message_id} {item.incident_id}: {item.summary[:140]}")


if __name__ == "__main__":
    main()
