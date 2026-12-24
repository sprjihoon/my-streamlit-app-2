"""A4로 저장된 송장 PDF를 내용 영역만 잘라 라벨 용지에 맞춘다."""
from __future__ import annotations

import io
from pathlib import Path

import fitz
from PIL import Image


def detect_content_rect(page) -> "fitz.Rect":
    rect = page.rect
    try:
        blocks = page.get_text("blocks") or []
        xs0, ys0, xs1, ys1 = [], [], [], []
        for block in blocks:
            if len(block) >= 5:
                x0, y0, x1, y1, text = block[:5]
                if isinstance(text, str) and text.strip():
                    xs0.append(x0)
                    ys0.append(y0)
                    xs1.append(x1)
                    ys1.append(y1)
        if xs0:
            margin = 10
            return fitz.Rect(
                max(rect.x0, min(xs0) - margin),
                max(rect.y0, min(ys0) - margin),
                min(rect.x1, max(xs1) + margin),
                min(rect.y1, max(ys1) + margin),
            )
    except Exception:
        pass
    return rect


def prepare_label_pdf(src_path: str, dest_path: str, settings: dict) -> str:
    rotation = int(settings.get("label_rotation") or 0)
    paper_w = float(settings.get("paper_width_mm") or 110)
    paper_h = float(settings.get("paper_height_mm") or 168)
    src = fitz.open(src_path)
    out = fitz.open()
    dpi = 300
    zoom = dpi / 72
    for page in src:
        clip = detect_content_rect(page)
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        if rotation in (90, 270):
            canvas_w = int(paper_h * dpi / 25.4)
            canvas_h = int(paper_w * dpi / 25.4)
        else:
            canvas_w = int(paper_w * dpi / 25.4)
            canvas_h = int(paper_h * dpi / 25.4)
        canvas = Image.new("RGB", (canvas_w, canvas_h), (255, 255, 255))
        scale = min(canvas_w / img.width, canvas_h / img.height)
        resized = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)
        canvas.paste(resized, (0, 0))
        if rotation == 90:
            canvas = canvas.rotate(-90, expand=True)
        elif rotation == 180:
            canvas = canvas.rotate(180, expand=True)
        elif rotation == 270:
            canvas = canvas.rotate(-270, expand=True)
        buf = io.BytesIO()
        canvas.save(buf, format="PNG")
        paper_w_pt = paper_w * 2.8346
        paper_h_pt = paper_h * 2.8346
        new_page = out.new_page(width=paper_w_pt, height=paper_h_pt)
        new_page.insert_image(fitz.Rect(0, 0, paper_w_pt, paper_h_pt), stream=buf.getvalue(), keep_proportion=True)
    src.close()
    Path(dest_path).parent.mkdir(parents=True, exist_ok=True)
    out.save(dest_path)
    out.close()
    return dest_path
