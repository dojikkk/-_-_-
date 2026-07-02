#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
problem_bank.json → 시각적 검수용 HTML 생성기.

각 문제를 카드로 보여준다.
  왼쪽 : 원본 문제 이미지
  오른쪽: id / standard_code / score / plain_text / latex_text /
          ai_view.prompt_text / warnings / review_status

needs_review 가 true인 문제는 카드를 강조한다.

이미지 경로는 problem_bank.json에 저장된 상대경로(예: images/A053.png)를
그대로 쓰므로, HTML은 bank(=출력폴더)와 같은 폴더에 두는 것을 권장한다.

사용 예:
    python generate_problem_bank_review_html.py \
        --bank ./problem_db_output/problem_bank.json \
        --out  ./problem_db_output/problem_bank_review.html
"""

from __future__ import annotations

import argparse
import html
import json
import os
import sys


def _esc(v) -> str:
    """None/숫자/문자 무엇이든 안전하게 HTML 이스케이프한 문자열로."""
    if v is None:
        return ""
    return html.escape(str(v))


def _sort_key(p: dict):
    bi = p.get("book_index", {})
    return (bi.get("prefix", ""), bi.get("number", 0))


def _card(p: dict) -> str:
    bi      = p.get("book_index", {})
    origin  = p.get("origin", {})
    content = p.get("content", {})
    ai_view = p.get("ai_view", {})
    quality = p.get("quality", {})
    src     = p.get("source_image", {})

    pid           = _esc(p.get("id", bi.get("display_id", "")))
    standard_code = _esc(origin.get("standard_code"))
    score         = origin.get("score")
    score_str     = _esc(score) if score is not None else "—"
    plain_text    = _esc(content.get("plain_text"))
    latex_text    = _esc(content.get("latex_text"))
    prompt_text   = _esc(ai_view.get("prompt_text"))
    review_status = _esc(quality.get("review_status"))
    warnings      = quality.get("warnings") or []
    needs_review  = quality.get("needs_review")

    img_src = _esc(src.get("problem_image", p.get("assets", {})
                           .get("original_problem_image", "")))
    page    = src.get("page")
    column  = src.get("column")

    card_cls = "card needs-review" if needs_review else "card"
    review_badge = ('<span class="badge badge-review">검수 필요</span>'
                    if needs_review else
                    '<span class="badge badge-ok">검수됨</span>')

    warn_html = ""
    if warnings:
        items = "".join(f"<li>{_esc(w)}</li>" for w in warnings)
        warn_html = f'<div class="warnings"><strong>⚠ warnings</strong><ul>{items}</ul></div>'

    def field(label: str, value: str, mono: bool = False) -> str:
        cls = "val mono" if mono else "val"
        shown = value if value else '<span class="empty">(비어 있음)</span>'
        return (f'<div class="field"><div class="key">{label}</div>'
                f'<div class="{cls}">{shown}</div></div>')

    left = (
        f'<div class="img-wrap">'
        f'<img src="{img_src}" loading="lazy" alt="{pid}">'
        f'</div>'
    )

    right = (
        f'<div class="info">'
        f'<div class="head"><span class="pid">{pid}</span>{review_badge}</div>'
        f'<div class="sub">standard_code: <code>{standard_code}</code> · '
        f'score: {score_str} · review_status: {review_status} · '
        f'p{_esc(page)} / {_esc(column)}컬럼</div>'
        + field("plain_text", plain_text)
        + field("latex_text", latex_text, mono=True)
        + field("ai_view.prompt_text", prompt_text)
        + warn_html
        + '</div>'
    )

    return f'<div class="{card_cls}">{left}{right}</div>'


def generate_html(bank: dict) -> str:
    problems = sorted(bank.get("problems", []), key=_sort_key)
    textbook = _esc(bank.get("textbook", ""))
    version  = _esc(bank.get("version", ""))
    total    = len(problems)
    need     = sum(1 for p in problems if p.get("quality", {}).get("needs_review"))

    cards = "".join(_card(p) for p in problems)

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<title>구조화 DB 검수 — {textbook}</title>
<style>
  *, *::before, *::after {{ box-sizing: border-box; }}
  body {{ font-family: 'Noto Sans KR', sans-serif; background: #f7fafc;
          color: #2d3748; margin: 0; padding: 24px; }}
  h1 {{ font-size: 1.4rem; margin: 0 0 12px; }}
  .summary {{ background:#fff; border-radius:8px; padding:14px 18px;
              margin-bottom:20px; box-shadow:0 1px 3px rgba(0,0,0,.1);
              display:flex; flex-wrap:wrap; gap:20px; font-size:.9rem; }}
  .summary b {{ color:#2b6cb0; }}
  .card {{ display:flex; gap:16px; background:#fff; border-radius:8px;
           padding:14px; margin-bottom:14px; border:2px solid #e2e8f0;
           box-shadow:0 1px 3px rgba(0,0,0,.08); }}
  .card.needs-review {{ border-color:#f6ad55; background:#fffaf0; }}
  .img-wrap {{ flex:0 0 340px; max-width:340px; }}
  .img-wrap img {{ width:100%; display:block; border-radius:4px;
                   border:1px solid #edf2f7; }}
  .info {{ flex:1 1 auto; min-width:0; }}
  .head {{ display:flex; align-items:center; gap:10px; margin-bottom:4px; }}
  .pid {{ font-weight:700; font-size:1.1rem; }}
  .badge {{ font-size:.72rem; padding:2px 8px; border-radius:10px;
            font-weight:600; }}
  .badge-review {{ background:#feebc8; color:#c05621; }}
  .badge-ok {{ background:#c6f6d5; color:#276749; }}
  .sub {{ font-size:.78rem; color:#718096; margin-bottom:10px; }}
  .sub code {{ background:#edf2f7; padding:1px 5px; border-radius:3px; }}
  .field {{ margin-bottom:8px; }}
  .key {{ font-size:.72rem; color:#a0aec0; text-transform:uppercase;
          letter-spacing:.03em; margin-bottom:2px; }}
  .val {{ font-size:.9rem; white-space:pre-wrap; word-break:break-word; }}
  .val.mono {{ font-family:'Consolas', monospace; font-size:.82rem;
               background:#f7fafc; padding:6px 8px; border-radius:4px; }}
  .empty {{ color:#cbd5e0; font-style:italic; }}
  .warnings {{ margin-top:8px; background:#fff5f5; border:1px solid #fc8181;
               border-radius:6px; padding:8px 10px; font-size:.82rem;
               color:#c53030; }}
  .warnings ul {{ margin:4px 0 0; padding-left:18px; }}
</style>
</head>
<body>
<h1>구조화 DB 검수 뷰어 — {textbook}</h1>
<div class="summary">
  <div>version <b>{version}</b></div>
  <div>총 문제 <b>{total}</b>개</div>
  <div>검수 필요 <b>{need}</b>개</div>
</div>
{cards}
</body>
</html>"""


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="problem_bank.json → 검수용 HTML 생성")
    ap.add_argument("--bank", required=True, help="입력 problem_bank.json 경로")
    ap.add_argument("--out", required=True, help="출력 HTML 경로")
    args = ap.parse_args(argv)

    if not os.path.isfile(args.bank):
        print(f"[오류] problem_bank.json을 찾을 수 없습니다: {args.bank}",
              file=sys.stderr)
        return 1

    with open(args.bank, encoding="utf-8") as f:
        bank = json.load(f)

    html_str = generate_html(bank)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html_str)

    print(f"[generate_problem_bank_review_html] "
          f"{len(bank.get('problems', []))}개 문제 → {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
