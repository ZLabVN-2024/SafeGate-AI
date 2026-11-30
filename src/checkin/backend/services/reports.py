"""Báo cáo nề nếp theo ngày (hoặc khoảng ngày): tổng hợp, theo lớp, điểm danh, vi phạm, lượt vào -> Excel / CSV."""

import csv
import io
from collections import Counter, defaultdict
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from checkin.backend.models import Camera, GateEvent, Person, SchoolClass
from checkin.backend.services.policy import load_policy, school_tz

VTYPES = ("helmet", "vehicle", "uniform")
VTYPE = {"helmet": "Mũ bảo hiểm", "vehicle": "Phương tiện", "uniform": "Đồng phục"}
VFAIL = {"helmet": "Không đội mũ BH", "vehicle": "Sai phương tiện", "uniform": "Sai đồng phục"}
RESULT = {"pass": "Đạt", "fail": "Vi phạm", "unknown": "Chưa rõ"}
REASON = {
    "model_not_available": "chưa có model",
    "vehicle_not_registered": "chưa đăng ký xe",
    "ai_over_50cc": "xe máy thường (trên 50cc, theo AI)",
    "vehicle_subtype_unknown": "xe máy chưa rõ dáng",
    "vehicle_mismatch": "xe không khớp đăng ký",
    "association_ambiguous": "không rõ ai đi xe nào",
    "low_confidence": "độ tin cậy thấp",
    "engine_cc_exceeded": "xe vượt dung tích cho phép",
    "engine_cc_missing": "thiếu dung tích xe",
    "vehicle_unresolved": "chưa xác định loại xe",
    "head_not_visible": "không thấy rõ đầu",
    "check_disabled": "chưa bật kiểm tra",
    "label_needs_review": "mẫu áo cần giám thị xác nhận",
    "person_too_small": "người quá nhỏ trong ảnh",
    "no_frame": "không có ảnh",
}
UNIFORM = {
    "dong_phuc_mua_dong": "đồng phục mùa đông",
    "ao_doan": "áo Đoàn",
    "ao_the_duc": "áo thể dục",
    "khong_dong_phuc": "không mặc đồng phục",
}
MODE = {"walking": "Đi bộ", "bicycle": "Xe đạp", "electric_bike": "Xe điện", "motorcycle": "Xe máy"}


def _reason(vtype: str, detail: dict[str, Any]) -> str:
    if detail.get("reason"):
        return REASON.get(detail["reason"], detail["reason"])
    if vtype == "uniform" and detail.get("ai_label"):
        return UNIFORM.get(detail["ai_label"], detail["ai_label"])
    if vtype == "helmet" and detail.get("vehicle_class"):
        return "đi " + MODE.get(detail["vehicle_class"], detail["vehicle_class"]).lower() + " không đội mũ"
    return ""


def build(db: Session, date_from: date, date_to: date, class_id: int | None = None) -> dict[str, Any]:
    """Gom số liệu báo cáo. Chỉ học sinh đang học được tính điểm danh; thầy cô chỉ xuất hiện ở trang Lượt vào."""
    tz = school_tz(load_policy(db))
    loc = lambda ts: ts.astimezone(tz).replace(tzinfo=None) if ts else None  # noqa: E731 - Excel không nhận tz

    class_names = dict(db.execute(select(SchoolClass.class_id, SchoolClass.name)).all())
    cams = dict(db.execute(select(Camera.camera_id, Camera.gate_name)).all())
    stu_q = select(Person).where(Person.person_type == "student", Person.is_active.is_(True))
    if class_id is not None:
        stu_q = stu_q.where(Person.class_id == class_id)
    students = {p.person_id: p for p in db.scalars(stu_q).unique()}

    ev_q = select(GateEvent).where(GateEvent.school_date.between(date_from, date_to))
    if class_id is not None:
        ev_q = ev_q.where(GateEvent.person_id.in_(list(students) or [-1]))
    events = db.scalars(ev_q.order_by(GateEvent.occurred_at)).unique().all()
    # Ngày học = ngày toàn trường có ít nhất một lượt qua cổng (giống dashboard thống kê); báo cáo một ngày thì
    # luôn tính ngày đó, kể cả khi chưa có lượt nào (in danh sách chưa ghi nhận).
    school_days = sorted(
        db.scalars(
            select(GateEvent.school_date).where(GateEvent.school_date.between(date_from, date_to)).distinct()
        ).all()
    )
    if date_from == date_to:
        school_days = [date_from]

    first_in: dict[tuple[int, date], datetime] = {}
    last_at: dict[tuple[int, date], datetime] = {}
    n_events: Counter = Counter()
    fails_pd: Counter = Counter()  # (person, ngày) -> số vi phạm
    fails_ct: Counter = Counter()  # (lớp, loại) -> số vi phạm
    fail_people: dict[str, set[int]] = defaultdict(set)
    vio_rows, ev_rows = [], []
    unknown = staff_events = 0

    def who(p: Person | None) -> tuple[str, str, str]:
        if p is None:
            return "", "Không xác định", ""
        sub = (p.position or "Thầy cô / NV") if p.person_type == "staff" else (class_names.get(p.class_id) or "")
        return p.code, p.full_name, sub

    for ev in events:
        p = ev.person if ev.face_status == "pass" else None
        code, name, sub = who(p)
        res = {v.violation_type: v for v in ev.violations}
        ev_rows.append(
            [
                loc(ev.occurred_at),
                cams.get(ev.camera_id, ev.camera_id),
                "Đã xác định" if p else "Không xác định",
                round(ev.face_confidence, 3) if ev.face_confidence is not None else None,
                code,
                name,
                sub,
                *[RESULT.get(res[t].result, res[t].result) if t in res else "" for t in VTYPES],
            ]
        )
        if p is None:
            unknown += 1
            continue
        if p.person_type == "staff":
            staff_events += 1
            continue
        if p.person_id not in students:
            continue
        key = (p.person_id, ev.school_date)
        first_in.setdefault(key, ev.occurred_at)
        last_at[key] = ev.occurred_at
        n_events[key] += 1
        for v in ev.violations:
            if v.result != "fail":
                continue
            fails_pd[key] += 1
            fails_ct[(p.class_id, v.violation_type)] += 1
            fail_people[v.violation_type].add(p.person_id)
            detail = v.detail or {}
            vio_rows.append(
                [
                    loc(ev.occurred_at),
                    code,
                    name,
                    sub,
                    cams.get(ev.camera_id, ev.camera_id),
                    VFAIL[v.violation_type] if v.violation_type in VFAIL else v.violation_type,
                    _reason(v.violation_type, detail),
                    round(v.confidence, 3) if v.confidence is not None else None,
                    "Có" if detail.get("corrected") else "",
                ]
            )

    order = sorted(students.values(), key=lambda p: (class_names.get(p.class_id) or "~", p.full_name))
    att_rows = []
    for sd in school_days:
        for p in order:
            k = (p.person_id, sd)
            att_rows.append(
                [
                    sd,
                    p.code,
                    p.full_name,
                    class_names.get(p.class_id) or "Chưa xếp lớp",
                    "Có mặt" if k in first_in else "Chưa ghi nhận",
                    loc(first_in.get(k)),
                    loc(last_at.get(k)) if k in last_at and last_at[k] != first_in[k] else None,
                    n_events[k] or None,
                    fails_pd[k] or None,
                ]
            )

    n_days = len(school_days)
    cls_size = Counter(p.class_id for p in students.values())
    cls_present = Counter(students[pid].class_id for pid, _d in first_in)
    cls_rows = []
    for cid in sorted(cls_size, key=lambda c: class_names.get(c) or "~"):
        exp = cls_size[cid] * n_days
        fails = [fails_ct[(cid, t)] for t in VTYPES]
        cls_rows.append(
            [
                class_names.get(cid) or "Chưa xếp lớp",
                cls_size[cid],
                cls_present[cid],
                exp - cls_present[cid],
                round(cls_present[cid] / exp, 4) if exp else None,
                *fails,
                sum(fails),
            ]
        )

    present = len(first_in)
    expected = len(students) * n_days
    return {
        "date_from": date_from,
        "date_to": date_to,
        "class_name": class_names.get(class_id) if class_id is not None else None,
        "school_days": n_days,
        "summary": [
            ("Sĩ số học sinh", len(students)),
            ("Số ngày học có dữ liệu", n_days),
            ("Lượt có mặt", present),
            ("Lượt chưa ghi nhận", expected - present),
            ("Tỷ lệ có mặt", round(present / expected, 4) if expected else None),
            ("Tổng lượt qua cổng", len(events)),
            ("Lượt không xác định khuôn mặt", unknown),
            ("Lượt thầy cô / nhân viên", staff_events),
            *[(f"Lượt vi phạm: {VTYPE[t].lower()}", sum(fails_ct[(c, t)] for c in cls_size)) for t in VTYPES],
            *[(f"Số học sinh vi phạm {VTYPE[t].lower()}", len(fail_people[t])) for t in VTYPES],
            ("Tổng lượt vi phạm", len(vio_rows)),
        ],
        "classes": cls_rows,
        "attendance": att_rows,
        "violations": vio_rows,
        "events": ev_rows,
    }


CLASS_HEAD = ["Lớp", "Sĩ số", "Có mặt (lượt)", "Chưa ghi nhận", "Tỷ lệ có mặt", *[VFAIL[t] for t in VTYPES], "Tổng vi phạm"]
ATT_HEAD = ["Ngày", "Mã", "Họ tên", "Lớp", "Trạng thái", "Giờ vào (lượt đầu)", "Lượt cuối", "Số lượt", "Số vi phạm"]
VIO_HEAD = ["Thời gian", "Mã", "Họ tên", "Lớp", "Cổng", "Vi phạm", "Chi tiết", "Độ tin cậy AI", "Đã sửa tay"]
EV_HEAD = ["Thời gian", "Cổng", "Nhận diện", "Độ khớp", "Mã", "Họ tên", "Lớp / chức vụ", *[VTYPE[t] for t in VTYPES]]


def _period(r: dict[str, Any]) -> str:
    a, b = r["date_from"], r["date_to"]
    return f"ngày {a:%d/%m/%Y}" if a == b else f"từ {a:%d/%m/%Y} đến {b:%d/%m/%Y}"


def filename(r: dict[str, Any], ext: str) -> str:
    a, b = r["date_from"], r["date_to"]
    span = f"{a:%Y-%m-%d}" if a == b else f"{a:%Y-%m-%d}_den_{b:%Y-%m-%d}"
    cls = f"_lop_{r['class_name']}" if r["class_name"] else ""
    return f"bao_cao_ne_nep_{span}{cls}.{ext}"


def to_xlsx(r: dict[str, Any], generated_at: datetime) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    head_fill = PatternFill("solid", fgColor="1F4E79")
    head_font = Font(bold=True, color="FFFFFF")
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    fail_fill = PatternFill("solid", fgColor="FDE2E1")
    absent_fill = PatternFill("solid", fgColor="FFF4CE")

    wb = Workbook()

    def table(ws, header: list[str], rows: list[list], start: int, widths: list[int], fmt: dict[int, str]):
        for j, h in enumerate(header, 1):
            c = ws.cell(row=start, column=j, value=h)
            c.fill, c.font, c.border = head_fill, head_font, border
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for i, row in enumerate(rows, start + 1):
            for j, v in enumerate(row, 1):
                c = ws.cell(row=i, column=j, value=v)
                c.border = border
                if j in fmt:
                    c.number_format = fmt[j]
        for j, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(j)].width = w
        ws.freeze_panes = ws.cell(row=start + 1, column=1)
        if rows:
            ws.auto_filter.ref = f"A{start}:{get_column_letter(len(header))}{start + len(rows)}"

    def title(ws, text: str) -> int:
        ws["A1"] = text
        ws["A1"].font = Font(bold=True, size=14, color="1F4E79")
        scope = f"Lớp {r['class_name']}" if r["class_name"] else "Toàn trường"
        ws["A2"] = f"{scope} · {_period(r)} · xuất lúc {generated_at:%H:%M %d/%m/%Y}"
        ws["A2"].font = Font(italic=True, color="595959")
        return 4

    ws = wb.active
    ws.title = "Tổng hợp"
    row = title(ws, "BÁO CÁO NỀ NẾP HỌC SINH TẠI CỔNG TRƯỜNG")
    for label, val in r["summary"]:
        ws.cell(row=row, column=1, value=label).border = border
        c = ws.cell(row=row, column=2, value=val)
        c.border, c.font = border, Font(bold=True)
        if label.startswith("Tỷ lệ"):
            c.number_format = "0.0%"
        row += 1
    ws.column_dimensions["A"].width = 38
    ws.column_dimensions["B"].width = 14
    row += 1
    ws.cell(row=row, column=1, value="THEO LỚP").font = Font(bold=True, color="1F4E79")
    table(ws, CLASS_HEAD, r["classes"], row + 1, [38, 14, 14, 14, 13, 16, 16, 16, 13], {5: "0.0%"})
    ws.freeze_panes = None
    ws["A" + str(row + 2 + len(r["classes"]) + 1)] = (
        '"Chưa ghi nhận" là học sinh hệ thống chưa thấy qua cổng, không đồng nghĩa với vắng học.'
    )
    ws["A" + str(row + 2 + len(r["classes"]) + 1)].font = Font(italic=True, size=9, color="7F7F7F")

    ws = wb.create_sheet("Điểm danh")
    start = title(ws, "ĐIỂM DANH HỌC SINH")
    table(ws, ATT_HEAD, r["attendance"], start, [12, 13, 28, 12, 15, 19, 19, 9, 11], {1: "dd/mm/yyyy", 6: "hh:mm:ss", 7: "hh:mm:ss"})
    for i, rw in enumerate(r["attendance"], start + 1):
        if rw[4] != "Có mặt":
            ws.cell(row=i, column=5).fill = absent_fill
        if rw[8]:
            ws.cell(row=i, column=9).fill = fail_fill

    ws = wb.create_sheet("Vi phạm")
    start = title(ws, "DANH SÁCH LƯỢT VI PHẠM")
    table(ws, VIO_HEAD, r["violations"], start, [19, 13, 28, 12, 18, 18, 36, 13, 11], {1: "dd/mm/yyyy hh:mm:ss"})
    if not r["violations"]:
        ws.cell(row=start + 1, column=1, value="Không có lượt vi phạm nào.")

    ws = wb.create_sheet("Lượt vào")
    start = title(ws, "NHẬT KÝ LƯỢT QUA CỔNG")
    table(ws, EV_HEAD, r["events"], start, [19, 18, 15, 10, 13, 28, 18, 14, 14, 14], {1: "dd/mm/yyyy hh:mm:ss"})
    for i, rw in enumerate(r["events"], start + 1):
        for j in (8, 9, 10):
            if rw[j - 1] == "Vi phạm":
                ws.cell(row=i, column=j).fill = fail_fill

    for s in wb.worksheets:
        s.page_setup.orientation = "landscape"
        s.page_setup.fitToWidth = 1
        s.sheet_properties.pageSetUpPr.fitToPage = True
        s.page_setup.fitToHeight = 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_csv(r: dict[str, Any], sheet: str) -> bytes:
    """Một bảng ra CSV (UTF-8 có BOM để Excel đọc đúng tiếng Việt)."""
    head, rows = {
        "attendance": (ATT_HEAD, r["attendance"]),
        "violations": (VIO_HEAD, r["violations"]),
        "events": (EV_HEAD, r["events"]),
        "classes": (CLASS_HEAD, r["classes"]),
    }[sheet]

    def fmt(v):
        if isinstance(v, datetime):
            return v.strftime("%d/%m/%Y %H:%M:%S")
        if isinstance(v, date):
            return v.strftime("%d/%m/%Y")
        return "" if v is None else v

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(head)
    for row in rows:
        w.writerow([fmt(v) for v in row])
    return ("﻿" + buf.getvalue()).encode("utf-8")
