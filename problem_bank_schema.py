#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
problem_bank.json 스키마 정의 및 빈 entry 생성기.

이 모듈은 "구조화 DB"(problem_bank.json)의 형태를 한 곳에서 정의한다.
- crop 단계에서 만든 db.json(문제 이미지 metadata)을 입력으로 받아
- 아직 내용이 비어 있는(빈 OCR/텍스트) problem entry를 schema에 맞게 생성한다.

실제 OCR/Vision 결과 채우기는 이 모듈의 책임이 아니다.
vision provider가 나중에 여기서 만든 entry의 content/origin/tags 등을 채운다.
schema는 지금 비어 있어도 최종 확장 가능한 형태로 고정한다.
"""

from __future__ import annotations

import os


# ── 버전/타입 ────────────────────────────────────────────────────────────────
BANK_VERSION  = "0.4"
DATABASE_TYPE = "math_problem_bank"

# ── content.blocks 에서 허용하는 block type ─────────────────────────────────
BLOCK_TYPES = (
    "paragraph",
    "text",
    "inline_math",
    "display_math",
    "figure",
    "table",
    "unknown",
)

# ── paragraph role ──────────────────────────────────────────────────────────
PARAGRAPH_ROLES = (
    "source_label",
    "problem_stem",
    "condition",
    "choices",
    "note",
    "answer_blank",
    "unknown",
)

# ── 출처 변형 코드 ──────────────────────────────────────────────────────────
VARIANT_CODES = {
    "O": "원문항",
    "M": "변형",
    "R": "재구성",
    "S": "자체수록",
    "U": "unknown",
}

# ── origin_type ─────────────────────────────────────────────────────────────
ORIGIN_TYPES = (
    "self_contained",   # 자체수록 (출처 없음)
    "exam",             # 모의고사/학평 등 외부 시험 출처
    "unknown",
)


def new_bank(textbook: str = "") -> dict:
    """빈 problem_bank 최상위 구조를 만든다. created_at/updated_at은 호출자가 채운다."""
    return {
        "version":       BANK_VERSION,
        "database_type": DATABASE_TYPE,
        "textbook":      textbook,
        "created_at":    None,
        "updated_at":    None,
        "problems":      [],
    }


def _parse_book_index(metadata: dict) -> dict:
    """
    db.json entry로부터 book_index 블록을 만든다.

    - display_id : db.json의 "id" (예: "A53")
    - prefix     : "A"
    - number     : 53 (정수)
    - id / padded: 이미지 파일명 stem (예: "A053") — zero-padding 보존
    - sort_key   : "A_0053" (prefix + 4자리 zero-pad)
    """
    prefix     = metadata.get("prefix") or "".join(
        c for c in metadata.get("id", "") if c.isalpha()
    )
    display_id = metadata.get("id", "")

    # 문제 번호(정수) 추출: display_id에서 prefix 제거 후 숫자만
    num_str = display_id[len(prefix):] if display_id.startswith(prefix) else display_id
    num_digits = "".join(c for c in num_str if c.isdigit())
    number = int(num_digits) if num_digits else 0

    # zero-padding된 id: 이미지 파일명 stem 우선(예: images/A053.png → A053)
    image = metadata.get("image", "")
    if image:
        padded_id = os.path.splitext(os.path.basename(image))[0]
    else:
        padded_id = f"{prefix}{number:03d}"

    return {
        "prefix":     prefix,
        "number":     number,
        "display_id": display_id,
        "sort_key":   f"{prefix}_{number:04d}",
        "_padded_id": padded_id,   # 내부용 (entry의 top-level id로 사용)
    }


def make_empty_problem_entry(metadata: dict) -> dict:
    """
    db.json의 한 problem entry(metadata)를 받아, 아직 내용이 비어 있는
    problem_bank entry를 schema에 맞게 생성한다.

    metadata에서 사용하는 키:
        id, prefix, page, column, bbox, image, page_image
        (선택) original_pdf

    OCR/Vision 결과가 없으므로 content/tags/confidence 등은 비어 있다.
    출처는 기본적으로 '자체수록'(self_contained)으로 둔다 — 실제 출처 판정은
    나중에 Vision AI가 이미지를 읽을 때 origin 블록을 덮어쓴다.
    """
    bi        = _parse_book_index(metadata)
    padded_id = bi.pop("_padded_id")

    problem_image = metadata.get("image", "")
    page_image    = metadata.get("page_image", "")

    return {
        "id": padded_id,

        "book_index": bi,

        "origin": {
            "origin_type":      "self_contained",
            "raw_label":        "자체수록",
            "normalized_label": "자체수록",
            "standard_code":    f"SELF_{padded_id}",

            "grade":            None,
            "year":             None,
            "month":            None,
            "exam_type":        None,
            "original_number":  None,

            "is_variant":       False,
            "variant_code":     "S",
            "variant_label":    "자체수록",

            "score":            None,

            "is_self_contained": True,
            "origin_confidence": None,
        },

        "source_image": {
            "problem_image": problem_image,
            "page_image":    page_image,
            "page":          metadata.get("page"),
            "column":        metadata.get("column"),
            "bbox":          metadata.get("bbox"),
            "original_pdf":  metadata.get("original_pdf"),
        },

        "content": {
            "raw_ocr":    "",
            "plain_text": "",
            "latex_text": "",
            "blocks":     [],
        },

        "assets": {
            "original_problem_image": problem_image,
            "figures": [],
            "tables":  [],
        },

        "structure": {
            "question_type":    "unknown",
            "has_choices":      False,
            "has_figure":       False,
            "has_table":        False,
            "has_display_math": False,
            "requires_image":   False,
        },

        "ai_view": {
            "prompt_text":    "",
            "compact_text":   "",
            "requires_image": False,
            "image_for_ai":   None,
        },

        "render_view": {
            "word_render_mode":       "blocks",
            "html_render_mode":       "blocks_with_source_image",
            "include_source_label":   True,
            "include_score_badge":    True,
            "include_original_image": True,
            "preferred_choice_layout": "auto",
        },

        "tags": {
            "unit":       "",
            "subunit":    "",
            "concepts":   [],
            "skills":     [],
            "difficulty": None,
            "keywords":   [],
        },

        "quality": {
            "needs_review":  True,
            "review_status": "unreviewed",
            "warnings":      [],

            "confidence": {
                "ocr":    None,
                "text":   None,
                "math":   None,
                "layout": None,
                "origin": None,
                "score":  None,
            },

            "reviewed_at": None,
            "reviewer":    None,
        },

        "processing": {
            "crop_engine":     "anchor_based_segmenter",
            "ocr_engine":      None,
            "structure_engine": None,
            "created_at":      None,
            "updated_at":      None,
        },
    }
