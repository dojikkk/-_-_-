#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Vision provider adapter.

문제 이미지 1개 + crop metadata를 받아 구조화된 problem entry(dict)를 돌려주는
단일 진입점(structure_problem_image)을 제공한다.

현재는 mock provider만 구현되어 있다.
mock provider는 이미지를 실제로 읽지 않고, crop metadata만으로 schema에 맞는
'빈 entry'를 만든다. 실제 OCR/Vision API 연결은 2차 작업에서 여기에 붙인다.

provider를 추가하는 방법:
    1. 아래 _structure_with_<provider>(image_path, metadata) 함수를 구현한다.
    2. structure_problem_image의 분기에 elif를 추가한다.
    이때 반환값은 problem_bank_schema.make_empty_problem_entry가 만든 것과
    같은 형태여야 한다 — 빈 entry를 먼저 만든 뒤 content/origin/tags/quality를
    채워 넣는 방식을 권장한다.
"""

from __future__ import annotations

from problem_bank_schema import make_empty_problem_entry


def structure_problem_image(image_path: str, metadata: dict,
                            provider: str = "mock") -> dict:
    """
    문제 이미지 하나를 구조화된 problem entry로 변환한다.

    image_path : 문제 이미지의 실제 경로 (mock에서는 사용하지 않음)
    metadata   : db.json의 한 problem entry (id/prefix/page/column/bbox/image 등)
    provider   : "mock" | "anthropic" | "openai"
    """
    if provider == "mock":
        return make_empty_problem_entry(metadata)
    elif provider == "anthropic":
        raise NotImplementedError("Anthropic vision provider is not implemented yet.")
    elif provider == "openai":
        raise NotImplementedError("OpenAI vision provider is not implemented yet.")
    else:
        raise ValueError(f"Unknown provider: {provider}")
