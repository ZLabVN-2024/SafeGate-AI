"""Màn hình tại chốt: bảng kết quả lượt gần nhất (chữ tiếng Việt có dấu, vẽ bằng Pillow)."""

from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from checkin.rules import is_exempt

FONT_CANDIDATES = (
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
)
VEHICLE = {
    "di_bo": "Đi bộ",
    "xe_dap": "Xe đạp",
    "xe_dien": "Xe điện",
    "xe_may_50cc": "Xe máy 50cc (dáng Cub)",
    "xe_may_thuong": "Xe máy thường",
    "xe_may": "Xe máy",
    "chua_ro": "Chưa rõ",
}
UNIFORM = {
    "dong_phuc_mua_dong": "Đồng phục mùa đông",
    "ao_doan": "Áo Đoàn",
    "ao_the_duc": "Áo thể dục",
    "khong_dong_phuc": "Không đồng phục",
}
VIOLATION = {"helmet": "mũ bảo hiểm", "uniform": "đồng phục", "vehicle": "phương tiện"}
REASON = {
    "vehicle_not_registered": "chưa đăng ký xe",
    "ai_over_50cc": "xe máy thường, trên 50cc",
    "vehicle_subtype_unknown": "chưa rõ dáng xe máy",
    "vehicle_mismatch": "xe không khớp đăng ký",
    "vehicle_unresolved": "chưa rõ loại xe",
    "low_confidence": "độ tin cậy thấp",
    "head_not_visible": "không thấy rõ đầu",
    "model_not_available": "chưa có model",
    "association_ambiguous": "không rõ xe của ai",
    "label_needs_review": "mẫu áo cần xác nhận",
}
GREEN, RED, AMBER, WHITE = (60, 200, 90), (60, 60, 230), (40, 180, 240), (240, 240, 240)


@lru_cache(maxsize=8)
def _font(size: int):
    from PIL import ImageFont

    for p in FONT_CANDIDATES:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return None


def _conf(v: Any) -> str:
    return f" ({float(v):.2f})" if isinstance(v, int | float) else ""


STAFF_PASS = "Hợp lệ: thầy cô / nhân viên nhà trường - mời qua cổng"


def summarize(meta: dict[str, Any], who: str, exempt: bool = False) -> list[tuple[str, tuple[int, int, int]]]:
    """Các dòng quan sát AI của một lượt (chưa phải kết luận luật).

    exempt: người đã nhận diện là thầy cô / nhân viên -> chỉ hiện danh tính, không liệt kê kiểm tra nề nếp."""
    o = meta.get("observations") or {}
    lines: list[tuple[str, tuple[int, int, int]]] = []
    if meta.get("person_id") and exempt:
        return [(f"Thầy cô: {who}{_conf(meta.get('face_confidence'))}", GREEN)]
    if meta.get("person_id"):
        lines.append((f"Học sinh: {who}{_conf(meta.get('face_confidence'))}", GREEN))
    elif o.get("face_reason") == "face_not_visible":
        lines.append(("Học sinh: không thấy rõ mặt", AMBER))
    else:
        lines.append(("Học sinh: chưa nhận diện được", AMBER))
    vt = (o.get("vehicle") or {}).get("vehicle_type") or {}
    if vt:
        lines.append(
            (f"Phương tiện: {VEHICLE.get(vt.get('label'), vt.get('label'))}{_conf(vt.get('confidence'))}", WHITE)
        )
    h = o.get("helmet")
    if h is not None:
        st = {"on": "có đội", "off": "KHÔNG đội"}.get(h.get("status"), "chưa rõ")
        lines.append((f"Mũ bảo hiểm: {st}{_conf(h.get('confidence'))}", RED if h.get("status") == "off" else WHITE))
    u = o.get("uniform") or {}
    if u.get("label"):
        bad = u.get("status") == "fail"
        lines.append(
            (f"Đồng phục: {UNIFORM.get(u['label'], u['label'])}{_conf(u.get('confidence'))}", RED if bad else WHITE)
        )
    return lines


def vehicle_line(meta: dict[str, Any]) -> tuple[str, tuple[int, int, int]] | None:
    vt = ((meta.get("observations") or {}).get("vehicle") or {}).get("vehicle_type") or {}
    if not vt:
        return None
    return f"Phương tiện: {VEHICLE.get(vt.get('label'), vt.get('label'))}{_conf(vt.get('confidence'))}", WHITE


def rider_line(meta: dict[str, Any], who: str, k: int, exempt: bool = False) -> tuple[str, tuple[int, int, int]]:
    """Một dòng gọn cho từng người khi xe chở nhiều người."""
    o = meta.get("observations") or {}
    face = f"{who}{_conf(meta.get('face_confidence'))}" if meta.get("person_id") else "chưa nhận diện"
    if meta.get("person_id") and exempt:
        return f"Người {k + 1}: thầy cô {face} · hợp lệ", GREEN
    parts = [f"Người {k + 1}: {face}"]
    h = o.get("helmet")
    color = WHITE
    if h is not None:
        parts.append("mũ " + {"on": "có", "off": "KHÔNG"}.get(h.get("status"), "chưa rõ") + _conf(h.get("confidence")))
        color = RED if h.get("status") == "off" else color
    u = o.get("uniform") or {}
    if u.get("label"):
        parts.append(UNIFORM.get(u["label"], u["label"]) + _conf(u.get("confidence")))
        color = RED if u.get("status") == "fail" else color
    return " · ".join(parts), color


def verdict(violations: list[dict[str, Any]], person: dict | None, preview: bool) -> tuple[str, tuple[int, int, int]]:
    """Dòng kết luận từ kết quả luật (backend trả về, hoặc tự tính khi chạy không có backend)."""
    tag = " (dự kiến)" if preview else ""
    if person is not None and is_exempt(person.get("person_type")):
        return STAFF_PASS, GREEN  # thầy cô / nhân viên: luôn hợp lệ, không xét vi phạm
    if person is None and not preview:
        return "Chưa nhận diện: mời gặp nhân viên trực cổng", AMBER
    fails = []
    for v in violations:
        if v.get("result") == "fail":
            reason = (v.get("detail") or {}).get("reason")
            name = VIOLATION.get(v["violation_type"], v["violation_type"])
            fails.append(f"{name} ({REASON[reason]})" if reason in REASON else name)
    if fails:
        return f"VI PHẠM{tag}: " + ", ".join(fails), RED
    unknown = []
    for v in violations:
        reason = (v.get("detail") or {}).get("reason")
        if v.get("result") != "unknown" or reason == "check_disabled":  # phần đang tắt kiểm tra: không liệt kê
            continue
        name = VIOLATION.get(v["violation_type"], v["violation_type"])
        unknown.append(f"{name} ({REASON[reason]})" if reason in REASON else name)
    if unknown:
        return f"Đạt{tag} - chưa rõ: " + ", ".join(unknown), AMBER
    return f"Đạt{tag}", GREEN


def draw_panel(img: np.ndarray, title: str, lines: list[tuple[str, tuple[int, int, int]]]) -> np.ndarray:
    """Thanh trạng thái phía trên + bảng kết quả phía dưới khung hình."""
    from PIL import Image, ImageDraw

    H, W = img.shape[:2]
    size = max(16, W // 48)
    font, small = _font(size), _font(int(size * 0.85))
    out = img.copy()
    bar = int(size * 1.8)
    panel = int(size * 1.45) * len(lines) + size if lines else 0
    cv2.rectangle(out, (0, 0), (W, bar), (25, 25, 25), -1)
    if panel:
        overlay = out.copy()
        cv2.rectangle(overlay, (0, H - panel), (W, H), (20, 20, 20), -1)
        out = cv2.addWeighted(overlay, 0.78, out, 0.22, 0)
    if font is None:  # không có font TrueType: chỉ chữ không dấu
        cv2.putText(out, title.encode("ascii", "ignore").decode(), (10, bar - 10), 0, 0.7, (0, 255, 255), 2)
        return out
    pil = Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))
    d = ImageDraw.Draw(pil)
    d.text((12, (bar - size) // 2 - 2), title, font=font, fill=(255, 215, 0))
    y = H - panel + size // 2
    for text, bgr in lines:
        d.text((14, y), text, font=small, fill=(bgr[2], bgr[1], bgr[0]))
        y += int(size * 1.45)
    return cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)


# ---------------------------------------------------------------- ảnh gửi lên trang giám sát (trực quan trên video)

TONE_BGR = {"pass": (94, 197, 34), "fail": (68, 68, 239), "unknown": (11, 158, 245), "none": (184, 163, 148)}


def _pill(d, xy, text, font, fill_rgb, text_rgb=(255, 255, 255), pad=6):
    x, y = xy
    _, _, r, b = d.textbbox((x + pad, y + pad // 2), text, font=font)
    d.rounded_rectangle((x, y, r + pad, b + pad // 2 + 2), radius=6, fill=fill_rgb)
    d.text((x + pad, y + pad // 2), text, font=font, fill=text_rgb)
    return r + pad


def draw_live(img: np.ndarray, rider_boxes: list, vehicle_box, helmet_dets: list) -> np.ndarray:
    """Đang kiểm tra: khung từng người trên xe, khung xe, mũ bảo hiểm trên đầu (xanh có mũ / đỏ không mũ)."""
    from PIL import Image, ImageDraw

    out = img.copy()
    H, W = out.shape[:2]
    th = max(2, W // 400)
    if vehicle_box is not None:
        x1, y1, x2, y2 = (int(v) for v in vehicle_box)
        cv2.rectangle(out, (x1, y1), (x2, y2), (240, 160, 40), th)
    for b in rider_boxes:
        x1, y1, x2, y2 = (int(v) for v in b)
        cv2.rectangle(out, (x1, y1), (x2, y2), (248, 189, 56), th)
    font = _font(max(14, W // 70))
    if font is None:
        return out
    pil = Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))
    d = ImageDraw.Draw(pil)
    for b, status, sc in helmet_dets:
        x1, y1, x2, y2 = (int(v) for v in b)
        rgb = (34, 197, 94) if status == "on" else (239, 68, 68)
        d.rounded_rectangle((x1, y1, x2, y2), radius=8, outline=rgb, width=th + 1)
        label = f"Mũ BH {sc:.0%}" if status == "on" else f"Không mũ {sc:.0%}"
        _pill(d, (x1, max(0, y1 - int(font.size * 1.6))), label, font, rgb)
    return cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)


def draw_tags(img: np.ndarray, tags: list[dict[str, Any]]) -> np.ndarray:
    """Có kết quả: nhãn cạnh từng người — kết luận, tên/lớp và từng tiêu chí (✓ / ✗ / ?)."""
    from PIL import Image, ImageDraw

    out = img.copy()
    H, W = out.shape[:2]
    big, small = _font(max(16, W // 58)), _font(max(13, W // 80))
    if big is None:
        return out
    th = max(2, W // 400)
    for t in tags:
        x1, y1, x2, y2 = (int(v) for v in t["box"])
        cv2.rectangle(out, (x1, y1), (x2, y2), TONE_BGR.get(t["tone"], TONE_BGR["none"]), th + 1)
    pil = Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB)).convert("RGBA")
    layer = Image.new("RGBA", pil.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    placed: list[tuple[int, int, int, int]] = []

    def overlaps(r):
        return any(r[0] < q[2] and q[0] < r[2] and r[1] < q[3] and q[1] < r[3] for q in placed)

    # Người bên trái xếp trước; mỗi nhãn đặt ngay dưới đầu của đúng người, chồng lên nhãn khác thì dời xuống
    for t in sorted(tags, key=lambda t: t["box"][0]):
        x1, y1, x2, y2 = (int(v) for v in t["box"])
        bgr = TONE_BGR.get(t["tone"], TONE_BGR["none"])
        rgb = (bgr[2], bgr[1], bgr[0])
        lines = [(t["title"], big, rgb), (t["who"], small, (255, 255, 255))]
        lines += [
            (
                f"{'✓' if ok == 'pass' else '✗' if ok == 'fail' else '?'}  {txt}",
                small,
                {"pass": (134, 239, 172), "fail": (252, 165, 165)}.get(ok, (253, 224, 71)),
            )
            for txt, ok in t["items"]
        ]
        widths = [d.textlength(s, font=f) for s, f, _ in lines]
        bw = int(max(widths)) + 24
        lh = [int(f.size * 1.35) for _, f, _ in lines]
        bh = sum(lh) + 16
        bx = min(max(0, x1), W - bw)
        by = max(0, min(y1 + int((y2 - y1) * 0.25), H - bh))
        rect = (bx, by, bx + bw, by + bh)
        for _ in range(12):
            if not overlaps(rect):
                break
            by = min(H - bh, max(q[3] for q in placed if rect[0] < q[2] and q[0] < rect[2]) + 6)
            rect = (bx, by, bx + bw, by + bh)
            if by >= H - bh and overlaps(rect):  # hết chỗ phía dưới: đặt sang phải các nhãn đã có
                bx = min(W - bw, max(q[2] for q in placed) + 6)
                by = max(0, min(y1 + int((y2 - y1) * 0.25), H - bh))
                rect = (bx, by, bx + bw, by + bh)
        placed.append(rect)
        d.rounded_rectangle(rect, radius=10, fill=(10, 16, 30, 225), outline=rgb + (255,), width=2)
        y = by + 8
        for (s, f, col), h in zip(lines, lh, strict=True):
            d.text((bx + 12, y), s, font=f, fill=col)
            y += h
    pil = Image.alpha_composite(pil, layer).convert("RGB")
    return cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)


def result_tag(
    meta: dict[str, Any], who: str | None, violations: list[dict[str, Any]], exempt: bool = False
) -> dict[str, Any]:
    """Nhãn kết quả một người (dùng cho draw_tags) từ quan sát AI + kết quả luật.

    exempt: thầy cô / nhân viên đã nhận diện -> luôn "HỢP LỆ", không hiện các mục kiểm tra nề nếp."""
    o = meta.get("observations") or {}
    lane = o.get("lane") or {}
    if exempt and meta.get("person_id"):
        n = lane.get("riders") or 1
        who_txt = who or "Thầy cô"
        if n > 1:
            who_txt = f"Người {lane.get('rider', 0) + 1}/{n} · {who_txt}"
        return {
            "box": lane.get("box") or [0, 0, 1, 1],
            "tone": "pass",
            "title": "HỢP LỆ",
            "who": who_txt,
            "items": [("Thầy cô / nhân viên", "pass")],
        }
    res = {v["violation_type"]: v for v in violations}
    veh = o.get("vehicle") or {}
    vt = veh.get("vehicle_type") or {}
    items = []
    h = o.get("helmet")
    if "helmet" in res:
        items.append(
            (
                {"on": "Có mũ BH", "off": "Không đội mũ BH"}.get((h or {}).get("status"), "Mũ BH chưa rõ"),
                res["helmet"]["result"],
            )
        )
    walking = veh.get("association") in (None, "none")
    vname = "Đi bộ" if walking else VEHICLE.get(vt.get("label"), "Xe chưa rõ")
    items.append((vname, res["vehicle"]["result"] if "vehicle" in res else "pass"))
    u = o.get("uniform") or {}
    ur = res.get("uniform", {})
    if (ur.get("detail") or {}).get("reason") != "check_disabled":
        items.append((UNIFORM.get(u.get("label"), "Đồng phục chưa rõ"), ur.get("result", "unknown")))
    results = [ok for _, ok in items]
    if "fail" in results:
        tone, title = "fail", "VI PHẠM"
    elif not meta.get("person_id"):
        tone, title = "unknown", "CHƯA NHẬN DIỆN"
    elif "unknown" in results:
        tone, title = "unknown", "CẦN XEM LẠI"
    else:
        tone, title = "pass", "HỢP LỆ"
    n = lane.get("riders") or 1
    who_txt = who if who else "Chưa xác định danh tính"
    if n > 1:
        who_txt = f"Người {lane.get('rider', 0) + 1}/{n} · {who_txt}"
    return {"box": lane.get("box") or [0, 0, 1, 1], "tone": tone, "title": title, "who": who_txt, "items": items}
