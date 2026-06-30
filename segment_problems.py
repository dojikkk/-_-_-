#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
STEP 1 — 문제 자르기 → DB (MVP)
=================================
스캔(이미지) PDF 교재에서 문제 헤더 위치를 찾아 읽기순서로 정렬하고,
입력한 start_number부터 '연속 번호'를 부여해 각 문제를 이미지로 잘라 저장한다.

설계 원칙
  - 번호는 OCR로 확정하지 않는다. start_number부터 읽기순서대로 연속 부여한다.
  - OCR은 검수(warning) 용도로만 쓴다(배정번호와 다르면 표시).
  - 헤더 위치는 '매젠타 단원글자(A)' 색으로 잡는다(스캔 OCR보다 안정적).

파이프라인
  1) page range를 이미지로 렌더링
  2) 매젠타 A 앵커 후보 탐지
  3) width/height/fill_ratio/column-left 필터로 가짜 뱃지 제거
  4) 왼쪽열(위→아래) → 오른쪽열(위→아래)로 정렬
  5) start_number부터 연속 번호 부여
  6) crop png 저장  7) metadata json 저장  8) debug overlay 저장

사용 예)
  python3 segment_problems.py --pdf 교재.pdf --pages 13-32 \
      --prefix A --start 39 --out ./A_unit_db
"""
import argparse, os, json, glob, subprocess, tempfile, shutil
from collections import Counter
import cv2
import numpy as np
import pytesseract


# 1) 페이지 렌더링 -----------------------------------------------------------
def render_page(pdf, page, dpi, tmpdir):
    out = os.path.join(tmpdir, f"p{page}")
    subprocess.run(
        ["pdftoppm", "-png", "-r", str(dpi), "-f", str(page), "-l", str(page), pdf, out],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    files = glob.glob(out + "*.png")
    if not files:
        raise RuntimeError(f"렌더 실패: page {page}")
    return files[0]


# 2)+3) 앵커 탐지 + 뱃지 필터 -------------------------------------------------
def find_anchors(img, cfg):
    """매젠타 단원글자 블롭을 찾아 (x,y,w,h) 리스트로 반환. 가짜 뱃지 제거."""
    H, W = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, tuple(cfg["hsv_lo"]), tuple(cfg["hsv_hi"]))
    mask = cv2.morphologyEx(
        mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (8, 8)))
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    cands = []
    for i in range(1, n):
        x, y, w, h, a = [int(v) for v in stats[i]]
        if y < cfg["top_ignore"]:                 # 상단 인쇄마크/색바
            continue
        if not (cfg["h_min"] <= h <= cfg["h_max"]):
            continue
        if not (cfg["w_min"] <= w <= cfg["w_max"]):   # 글자(좁음) vs 원형뱃지(넓음)
            continue
        if a < cfg["area_min"]:
            continue
        if a / (w * h) >= cfg["fill_max"]:         # 꽉 찬 원형뱃지(활용/필수) 제거
            continue
        cands.append({"x": x, "y": y, "w": w, "h": h})
    # column-left 필터: 헤더는 각 단의 좌측여백 정렬, 뱃지는 단 중앙
    gutter = W // 2
    kept = []
    for lo, hi in ((0, gutter), (gutter, W)):
        col = [c for c in cands if lo <= c["x"] < hi]
        if not col:
            continue
        left = min(c["x"] for c in col)
        kept += [c for c in col if c["x"] <= left + cfg["left_tol"]]
    return kept


# 4) 읽기순서 정렬 -----------------------------------------------------------
def order_anchors(anchors, W):
    gutter = W // 2
    for a in anchors:
        a["col"] = "L" if a["x"] < gutter else "R"
    return sorted(anchors, key=lambda a: (0 if a["col"] == "L" else 1, a["y"]))


# (검수용) 헤더 숫자 OCR — 번호 확정에는 쓰지 않음 ----------------------------
def ocr_number(img, a):
    H, W = img.shape[:2]
    x0 = a["x"] + a["w"] - 2; x1 = min(W, a["x"] + a["w"] + 95)
    y0 = max(0, a["y"] - 4);  y1 = min(H, a["y"] + a["h"] + 4)
    crop = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    crop = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    crop = cv2.threshold(crop, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    txt = pytesseract.image_to_string(
        crop, lang="eng", config="--psm 7 -c tessedit_char_whitelist=0123456789")
    d = "".join(c for c in txt if c.isdigit())
    return int(d) if d else None


# 6) 자르기 영역 계산 --------------------------------------------------------
def crop_boxes(ordered, img, cfg):
    H, W = img.shape[:2]
    gutter = W // 2
    Ls = [a for a in ordered if a["col"] == "L"]
    Rs = [a for a in ordered if a["col"] == "R"]
    left_x0 = max(cfg["edge"], (min(a["x"] for a in Ls) - 55)) if Ls else cfg["edge"]
    right_x1 = min(W - cfg["edge"], W - left_x0)
    ranges = {"L": (left_x0, gutter - 12), "R": (gutter + 12, right_x1)}
    for colname, lst in (("L", Ls), ("R", Rs)):
        x0, x1 = ranges[colname]
        for j, a in enumerate(lst):
            y0 = max(0, a["y"] - 12)
            y1 = (lst[j + 1]["y"] - 14) if j + 1 < len(lst) else (H - cfg["foot"])
            a["bbox"] = [int(x0), int(y0), int(x1), int(y1)]


# 8) 디버그 오버레이 ---------------------------------------------------------
def draw_overlay(img, ordered):
    o = img.copy()
    for a in ordered:
        x0, y0, x1, y1 = a["bbox"]
        col = (0, 0, 255) if a.get("ocr_mismatch") else (0, 160, 0)  # 빨강=OCR불일치
        cv2.rectangle(o, (x0, y0), (x1, y1), col, 3)
        label = a["id"] + (f"(OCR:{a['ocr']})" if a.get("ocr_mismatch") else "")
        cv2.putText(o, label, (x0 + 6, y0 + 34),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, col, 3, cv2.LINE_AA)
    return o


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--pages", required=True, help='예: "13-32"')
    ap.add_argument("--prefix", default="A")
    ap.add_argument("--start", type=int, required=True, help="시작 문제번호")
    ap.add_argument("--out", default="./problem_db")
    ap.add_argument("--dpi", type=int, default=200)
    args = ap.parse_args()

    s = args.dpi / 200.0
    cfg = {
        "hsv_lo": [145, 110, 70], "hsv_hi": [165, 255, 255],
        "top_ignore": int(150 * s), "h_min": int(25 * s), "h_max": int(44 * s),
        "w_min": int(16 * s), "w_max": int(44 * s), "area_min": int(250 * s * s),
        "fill_max": 0.68, "left_tol": int(34 * s),
        "edge": int(120 * s), "foot": int(110 * s),
    }

    pages = []
    for part in args.pages.split(","):
        if "-" in part:
            a, b = part.split("-"); pages += list(range(int(a), int(b) + 1))
        else:
            pages.append(int(part))

    img_dir = os.path.join(args.out, "images")
    dbg_dir = os.path.join(args.out, "debug")
    os.makedirs(img_dir, exist_ok=True)
    os.makedirs(dbg_dir, exist_ok=True)

    db, warnings = [], []
    num = args.start                       # 5) 연속 번호 카운터
    ocr_ok = ocr_tot = 0
    tmp = tempfile.mkdtemp()
    try:
        for page in pages:
            img = cv2.imread(render_page(args.pdf, page, args.dpi, tmp))
            W = img.shape[1]
            anchors = find_anchors(img, cfg)
            if not anchors:
                warnings.append(f"p{page}: 헤더 0개 탐지 — 검수 필요")
                continue
            ordered = order_anchors(anchors, W)
            crop_boxes(ordered, img, cfg)

            first = num
            page_mis = 0
            for a in ordered:
                a["id"] = f"{args.prefix}{num}"; a["num"] = num
                oc = ocr_number(img, a); a["ocr"] = oc
                a["ocr_mismatch"] = (oc is not None and oc != num)
                ocr_tot += 1
                if oc == num: ocr_ok += 1
                if a["ocr_mismatch"]: page_mis += 1
                num += 1

            for a in ordered:
                x0, y0, x1, y1 = a["bbox"]
                cv2.imwrite(os.path.join(img_dir, f"{a['id']}.png"), img[y0:y1, x0:x1])
                db.append({"id": a["id"], "page": page, "column": a["col"],
                           "bbox": a["bbox"], "image": f"images/{a['id']}.png",
                           "ocr_raw": a["ocr"], "ocr_mismatch": a["ocr_mismatch"]})
            cv2.imwrite(os.path.join(dbg_dir, f"page_{page:03d}.png"),
                        draw_overlay(img, ordered))

            note = f"(OCR불일치 {page_mis}개 — 검수)" if page_mis >= max(2, len(ordered)//2) else ""
            if note: warnings.append(f"p{page}: {ordered[0]['id']}~{ordered[-1]['id']} {note}")
            print(f"p{page}: {len(ordered)}개  {args.prefix}{first}~{args.prefix}{num-1}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    meta = {"prefix": args.prefix, "start": args.start, "pages": pages,
            "count": len(db), "last_id": f"{args.prefix}{num-1}",
            "ocr_agreement": f"{ocr_ok}/{ocr_tot}",
            "problems": db, "warnings": warnings}
    with open(os.path.join(args.out, "db.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    print(f"\n총 {len(db)}문제  →  {args.prefix}{args.start} ~ {args.prefix}{num-1}")
    print(f"OCR 일치율(참고): {ocr_ok}/{ocr_tot}")
    print(f"DB: {args.out}/db.json | 크롭: {img_dir}/ | 오버레이: {dbg_dir}/")
    if warnings:
        print("\n[검수 권장]")
        for w in warnings: print("  -", w)


if __name__ == "__main__":
    main()
