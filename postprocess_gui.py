#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
자이스토리 문제 분할 — 후처리(수동 크롭) GUI
자동 추출이 잘못된 문제를 원본 페이지에서 왼쪽 위 / 오른쪽 아래 2개 점으로
직접 지정해 다시 잘라낸다.
"""

import json
import os

import cv2
import numpy as np

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from problem_segmenter_gui import imread_unicode, imwrite_unicode

PREVIEW_MAX_W = 260
PREVIEW_MAX_H = 200

# 캔버스 위/아래에 붙는 다른 UI(상태 라벨, 버튼 줄, 창 테두리 등)가 차지하는
# 대략적인 여백. 화면 높이에서 이만큼을 빼서 캔버스 최대 높이를 정한다.
_SCREEN_CHROME_H = 220
_SCREEN_CHROME_W = 420


def _zeropad_sort_key(pid: str):
    """'A2'가 'A10'보다 뒤로 밀리지 않도록 숫자 부분을 0으로 채워 정렬."""
    i = 0
    while i < len(pid) and not pid[i].isdigit():
        i += 1
    prefix, num_str = pid[:i], pid[i:]
    return (prefix, num_str.zfill(8))


class PostProcessApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("자이스토리 후처리 — 수동 크롭")

        self.out_dir: str | None = None
        self.db_path: str | None = None
        self.db: dict | None = None
        self.id_to_problem: dict = {}

        self.current_problem: dict | None = None
        self.page_img: np.ndarray | None = None
        self.scale = 1.0
        self.points: list[tuple[float, float]] = []

        self.tk_img = None
        self.tk_preview = None

        self.canvas_max_w = max(500, root.winfo_screenwidth() - _SCREEN_CHROME_W)
        self.canvas_max_h = max(400, root.winfo_screenheight() - _SCREEN_CHROME_H)

        self._build_ui()

    # ── UI 구성 ──────────────────────────────────────────────────────────────
    def _build_ui(self):
        top = ttk.Frame(self.root, padding=8)
        top.pack(fill="x")
        ttk.Button(top, text="출력 폴더 열기", command=self._open_folder).pack(side="left")
        self.folder_label = ttk.Label(top, text="(폴더를 선택하세요)", foreground="gray")
        self.folder_label.pack(side="left", padx=8)

        body = ttk.Frame(self.root, padding=(8, 0, 8, 8))
        body.pack(fill="both", expand=True)

        # 좌측: 문제 목록
        left = ttk.Frame(body)
        left.pack(side="left", fill="y")
        ttk.Label(left, text="문제 목록").pack(anchor="w")
        list_frame = ttk.Frame(left)
        list_frame.pack(fill="y", expand=True)
        self.listbox = tk.Listbox(list_frame, width=14, height=34, exportselection=False)
        self.listbox.pack(side="left", fill="y")
        scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.listbox.yview)
        scroll.pack(side="left", fill="y")
        self.listbox.config(yscrollcommand=scroll.set)
        self.listbox.bind("<<ListboxSelect>>", self._on_select)

        # 중앙: 원본 페이지 캔버스
        mid = ttk.Frame(body, padding=(8, 0))
        mid.pack(side="left", fill="both", expand=True)
        self.status_var = tk.StringVar(value="폴더를 열고 문제를 선택하세요.")
        ttk.Label(mid, textvariable=self.status_var).pack(anchor="w")
        self.canvas = tk.Canvas(mid, bg="#ddd", width=self.canvas_max_w, height=self.canvas_max_h)
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self._on_canvas_click)

        btn_row = ttk.Frame(mid)
        btn_row.pack(fill="x", pady=6)
        ttk.Button(btn_row, text="점 다시 찍기", command=self._reset_points).pack(side="left")
        self.save_btn = ttk.Button(btn_row, text="이 영역으로 저장", command=self._save_crop,
                                    state="disabled")
        self.save_btn.pack(side="left", padx=8)

        # 우측: 현재 저장된 이미지 미리보기
        right = ttk.Frame(body, padding=(8, 0))
        right.pack(side="left", fill="y")
        ttk.Label(right, text="현재 저장된 이미지").pack(anchor="w")
        self.preview_canvas = tk.Canvas(right, bg="#eee",
                                         width=PREVIEW_MAX_W, height=PREVIEW_MAX_H)
        self.preview_canvas.pack()

    # ── 폴더/목록 ────────────────────────────────────────────────────────────
    def _open_folder(self):
        d = filedialog.askdirectory(title="출력 폴더 선택 (db.json이 있는 폴더)")
        if not d:
            return
        db_path = os.path.join(d, "db.json")
        if not os.path.isfile(db_path):
            messagebox.showerror("오류", "이 폴더에 db.json이 없습니다.")
            return
        with open(db_path, encoding="utf-8") as f:
            self.db = json.load(f)
        self.db_path = db_path
        self.out_dir = d
        self.folder_label.config(text=d, foreground="black")
        self._reload_list()

    def _reload_list(self):
        self.listbox.delete(0, tk.END)
        problems = sorted(self.db.get("problems", []), key=lambda p: _zeropad_sort_key(p["id"]))
        self.id_to_problem = {p["id"]: p for p in problems}
        for pid in self.id_to_problem:
            self.listbox.insert(tk.END, pid)

    def _on_select(self, _event):
        sel = self.listbox.curselection()
        if not sel:
            return
        self._load_problem(self.listbox.get(sel[0]))

    # ── 문제 로드 ────────────────────────────────────────────────────────────
    def _load_problem(self, pid: str):
        p = self.id_to_problem[pid]
        page_image = p.get("page_image")
        if not page_image:
            messagebox.showerror(
                "오류",
                f"{pid}: 원본 페이지 이미지 정보가 없습니다.\n"
                "이 문제는 pages/ 폴더가 생기기 전 버전으로 추출된 것입니다.\n"
                "해당 페이지를 포함해서 다시 추출해야 후처리가 가능합니다.",
            )
            return
        page_path = os.path.join(self.out_dir, page_image)
        img = imread_unicode(page_path)
        if img is None:
            messagebox.showerror("오류", f"페이지 이미지를 찾을 수 없습니다:\n{page_path}")
            return

        self.current_problem = p
        self.page_img = img
        self.points = []
        self._render_canvas()
        self._render_preview(pid)

    # ── 원본 페이지 캔버스 ───────────────────────────────────────────────────
    def _render_canvas(self):
        h, w = self.page_img.shape[:2]
        self.scale = min(self.canvas_max_w / w, self.canvas_max_h / h, 1.0)
        disp_w, disp_h = max(1, int(w * self.scale)), max(1, int(h * self.scale))
        disp = cv2.resize(self.page_img, (disp_w, disp_h))
        disp_rgb = cv2.cvtColor(disp, cv2.COLOR_BGR2RGB)
        self.tk_img = ImageTk.PhotoImage(Image.fromarray(disp_rgb))

        self.canvas.config(width=disp_w, height=disp_h)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self.tk_img)

        self.status_var.set(
            f"{self.current_problem['id']} — 왼쪽 위 → 오른쪽 아래 순서로 2번 클릭 (0/2)"
        )
        self.save_btn.config(state="disabled")

    def _on_canvas_click(self, event):
        if self.page_img is None or len(self.points) >= 2:
            return

        ox, oy = event.x / self.scale, event.y / self.scale
        self.points.append((ox, oy))

        r = 4
        self.canvas.create_oval(event.x - r, event.y - r, event.x + r, event.y + r,
                                 fill="red", outline="")

        n = len(self.points)
        self.status_var.set(f"{self.current_problem['id']} — {n}/2개 점 선택됨")

        if n == 2:
            (x0, y0), (x1, y1) = self.points
            self.canvas.create_rectangle(x0 * self.scale, y0 * self.scale,
                                          x1 * self.scale, y1 * self.scale,
                                          outline="red", width=2)
            self.save_btn.config(state="normal")

    def _reset_points(self):
        if self.page_img is None:
            return
        self.points = []
        self._render_canvas()

    # ── 저장 ─────────────────────────────────────────────────────────────────
    def _save_crop(self):
        if len(self.points) != 2 or self.page_img is None:
            return

        xs = [pt[0] for pt in self.points]
        ys = [pt[1] for pt in self.points]
        H, W = self.page_img.shape[:2]
        x0 = max(0, int(min(xs)))
        x1 = min(W, int(max(xs)))
        y0 = max(0, int(min(ys)))
        y1 = min(H, int(max(ys)))
        if x1 <= x0 or y1 <= y0:
            messagebox.showerror("오류", "잘라낼 영역이 올바르지 않습니다.")
            return

        crop = self.page_img[y0:y1, x0:x1]
        p = self.current_problem
        img_path = os.path.join(self.out_dir, p["image"])
        if not imwrite_unicode(img_path, crop, [cv2.IMWRITE_PNG_COMPRESSION, 3]):
            messagebox.showerror("오류", "이미지 저장에 실패했습니다.")
            return

        p["bbox"] = [x0, y0, x1, y1]
        p["manually_edited"] = True
        with open(self.db_path, "w", encoding="utf-8") as f:
            json.dump(self.db, f, ensure_ascii=False, indent=2)

        messagebox.showinfo("완료", f"{p['id']} 저장했습니다.")
        self._render_preview(p["id"])
        self.points = []
        self.save_btn.config(state="disabled")

    def _render_preview(self, pid: str):
        p = self.id_to_problem[pid]
        img_path = os.path.join(self.out_dir, p["image"])
        img = imread_unicode(img_path)
        self.preview_canvas.delete("all")
        if img is None:
            return
        h, w = img.shape[:2]
        scale = min(PREVIEW_MAX_W / w, PREVIEW_MAX_H / h, 1.0)
        disp_w, disp_h = max(1, int(w * scale)), max(1, int(h * scale))
        disp = cv2.resize(img, (disp_w, disp_h))
        disp_rgb = cv2.cvtColor(disp, cv2.COLOR_BGR2RGB)
        self.tk_preview = ImageTk.PhotoImage(Image.fromarray(disp_rgb))
        self.preview_canvas.config(width=disp_w, height=disp_h)
        self.preview_canvas.create_image(0, 0, anchor="nw", image=self.tk_preview)


def main():
    root = tk.Tk()
    PostProcessApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
