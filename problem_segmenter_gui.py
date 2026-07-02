#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
자이스토리 문제 분할 캡처 — GUI 베타 버전
tkinter 기반 Windows GUI
"""

import glob
import json
import os
import shutil
import subprocess
import tempfile
import threading
import traceback

import cv2
import numpy as np
import pytesseract

import tkinter as tk
from tkinter import filedialog, messagebox, ttk


# px, 200DPI 기준 (다른 dpi는 자동 비례) — 고정값, GUI에서 변경 불가
TOP_PADDING             = 8
BOTTOM_CUT_BEFORE_NEXT  = 70
LAST_PROBLEM_EXTRA_CUT  = 150

# ── adaptive bottom cut: 비정상적으로 긴 crop에서만 흰 공백 band를 찾아 y1을 줄인다.
# 색상 판정은 쓰지 않는다 (grayscale 밝기만 사용). 못 찾으면 원본 bbox를 그대로 둔다 (fail-safe).
# px, 200DPI 기준 — 다른 dpi는 scale = dpi / 200.0 로 비례 조정.
LONG_ABS_HEIGHT_200DPI      = 500     # crop 높이가 이 값을 넘으면 suspicious 후보
LONG_RATIO                  = 1.7     # 또는 같은 컬럼 median 높이의 이 배율을 넘으면 suspicious 후보
MIN_CONTENT_HEIGHT_200DPI   = 150     # anchor 아래 이 높이 이전에서는 band를 찾지 않음 (문제 본문 보호)
MIN_BLANK_HEIGHT_200DPI     = 45      # 이만큼 연속으로 비어 있어야 '흰 공백 band'로 인정
NON_WHITE_RATIO_THRESHOLD   = 0.008   # 한 행에서 이 비율보다 non-white 픽셀이 적으면 '빈 행'으로 간주


def imwrite_unicode(path: str, img: np.ndarray, params: list | None = None) -> bool:
    """cv2.imwrite는 Windows에서 경로에 한글 등이 섞이면 조용히 실패한다.
    imencode + 파이썬 파일 쓰기로 우회."""
    ext = os.path.splitext(path)[1]
    ok, buf = cv2.imencode(ext, img, params or [])
    if not ok:
        return False
    buf.tofile(path)
    return True


def imread_unicode(path: str) -> np.ndarray | None:
    """cv2.imread의 한글 경로 문제를 np.fromfile + imdecode로 우회."""
    if not os.path.isfile(path):
        return None
    data = np.fromfile(path, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


# ═══════════════════════════════════════════════════════════════════════════════
#  외부 도구 탐색 및 의존성 검사
# ═══════════════════════════════════════════════════════════════════════════════

_POPPLER_CANDIDATES = [
    r"C:\poppler\Library\bin\pdftoppm.exe",
    r"C:\Program Files\poppler\bin\pdftoppm.exe",
    r"C:\poppler\bin\pdftoppm.exe",
    r"C:\tools\poppler\bin\pdftoppm.exe",
    r"C:\Program Files (x86)\poppler\bin\pdftoppm.exe",
]

_TESSERACT_CANDIDATES = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    r"C:\Tesseract-OCR\tesseract.exe",
]

_POPPLER_HELP = """\
Poppler(pdftoppm.exe)를 찾을 수 없습니다.

이 프로그램은 PDF를 이미지로 변환하기 위해 Poppler가 필요합니다.

해결 방법:
  1. https://github.com/oschwartz10612/poppler-windows/releases
     에서 최신 릴리즈 zip을 다운로드합니다.
  2. 압축을 풀어 bin 폴더 안에 pdftoppm.exe가 있는지 확인합니다.
  3. 권장 설치 위치:
       C:\\poppler\\bin\\pdftoppm.exe
  4. 또는 아래 GUI의 "Poppler 경로" 칸에 pdftoppm.exe 전체 경로를 입력하세요.
"""

_TESSERACT_HELP = """\
Tesseract OCR를 찾을 수 없습니다.

Tesseract는 문제번호 OCR 검수에만 사용됩니다.
없어도 문제 추출 자체는 가능합니다.

설치 방법:
  https://github.com/UB-Mannheim/tesseract/wiki
  설치 시 English 언어 데이터를 선택하세요.
  기본 경로: C:\\Program Files\\Tesseract-OCR\\tesseract.exe
"""


def find_pdftoppm(custom: str = "") -> str | None:
    """pdftoppm 실행 파일 경로를 탐색. 없으면 None."""
    if custom and os.path.isfile(custom):
        return custom
    for path in _POPPLER_CANDIDATES:
        if os.path.isfile(path):
            return path
    found = shutil.which("pdftoppm")
    if found:
        return found
    return None


def find_tesseract(custom: str = "") -> str | None:
    """tesseract 실행 파일 경로를 탐색. 없으면 None."""
    if custom and os.path.isfile(custom):
        return custom
    for path in _TESSERACT_CANDIDATES:
        if os.path.isfile(path):
            return path
    found = shutil.which("tesseract")
    if found:
        return found
    return None


def check_external_dependencies(
    poppler_custom: str = "",
    tess_custom: str = "",
) -> dict:
    """
    Returns dict:
      ok           – False이면 실행 불가 (Poppler 없음)
      pdftoppm_cmd – 사용할 pdftoppm 경로 (str)
      tess_path    – 사용할 tesseract 경로 또는 None
      tess_ok      – Tesseract 사용 가능 여부
      errors       – 치명적 오류 메시지 list
      warnings     – 비치명적 경고 메시지 list
    """
    result = {
        "ok": True,
        "pdftoppm_cmd": "",
        "tess_path": None,
        "tess_ok": False,
        "errors": [],
        "warnings": [],
    }

    pdftoppm = find_pdftoppm(poppler_custom)
    if pdftoppm:
        result["pdftoppm_cmd"] = pdftoppm
    else:
        result["ok"] = False
        result["errors"].append(_POPPLER_HELP)

    tess = find_tesseract(tess_custom)
    if tess:
        result["tess_path"] = tess
        result["tess_ok"] = True
    else:
        result["warnings"].append(_TESSERACT_HELP)

    return result


# ═══════════════════════════════════════════════════════════════════════════════
#  핵심 처리 함수들
# ═══════════════════════════════════════════════════════════════════════════════

def render_page(pdf: str, page: int, dpi: int, tmpdir: str,
                pdftoppm_cmd: str) -> str:
    out = os.path.join(tmpdir, f"p{page}")
    try:
        subprocess.run(
            [pdftoppm_cmd, "-png", "-r", str(dpi),
             "-f", str(page), "-l", str(page), pdf, out],
            check=True,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        raise RuntimeError(
            f"pdftoppm를 실행할 수 없습니다.\n경로: {pdftoppm_cmd}\n\n{_POPPLER_HELP}"
        )
    except subprocess.CalledProcessError as e:
        stderr_info = e.stderr.strip() if e.stderr else "(stderr 없음)"
        raise RuntimeError(
            f"pdftoppm 오류 (page {page}, 종료코드 {e.returncode})\n"
            f"stderr: {stderr_info}"
        )

    files = glob.glob(out + "*.png")
    if not files:
        raise RuntimeError(
            f"page {page} 렌더링 실패: PNG 파일이 생성되지 않았습니다.\n"
            f"PDF 경로: {pdf}"
        )
    return files[0]


def find_anchors(img: np.ndarray, cfg: dict) -> list:
    """매젠타 단원글자 블롭을 탐지하고 가짜 뱃지를 제거해 반환."""
    W = img.shape[1]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, tuple(cfg["hsv_lo"]), tuple(cfg["hsv_hi"]))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (8, 8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)

    cands = []
    for i in range(1, n):
        x, y, w, h, a = (int(v) for v in stats[i])
        if y < cfg["top_ignore"]:
            continue
        if not (cfg["h_min"] <= h <= cfg["h_max"]):
            continue
        if not (cfg["w_min"] <= w <= cfg["w_max"]):
            continue
        if a < cfg["area_min"]:
            continue
        if a / (w * h) >= cfg["fill_max"]:
            continue
        cands.append({"x": x, "y": y, "w": w, "h": h})

    gutter = W // 2
    kept = []
    for lo, hi in ((0, gutter), (gutter, W)):
        col = [c for c in cands if lo <= c["x"] < hi]
        if not col:
            continue
        left_edge = min(c["x"] for c in col)
        kept += [c for c in col if c["x"] <= left_edge + cfg["left_tol"]]
    return kept


def order_anchors(anchors: list, W: int) -> list:
    """왼쪽 컬럼(위→아래) → 오른쪽 컬럼(위→아래) 정렬."""
    gutter = W // 2
    for a in anchors:
        a["col"] = "L" if a["x"] < gutter else "R"
    return sorted(anchors, key=lambda a: (0 if a["col"] == "L" else 1, a["y"]))


def ocr_number(img: np.ndarray, a: dict, tess_path: str | None) -> int | None:
    """헤더 오른쪽 숫자 OCR — 검수용. Tesseract 없으면 None 반환."""
    if not tess_path:
        return None
    pytesseract.pytesseract.tesseract_cmd = tess_path
    H, W = img.shape[:2]
    x0 = a["x"] + a["w"] - 2
    x1 = min(W, a["x"] + a["w"] + 95)
    y0 = max(0, a["y"] - 4)
    y1 = min(H, a["y"] + a["h"] + 4)
    roi = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    roi = cv2.resize(roi, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    roi = cv2.threshold(roi, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    try:
        txt = pytesseract.image_to_string(
            roi, lang="eng",
            config="--psm 7 -c tessedit_char_whitelist=0123456789",
        )
    except Exception:
        return None
    digits = "".join(c for c in txt if c.isdigit())
    return int(digits) if digits else None


def crop_boxes(ordered: list, img: np.ndarray, cfg: dict) -> None:
    """각 앵커에 bbox와 is_last_in_column을 in-place로 추가."""
    H, W = img.shape[:2]
    gutter = W // 2
    Ls = [a for a in ordered if a["col"] == "L"]
    Rs = [a for a in ordered if a["col"] == "R"]

    # L/R 크롭 여백 미세조정 (px, 200dpi 기준 · 다른 dpi는 자동 비례)
    L_RIGHT_TRIM   = 15   # L 추출본: 오른쪽(가운데 쪽)을 이만큼 더 깎아냄
    L_LEFT_MARGIN  = 15   # L 추출본: 왼쪽 여백을 이만큼 늘림
    R_LEFT_TRIM    = 15   # R 추출본: 왼쪽(가운데 쪽)을 이만큼 더 깎아냄
    R_RIGHT_MARGIN = 15   # R 추출본: 오른쪽 여백을 이만큼 늘림
    scale = cfg["edge"] / 120.0

    left_x0 = max(cfg["edge"], (min(a["x"] for a in Ls) - 55)) if Ls else cfg["edge"]
    right_x1 = min(W - cfg["edge"], W - left_x0)
    ranges = {
        "L": (max(0, left_x0 - int(L_LEFT_MARGIN * scale)),
              gutter - 12 - int(L_RIGHT_TRIM * scale)),
        "R": (gutter + 12 + int(R_LEFT_TRIM * scale),
              min(W, right_x1 + int(R_RIGHT_MARGIN * scale))),
    }

    min_h = cfg.get("min_crop_height", int(80 * (cfg["foot"] / 110)))

    for colname, lst in (("L", Ls), ("R", Rs)):
        x0, x1 = ranges[colname]
        for j, a in enumerate(lst):
            is_last = j + 1 >= len(lst)
            y0 = max(0, a["y"] - cfg["top_padding"])
            if not is_last:
                y1 = lst[j + 1]["y"] - cfg["bottom_cut_before_next"]
            else:
                y1 = H - cfg["foot"] - cfg["last_problem_extra_cut"]
            y1 = max(y0 + min_h, y1)
            a["bbox"] = [int(x0), int(y0), int(x1), int(y1)]
            a["is_last_in_column"] = is_last


def _find_blank_band_y(img: np.ndarray, x0: int, x1: int, y0: int, y1: int,
                       min_content_height: int, min_blank_height: int,
                       non_white_ratio_threshold: float) -> int | None:
    """
    [y0:y1, x0:x1] 영역을 위에서 아래로 스캔해 min_content_height 이후
    최초로 등장하는, 충분히 긴 '흰 공백 band'의 시작 y좌표(절대좌표)를 반환.
    색상은 보지 않고 grayscale 밝기(non-white 픽셀 비율)만 사용한다.
    조건을 만족하는 band가 없으면 None.
    """
    region = img[y0:y1, x0:x1]
    h = region.shape[0]
    if h <= min_content_height or region.size == 0:
        return None

    gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
    non_white_ratio = (gray < 245).mean(axis=1)
    is_blank_row = non_white_ratio < non_white_ratio_threshold

    run_start = None
    for i in range(min_content_height, h):
        if is_blank_row[i]:
            if run_start is None:
                run_start = i
            if i - run_start + 1 >= min_blank_height:
                return y0 + run_start
        else:
            run_start = None
    return None


def compute_run_column_medians(all_anchors: list) -> dict:
    """
    이번 실행(run) 전체(모든 페이지)에 걸친 컬럼(L/R)별 crop 높이 median을 계산한다.
    페이지 하나, 컬럼 하나 안에는 문제가 2~3개뿐인 경우가 많아 그 지역 median은
    이상치(긴 crop) 자신에 의해 쉽게 오염된다 — 표본을 run 전체로 넓혀 이를 방지한다.
    """
    heights: dict[str, list] = {"L": [], "R": []}
    for a in all_anchors:
        y0, y1 = a["bbox"][1], a["bbox"][3]
        heights[a["col"]].append(y1 - y0)
    return {col: float(np.median(hs)) for col, hs in heights.items() if hs}


def apply_adaptive_bottom_cut_to_crop(a: dict, crop: np.ndarray, cfg: dict,
                                      median_height: float) -> np.ndarray:
    """
    이미 추출된 단일 문제 crop에 대해, 비정상적으로 길 때만 내부의 긴 흰 공백 band를
    찾아 crop과 bbox의 y1을 함께 줄인다.
    - 모든 문제에 적용하지 않는다 (suspicious한 것만).
    - 마지막 문제 전용이 아니다 (컬럼 내 어떤 위치든 대상이 될 수 있다).
    - band를 못 찾으면 원본 crop을 그대로 반환한다 (fail-safe = 안 자르기).
    a["adaptive_cut_applied"](bool)을 in-place로 설정한다.
    """
    crop_height = crop.shape[0]
    suspicious_threshold = max(cfg["long_abs_height"], median_height * cfg["long_ratio"])

    a["adaptive_cut_applied"] = False
    if crop_height <= suspicious_threshold:
        return crop

    band_y = _find_blank_band_y(
        crop, 0, crop.shape[1], 0, crop_height,
        min_content_height=cfg["min_content_height"],
        min_blank_height=cfg["min_blank_height"],
        non_white_ratio_threshold=cfg["non_white_ratio_threshold"],
    )
    if band_y is None:
        return crop

    a["bbox"][3] = a["bbox"][1] + band_y
    a["adaptive_cut_applied"] = True
    return crop[:band_y, :]


def trim_whitespace(img_crop: np.ndarray, padding: int = 20,
                    threshold: int = 245) -> np.ndarray:
    """약한 흰 여백 제거. padding px 만큼 안전 여유를 남긴다."""
    gray = cv2.cvtColor(img_crop, cv2.COLOR_BGR2GRAY)
    mask = gray < threshold
    rows = np.any(mask, axis=1)
    cols = np.any(mask, axis=0)
    if not rows.any() or not cols.any():
        return img_crop
    rmin, rmax = np.where(rows)[0][[0, -1]]
    cmin, cmax = np.where(cols)[0][[0, -1]]
    H, W = img_crop.shape[:2]
    return img_crop[
        max(0, rmin - padding): min(H, rmax + padding + 1),
        max(0, cmin - padding): min(W, cmax + padding + 1),
    ]


def _problem_sort_key(p: dict):
    """prefix 알파벳순 → 같은 prefix 안에서 문제번호 오름차순."""
    pfx = p.get("prefix", p["id"][:1])
    num_str = p["id"][len(pfx):]
    num = int(num_str) if num_str.isdigit() else 0
    return (pfx, num)


def generate_review_html(db: dict, out_dir: str) -> str:
    """누적 DB 전체를 기준으로 review.html 생성. prefix별 섹션으로 구성."""
    problems = sorted(db.get("problems", []), key=_problem_sort_key)
    textbook = db.get("textbook", "")
    total    = db.get("total_count", len(problems))

    # prefix별로 그룹화
    groups: dict[str, list] = {}
    for p in problems:
        pfx = p.get("prefix", p["id"][:1])
        groups.setdefault(pfx, []).append(p)

    sections = []
    for pfx in sorted(groups.keys()):
        cards = []
        for p in groups[pfx]:
            border = "3px solid #e53e3e" if p.get("ocr_mismatch") else "2px solid #e2e8f0"
            badge  = " <span style='color:#e53e3e'>⚠ OCR불일치</span>" if p.get("ocr_mismatch") else ""
            last_badge = " <span style='color:#805ad5'>★마지막</span>" if p.get("is_last_in_column") else ""
            adaptive_badge = " <span style='color:#2f855a'>✂자동컷</span>" if p.get("adaptive_cut_applied") else ""
            cards.append(
                f'<div class="card" style="border:{border}">'
                f'<p class="label">{p["id"]}{badge}{last_badge}{adaptive_badge}</p>'
                f'<img src="{p["image"]}" loading="lazy" alt="{p["id"]}">'
                f'<p class="meta">p{p["page"]} | 컬럼 {p["column"]}</p>'
                f"</div>"
            )
        run_info = next((r for r in db.get("runs", []) if r.get("prefix") == pfx), {})
        ocr_str  = run_info.get("ocr_agreement", "?")
        sections.append(
            f'<h2 class="section-title">{pfx}단원 — {len(groups[pfx])}문제'
            f'  <small>OCR 일치율 {ocr_str}</small></h2>'
            f'<div class="grid">{"".join(cards)}</div>'
        )

    warn_html = ""
    if db.get("warnings"):
        items = "".join(f"<li>{w}</li>" for w in db["warnings"])
        warn_html = (
            '<div class="warn-box"><h2>⚠ 검수 권장 항목</h2>'
            f"<ul>{items}</ul></div>"
        )

    runs_summary = "  ".join(
        f'{r["prefix"]}: {r.get("count","?")}개'
        for r in sorted(db.get("runs", []), key=lambda r: r.get("prefix", ""))
    )

    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<title>문제 검수 — {textbook}</title>
<style>
  *, *::before, *::after {{ box-sizing: border-box; }}
  body {{ font-family: 'Noto Sans KR', sans-serif; background: #f7fafc;
          color: #2d3748; margin: 0; padding: 24px; }}
  h1   {{ font-size: 1.4rem; margin-bottom: 12px; }}
  .section-title {{ font-size: 1.1rem; margin: 24px 0 10px;
                    border-left: 4px solid #4a90d9; padding-left: 10px; }}
  .section-title small {{ font-size: .8rem; color: #718096; font-weight: normal; }}
  .summary {{ background:#fff; border-radius:8px; padding:14px 18px;
              margin-bottom:20px; box-shadow:0 1px 3px rgba(0,0,0,.1);
              display:flex; flex-wrap:wrap; gap:16px; font-size:.9rem; }}
  .summary span {{ font-weight:600; }}
  .warn-box {{ background:#fff5f5; border:1px solid #fc8181; border-radius:8px;
               padding:14px 18px; margin-bottom:20px; }}
  .warn-box h2 {{ margin:0 0 8px; font-size:1rem; color:#c53030; }}
  .warn-box ul {{ margin:0; padding-left:20px; font-size:.88rem; }}
  .grid {{ display:flex; flex-wrap:wrap; gap:16px; margin-bottom: 8px; }}
  .card {{ background:#fff; border-radius:8px; padding:12px;
           max-width:420px; box-shadow:0 1px 3px rgba(0,0,0,.08); }}
  .card img {{ max-width:100%; display:block; border-radius:4px; }}
  .label {{ font-weight:700; margin:0 0 8px; font-size:.95rem; }}
  .meta  {{ font-size:.78rem; color:#718096; margin:6px 0 0; }}
</style>
</head>
<body>
<h1>문제 검수 뷰어 — {textbook}</h1>
<div class="summary">
  <div>누적 총 문제: <span>{total}개</span></div>
  <div>단원별: <span>{runs_summary if runs_summary else "—"}</span></div>
</div>
{warn_html}
{''.join(sections)}
</body>
</html>"""

    path = os.path.join(out_dir, "review.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    return path


def run_segmentation(params: dict, progress_cb, done_cb, error_cb) -> None:
    """
    params keys: pdf, out_dir, textbook, prefix,
                 start_page, end_page, start_num, end_num,
                 dpi, trim_whitespace_enabled,
                 pdftoppm_cmd, tess_path
    """
    try:
        pdf          = params["pdf"]
        out_dir      = params["out_dir"]
        textbook     = params["textbook"]
        prefix       = params["prefix"]
        start_page   = params["start_page"]
        end_page     = params["end_page"]
        start_num    = params["start_num"]
        end_num      = params["end_num"]
        dpi          = params["dpi"]
        do_trim      = params["trim_whitespace_enabled"]
        pdftoppm_cmd = params["pdftoppm_cmd"]
        tess_path    = params["tess_path"]   # None이면 OCR 비활성화

        pages          = list(range(start_page, end_page + 1))
        expected_count = end_num - start_num + 1
        pad_width      = len(str(end_num))

        s = dpi / 200.0
        cfg = {
            "hsv_lo":                  [145, 110,  70],
            "hsv_hi":                  [165, 255, 255],
            "top_ignore":              int(150 * s),
            "h_min":                   int( 25 * s),
            "h_max":                   int( 44 * s),
            "w_min":                   int( 16 * s),
            "w_max":                   int( 44 * s),
            "area_min":                int(250 * s * s),
            "fill_max":                0.78,
            "left_tol":                int( 34 * s),
            "edge":                    int(120 * s),
            "foot":                    int(110 * s),
            "top_padding":             int(params["top_padding"] * s),
            "bottom_cut_before_next":  int(params["bottom_cut_before_next"] * s),
            "last_problem_extra_cut":  int(params["last_extra_cut"] * s),
            "min_crop_height":         int(80 * s),
            "long_abs_height":         int(LONG_ABS_HEIGHT_200DPI * s),
            "long_ratio":              LONG_RATIO,
            "min_content_height":      int(MIN_CONTENT_HEIGHT_200DPI * s),
            "min_blank_height":        int(MIN_BLANK_HEIGHT_200DPI * s),
            "non_white_ratio_threshold": NON_WHITE_RATIO_THRESHOLD,
        }

        img_dir = os.path.join(out_dir, "images")
        pages_dir = os.path.join(out_dir, "pages", prefix)
        os.makedirs(img_dir, exist_ok=True)
        os.makedirs(pages_dir, exist_ok=True)

        db, warnings = [], []
        # adaptive bottom cut은 run 전체(모든 페이지) 기준 median이 필요하므로,
        # 1단계에서는 bbox/OCR/crop만 모아두고 최종 crop+저장은 2단계에서 처리한다.
        pending: list = []   # [{"anchor": a, "page": page, "crop": np.ndarray}, ...]
        num = start_num
        ocr_ok = ocr_tot = 0

        tmp = tempfile.mkdtemp()
        try:
            for idx, page in enumerate(pages, 1):
                progress_cb(f"page {page} 처리 중... ({idx}/{len(pages)})")

                img = imread_unicode(render_page(pdf, page, dpi, tmp, pdftoppm_cmd))
                if img is None:
                    warnings.append(f"p{page}: 이미지 로드 실패")
                    continue
                W = img.shape[1]

                anchors = find_anchors(img, cfg)
                if not anchors:
                    warnings.append(f"p{page}: 헤더 0개 탐지 — 검수 필요")
                    continue

                ordered = order_anchors(anchors, W)
                crop_boxes(ordered, img, cfg)

                page_mis = 0
                for a in ordered:
                    a["id"]  = f"{prefix}{num}"
                    a["num"] = num
                    oc = ocr_number(img, a, tess_path)
                    a["ocr"]          = oc
                    a["ocr_mismatch"] = oc is not None and oc != num
                    if tess_path:
                        ocr_tot += 1
                        if oc == num:
                            ocr_ok += 1
                    if a["ocr_mismatch"]:
                        page_mis += 1
                    num += 1

                for a in ordered:
                    x0, y0, x1, y1 = a["bbox"]
                    pending.append({
                        "anchor": a,
                        "page":   page,
                        "crop":   img[y0:y1, x0:x1].copy(),
                    })

                imwrite_unicode(
                    os.path.join(pages_dir, f"page_{page:03d}.png"),
                    img,
                    [cv2.IMWRITE_PNG_COMPRESSION, 3],
                )

                if page_mis >= max(2, len(ordered) // 2):
                    rng = f"{ordered[0]['id']}~{ordered[-1]['id']}"
                    warnings.append(f"p{page}: {rng} — OCR불일치 {page_mis}개, 검수 필요")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

        # ── 2단계: run 전체 컬럼별 median 기준으로 adaptive bottom cut 적용 후 저장 ──
        run_medians = compute_run_column_medians([p["anchor"] for p in pending])
        for i, p in enumerate(pending, 1):
            if i == 1 or i % 10 == 0 or i == len(pending):
                progress_cb(f"이미지 저장 및 자동 컷 검사 중... ({i}/{len(pending)})")
            a, page, crop = p["anchor"], p["page"], p["crop"]
            median_height = run_medians.get(a["col"], crop.shape[0])
            crop = apply_adaptive_bottom_cut_to_crop(a, crop, cfg, median_height)
            if do_trim and crop.size > 0:
                crop = trim_whitespace(crop)
            fname = f"{prefix}{str(a['num']).zfill(pad_width)}.png"
            imwrite_unicode(os.path.join(img_dir, fname), crop,
                             [cv2.IMWRITE_PNG_COMPRESSION, 3])
            db.append({
                "id":                     a["id"],
                "prefix":                 prefix,
                "page":                   page,
                "page_image":             f"pages/{prefix}/page_{page:03d}.png",
                "column":                 a["col"],
                "bbox":                   a["bbox"],
                "image":                  f"images/{fname}",
                "ocr_raw":                a["ocr"],
                "ocr_mismatch":           a["ocr_mismatch"],
                "is_last_in_column":      a["is_last_in_column"],
                "last_problem_extra_cut": params["last_extra_cut"] if a["is_last_in_column"] else 0,
                "adaptive_cut_applied":   a.get("adaptive_cut_applied", False),
            })

        actual = len(db)
        if actual > expected_count:
            warnings.append(
                f"경고: 실제 탐지 {actual}개 > 예상 {expected_count}개 "
                f"(+{actual - expected_count}) — 가짜 앵커 포함 가능성"
            )
        elif actual < expected_count:
            warnings.append(
                f"경고: 실제 탐지 {actual}개 < 예상 {expected_count}개 "
                f"(-{expected_count - actual}) — 헤더 누락 가능성"
            )

        ocr_agreement = f"{ocr_ok}/{ocr_tot}" if tess_path else "OCR 비활성화"
        last_id       = f"{prefix}{num - 1}"

        # ── 기존 db.json 로드 (없으면 빈 구조) ───────────────────────────────
        db_path = os.path.join(out_dir, "db.json")
        if os.path.isfile(db_path):
            with open(db_path, encoding="utf-8") as f:
                existing = json.load(f)
        else:
            existing = {
                "textbook":    textbook,
                "total_count": 0,
                "problems":    [],
                "runs":        [],
                "warnings":    [],
            }

        # ── problems upsert (id 기준) ─────────────────────────────────────────
        all_problems: dict = {p["id"]: p for p in existing["problems"]}
        for p in db:
            all_problems[p["id"]] = p

        # ── run upsert (prefix 기준) ──────────────────────────────────────────
        run_entry = {
            "prefix":         prefix,
            "start":          start_num,
            "end":            end_num,
            "pages":          pages,
            "count":          actual,
            "expected_count": expected_count,
            "last_id":        last_id,
            "ocr_agreement":  ocr_agreement,
            "crop_settings":  {
                "top_padding":            params["top_padding"],
                "bottom_cut_before_next": params["bottom_cut_before_next"],
                "last_extra_cut":         params["last_extra_cut"],
                "dpi":                    dpi,
            },
        }
        all_runs = [r for r in existing["runs"] if r.get("prefix") != prefix]
        all_runs.append(run_entry)
        all_runs.sort(key=lambda r: r.get("prefix", ""))

        # ── warnings 누적 ─────────────────────────────────────────────────────
        all_warnings = existing["warnings"] + warnings

        # ── 최종 DB 구조 ──────────────────────────────────────────────────────
        sorted_problems = sorted(all_problems.values(), key=_problem_sort_key)
        final_db = {
            "textbook":    textbook,
            "total_count": len(sorted_problems),
            "problems":    sorted_problems,
            "runs":        all_runs,
            "warnings":    all_warnings,
        }
        with open(db_path, "w", encoding="utf-8") as f:
            json.dump(final_db, f, ensure_ascii=False, indent=2)

        html_path = generate_review_html(final_db, out_dir)

        done_cb({
            "actual_count":    actual,
            "expected_count":  expected_count,
            "last_id":         last_id,
            "ocr_agreement":   ocr_agreement,
            "total_count":     final_db["total_count"],
            "out_dir":         out_dir,
            "html_path":       html_path,
            "warnings":        warnings,
        })

    except Exception:
        error_cb(traceback.format_exc())


# ═══════════════════════════════════════════════════════════════════════════════
#  GUI
# ═══════════════════════════════════════════════════════════════════════════════

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("자이스토리 문제 분할 캡처 (Beta)")
        self.resizable(False, False)
        self._build_ui()
        # 시작 시 의존성 상태 표시 (비차단)
        self.after(100, self._check_deps_on_startup)

    # ── UI 구성 ───────────────────────────────────────────────────────────────
    def _build_ui(self):
        P = {"padx": 8, "pady": 4}
        root = ttk.Frame(self, padding=16)
        root.grid(row=0, column=0, sticky="nsew")

        def section(text, row):
            ttk.Separator(root, orient="horizontal").grid(
                row=row, column=0, columnspan=3, sticky="ew", pady=(12, 2))
            ttk.Label(root, text=text, font=("", 9, "bold")).grid(
                row=row + 1, column=0, columnspan=3, sticky="w", padx=8)
            return row + 2

        r = 0

        # ── 외부 도구 경로 ────────────────────────────────────────────────────
        r = section("▶ 외부 도구 경로 (자동 탐색 실패 시 직접 입력)", r)

        ttk.Label(root, text="Poppler (pdftoppm)").grid(
            row=r, column=0, sticky="w", **P)
        self.poppler_var = tk.StringVar()
        ttk.Entry(root, textvariable=self.poppler_var, width=40).grid(
            row=r, column=1, sticky="w", **P)
        ttk.Button(root, text="선택…",
                   command=self._pick_poppler).grid(row=r, column=2, **P)
        r += 1

        ttk.Label(root, text="Tesseract (선택)").grid(
            row=r, column=0, sticky="w", **P)
        self.tess_var = tk.StringVar()
        ttk.Entry(root, textvariable=self.tess_var, width=40).grid(
            row=r, column=1, sticky="w", **P)
        ttk.Button(root, text="선택…",
                   command=self._pick_tess).grid(row=r, column=2, **P)
        r += 1

        # 의존성 상태 표시줄
        self.dep_status_var = tk.StringVar(value="의존성 확인 중...")
        self.dep_status_lbl = ttk.Label(root, textvariable=self.dep_status_var,
                                         foreground="gray", font=("", 8))
        self.dep_status_lbl.grid(row=r, column=0, columnspan=3,
                                  sticky="w", padx=8, pady=(0, 4))
        r += 1

        # ── 파일 경로 ─────────────────────────────────────────────────────────
        r = section("▶ 파일 경로", r)

        ttk.Label(root, text="원본 PDF").grid(row=r, column=0, sticky="w", **P)
        self.pdf_var = tk.StringVar()
        ttk.Entry(root, textvariable=self.pdf_var, width=40).grid(
            row=r, column=1, sticky="w", **P)
        ttk.Button(root, text="선택…", command=self._pick_pdf).grid(
            row=r, column=2, **P)
        r += 1

        ttk.Label(root, text="출력 폴더").grid(row=r, column=0, sticky="w", **P)
        self.out_var = tk.StringVar()
        ttk.Entry(root, textvariable=self.out_var, width=40).grid(
            row=r, column=1, sticky="w", **P)
        ttk.Button(root, text="선택…", command=self._pick_out).grid(
            row=r, column=2, **P)
        r += 1

        # ── 교재 정보 ─────────────────────────────────────────────────────────
        r = section("▶ 교재 정보", r)

        ttk.Label(root, text="교재명").grid(row=r, column=0, sticky="w", **P)
        self.textbook_var = tk.StringVar(value="자이스토리 공통수학1")
        ttk.Entry(root, textvariable=self.textbook_var, width=28).grid(
            row=r, column=1, sticky="w", **P)
        r += 1

        ttk.Label(root, text="단원 Prefix  (예: A, B, C)").grid(
            row=r, column=0, sticky="w", **P)
        self.prefix_var = tk.StringVar(value="A")
        ttk.Entry(root, textvariable=self.prefix_var, width=6).grid(
            row=r, column=1, sticky="w", **P)
        r += 1

        # ── 범위 설정 ─────────────────────────────────────────────────────────
        r = section("▶ 범위 설정", r)

        ttk.Label(root, text="페이지 범위").grid(row=r, column=0, sticky="w", **P)
        pg_frame = ttk.Frame(root)
        pg_frame.grid(row=r, column=1, sticky="w", **P)
        self.start_page_var = tk.StringVar(value="13")
        self.end_page_var   = tk.StringVar(value="32")
        ttk.Entry(pg_frame, textvariable=self.start_page_var, width=7).pack(side="left")
        ttk.Label(pg_frame, text=" ~ ").pack(side="left")
        ttk.Entry(pg_frame, textvariable=self.end_page_var,   width=7).pack(side="left")
        r += 1

        ttk.Label(root, text="문제번호 범위").grid(row=r, column=0, sticky="w", **P)
        num_frame = ttk.Frame(root)
        num_frame.grid(row=r, column=1, sticky="w", **P)
        self.start_num_var = tk.StringVar(value="39")
        self.end_num_var   = tk.StringVar(value="158")
        ttk.Entry(num_frame, textvariable=self.start_num_var, width=7).pack(side="left")
        ttk.Label(num_frame, text=" ~ ").pack(side="left")
        ttk.Entry(num_frame, textvariable=self.end_num_var,   width=7).pack(side="left")
        self.expected_label = ttk.Label(num_frame, text="", foreground="gray")
        self.expected_label.pack(side="left", padx=8)
        for v in (self.start_num_var, self.end_num_var):
            v.trace_add("write", self._update_expected)
        r += 1
        self._update_expected()

        # ── 옵션 ──────────────────────────────────────────────────────────────
        r = section("▶ 옵션", r)

        ttk.Label(root, text="해상도 (DPI)").grid(row=r, column=0, sticky="w", **P)
        self.dpi_var = tk.StringVar(value="300")
        ttk.Combobox(root, textvariable=self.dpi_var,
                     values=["200", "300", "400"],
                     width=6, state="readonly").grid(row=r, column=1, sticky="w", **P)
        r += 1

        self.trim_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(root, text="crop 후 흰 여백 자동 제거 (약한 trim)",
                        variable=self.trim_var).grid(
            row=r, column=0, columnspan=3, sticky="w", **P)
        r += 1

        ttk.Label(
            root,
            text=(f"위쪽 여백 {TOP_PADDING} · 다음 문제 전 아래 컷 {BOTTOM_CUT_BEFORE_NEXT} · "
                  f"마지막 문제 추가 컷 {LAST_PROBLEM_EXTRA_CUT}  (px, 200DPI 기준 · 고정값)"),
            foreground="gray", font=("", 8),
        ).grid(row=r, column=0, columnspan=3, sticky="w", **P)
        r += 1

        # ── 실행 ──────────────────────────────────────────────────────────────
        ttk.Separator(root, orient="horizontal").grid(
            row=r, column=0, columnspan=3, sticky="ew", pady=(12, 2))
        r += 1
        self.run_btn = ttk.Button(root, text="▶  문제 추출 시작",
                                   command=self._start)
        self.run_btn.grid(row=r, column=0, columnspan=3,
                           pady=10, ipadx=16, ipady=4)
        r += 1

        self.progress_var = tk.StringVar(value="대기 중...")
        ttk.Label(root, textvariable=self.progress_var,
                  foreground="#2b6cb0").grid(
            row=r, column=0, columnspan=3, sticky="w", **P)
        r += 1

        self.progress_bar = ttk.Progressbar(root, mode="indeterminate", length=460)
        self.progress_bar.grid(row=r, column=0, columnspan=3, sticky="ew", **P)
        r += 1

        result_frame = ttk.Frame(root)
        result_frame.grid(row=r, column=0, columnspan=3, **P)
        self.result_text = tk.Text(result_frame, height=9, width=60,
                                   state="disabled", wrap="word",
                                   font=("Consolas", 9))
        result_scroll = ttk.Scrollbar(result_frame, orient="vertical",
                                       command=self.result_text.yview)
        self.result_text.config(yscrollcommand=result_scroll.set)
        self.result_text.pack(side="left", fill="both", expand=True)
        result_scroll.pack(side="left", fill="y")

    # ── 시작 시 의존성 상태 표시 ──────────────────────────────────────────────
    def _check_deps_on_startup(self):
        dep = check_external_dependencies(
            self.poppler_var.get(), self.tess_var.get()
        )
        parts = []
        if dep["pdftoppm_cmd"]:
            parts.append(f"Poppler ✔  ({dep['pdftoppm_cmd']})")
            self.poppler_var.set(dep["pdftoppm_cmd"])
        else:
            parts.append("Poppler ✘  (필수 — 경로를 직접 입력하세요)")
        if dep["tess_ok"]:
            parts.append(f"Tesseract ✔  ({dep['tess_path']})")
            self.tess_var.set(dep["tess_path"])
        else:
            parts.append("Tesseract ✘  (선택 — 없으면 OCR 검수 비활성화)")

        self.dep_status_var.set("  |  ".join(parts))
        self.dep_status_lbl.config(
            foreground="green" if dep["ok"] else "#c53030"
        )

    # ── 파일 선택 헬퍼 ────────────────────────────────────────────────────────
    def _pick_poppler(self):
        path = filedialog.askopenfilename(
            title="pdftoppm.exe 선택",
            filetypes=[("실행 파일", "*.exe"), ("모든 파일", "*.*")],
        )
        if path:
            self.poppler_var.set(path)
            self._check_deps_on_startup()

    def _pick_tess(self):
        path = filedialog.askopenfilename(
            title="tesseract.exe 선택",
            filetypes=[("실행 파일", "*.exe"), ("모든 파일", "*.*")],
        )
        if path:
            self.tess_var.set(path)
            self._check_deps_on_startup()

    def _pick_pdf(self):
        path = filedialog.askopenfilename(
            title="교재 PDF를 선택하세요",
            filetypes=[("PDF 파일", "*.pdf"), ("모든 파일", "*.*")],
        )
        if not path:
            return
        self.pdf_var.set(path)
        if not self.out_var.get():
            self.out_var.set(
                os.path.join(os.path.dirname(path), "problem_db_output")
            )

    def _pick_out(self):
        path = filedialog.askdirectory(title="출력 폴더 선택")
        if path:
            self.out_var.set(path)

    # ── 입력 검증 ─────────────────────────────────────────────────────────────
    def _validate(self) -> bool:
        errors = []
        if not self.pdf_var.get() or not os.path.isfile(self.pdf_var.get()):
            errors.append("유효한 PDF 파일을 선택해주세요.")
        if not self.out_var.get():
            errors.append("출력 폴더를 선택해주세요.")
        if not self.prefix_var.get().strip():
            errors.append("단원 Prefix를 입력해주세요.")
        for label, var in [
            ("시작 페이지",   self.start_page_var),
            ("끝 페이지",     self.end_page_var),
            ("시작 문제번호", self.start_num_var),
            ("끝 문제번호",   self.end_num_var),
        ]:
            try:
                int(var.get())
            except ValueError:
                errors.append(f"'{label}'에 유효한 숫자를 입력해주세요.")
        if errors:
            messagebox.showerror("입력 오류", "\n".join(errors))
            return False
        if int(self.end_page_var.get()) < int(self.start_page_var.get()):
            messagebox.showerror("입력 오류", "끝 페이지가 시작 페이지보다 작습니다.")
            return False
        if int(self.end_num_var.get()) < int(self.start_num_var.get()):
            messagebox.showerror("입력 오류", "끝 문제번호가 시작 문제번호보다 작습니다.")
            return False
        return True

    # ── 실행 ──────────────────────────────────────────────────────────────────
    def _start(self):
        if not self._validate():
            return

        # 의존성 검사 (실행 직전 재확인)
        dep = check_external_dependencies(
            self.poppler_var.get(), self.tess_var.get()
        )
        if not dep["ok"]:
            messagebox.showerror("Poppler 없음", dep["errors"][0])
            return

        if not dep["tess_ok"]:
            proceed = messagebox.askyesno(
                "Tesseract 없음",
                "Tesseract OCR를 찾을 수 없습니다.\n"
                "OCR 검수 없이 문제 추출만 진행하시겠습니까?\n\n"
                "(문제 이미지 저장에는 영향 없음)",
            )
            if not proceed:
                return

        self.run_btn.config(state="disabled")
        self.progress_bar.start(10)
        self._set_result("")

        params = {
            "pdf":                     self.pdf_var.get(),
            "out_dir":                 self.out_var.get(),
            "textbook":                self.textbook_var.get(),
            "prefix":                  self.prefix_var.get().strip(),
            "start_page":              int(self.start_page_var.get()),
            "end_page":                int(self.end_page_var.get()),
            "start_num":               int(self.start_num_var.get()),
            "end_num":                 int(self.end_num_var.get()),
            "dpi":                     int(self.dpi_var.get()),
            "trim_whitespace_enabled":  self.trim_var.get(),
            "top_padding":              TOP_PADDING,
            "bottom_cut_before_next":   BOTTOM_CUT_BEFORE_NEXT,
            "last_extra_cut":           LAST_PROBLEM_EXTRA_CUT,
            "pdftoppm_cmd":             dep["pdftoppm_cmd"],
            "tess_path":               dep["tess_path"],
        }
        threading.Thread(
            target=run_segmentation,
            args=(params, self._on_progress, self._on_done, self._on_error),
            daemon=True,
        ).start()

    # ── 콜백 ──────────────────────────────────────────────────────────────────
    def _update_expected(self, *_):
        try:
            cnt = int(self.end_num_var.get()) - int(self.start_num_var.get()) + 1
            self.expected_label.config(text=f"→ 예상 {cnt}개")
        except ValueError:
            self.expected_label.config(text="")

    def _on_progress(self, msg: str):
        self.after(0, lambda: self.progress_var.set(msg))

    def _on_done(self, s: dict):
        def _update():
            self.progress_bar.stop()
            self.run_btn.config(state="normal")
            self.progress_var.set("✅ 완료!")

            diff = s["actual_count"] - s["expected_count"]
            if diff == 0:
                count_line = "  개수 일치 (정상)"
            elif diff > 0:
                count_line = f"  ⚠ 실제 {s['actual_count']}개 — 가짜 앵커 포함 가능성 (+{diff})"
            else:
                count_line = f"  ⚠ 실제 {s['actual_count']}개 — 헤더 누락 가능성 ({diff})"

            lines = [
                "═══ 추출 결과 ═══",
                f"  이번 실행:   {s['last_id'].rstrip('0123456789') or '?'}"
                f"  {s['last_id']} / {s['actual_count']}개",
                count_line,
                f"  OCR 일치율:  {s['ocr_agreement']}",
                f"  누적 DB:     총 {s['total_count']}개",
                f"  저장 위치:   {s['out_dir']}",
                f"  review.html: {s['html_path']}",
            ]
            if s["warnings"]:
                lines.append("\n[검수 권장]")
                for w in s["warnings"]:
                    lines.append(f"  · {w}")
            self._set_result("\n".join(lines))
        self.after(0, _update)

    def _on_error(self, msg: str):
        def _update():
            self.progress_bar.stop()
            self.run_btn.config(state="normal")
            self.progress_var.set("❌ 오류 발생")
            self._set_result(f"오류 상세:\n{msg}")
            messagebox.showerror("실행 오류", msg[:800])
        self.after(0, _update)

    def _set_result(self, text: str):
        self.result_text.config(state="normal")
        self.result_text.delete("1.0", "end")
        self.result_text.insert("1.0", text)
        self.result_text.config(state="disabled")


# ═══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    App().mainloop()
