#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
db.json(문제 이미지 crop metadata) → problem_bank.json(구조화 DB) 빌더.

각 문제에 대해 vision_structurer.structure_problem_image를 호출해 구조화 entry를
만들고, 이를 모아 problem_bank.json으로 저장한다.

현재 provider="mock"은 이미지를 읽지 않고 schema에 맞는 빈 entry만 생성한다.
crop 단계(problem_segmenter_gui.py)는 전혀 건드리지 않으며, db.json도 읽기만 한다.

사용 예:
    python build_problem_bank.py \
        --db ./problem_db_output/db.json \
        --out ./problem_db_output/problem_bank.json \
        --provider mock

    # A단원 53~120번만, 최대 10개
    python build_problem_bank.py --db ./out/db.json --out ./out/bank.json \
        --prefix A --start 53 --end 120 --limit 10
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import sys

from problem_bank_schema import new_bank
from vision_structurer import structure_problem_image


def _now_iso() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _problem_number(entry: dict) -> int:
    """db.json entry에서 문제 번호(정수)를 뽑는다. id='A53' → 53."""
    pfx = entry.get("prefix") or "".join(c for c in entry.get("id", "") if c.isalpha())
    disp = entry.get("id", "")
    tail = disp[len(pfx):] if disp.startswith(pfx) else disp
    digits = "".join(c for c in tail if c.isdigit())
    return int(digits) if digits else 0


def _filter_problems(problems: list, prefix, start, end, limit) -> list:
    """--prefix / --start / --end / --limit 옵션을 순서대로 적용."""
    out = []
    for p in problems:
        if prefix is not None and (p.get("prefix") or "") != prefix:
            continue
        num = _problem_number(p)
        if start is not None and num < start:
            continue
        if end is not None and num > end:
            continue
        out.append(p)
    if limit is not None:
        out = out[:limit]
    return out


def build(db_path: str, out_path: str, provider: str = "mock",
          prefix=None, start=None, end=None, limit=None) -> dict:
    """db.json을 읽어 problem_bank dict를 만들고 out_path에 저장, dict 반환."""
    if not os.path.isfile(db_path):
        raise FileNotFoundError(f"db.json을 찾을 수 없습니다: {db_path}")

    with open(db_path, encoding="utf-8") as f:
        db = json.load(f)

    problems = db.get("problems", [])
    selected = _filter_problems(problems, prefix, start, end, limit)

    db_dir = os.path.dirname(os.path.abspath(db_path))

    bank = new_bank(textbook=db.get("textbook", ""))
    now = _now_iso()
    bank["created_at"] = now
    bank["updated_at"] = now

    built = 0
    for meta in selected:
        # 이미지 실제 경로는 db.json 위치 기준 상대경로를 해석해서 넘긴다.
        rel_image  = meta.get("image", "")
        image_path = os.path.join(db_dir, rel_image) if rel_image else ""

        entry = structure_problem_image(image_path, meta, provider=provider)
        entry["processing"]["created_at"] = now
        entry["processing"]["updated_at"] = now
        entry["processing"]["structure_engine"] = f"{provider}_provider"
        bank["problems"].append(entry)
        built += 1

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(bank, f, ensure_ascii=False, indent=2)

    print(f"[build_problem_bank] provider={provider}  "
          f"db 문제 {len(problems)}개 중 {built}개 → {out_path}")
    return bank


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="db.json → problem_bank.json 구조화 DB 빌더")
    ap.add_argument("--db", required=True, help="입력 db.json 경로")
    ap.add_argument("--out", required=True, help="출력 problem_bank.json 경로")
    ap.add_argument("--provider", default="mock",
                    choices=["mock", "anthropic", "openai"],
                    help="구조화 provider (기본 mock)")
    ap.add_argument("--prefix", default=None, help="이 prefix 단원만 처리 (예: A)")
    ap.add_argument("--start", type=int, default=None, help="시작 문제 번호(포함)")
    ap.add_argument("--end", type=int, default=None, help="끝 문제 번호(포함)")
    ap.add_argument("--limit", type=int, default=None, help="최대 처리 개수")
    args = ap.parse_args(argv)

    try:
        build(args.db, args.out, provider=args.provider,
              prefix=args.prefix, start=args.start, end=args.end,
              limit=args.limit)
    except NotImplementedError as e:
        print(f"[오류] provider가 아직 구현되지 않았습니다: {e}", file=sys.stderr)
        return 2
    except (FileNotFoundError, ValueError) as e:
        print(f"[오류] {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
