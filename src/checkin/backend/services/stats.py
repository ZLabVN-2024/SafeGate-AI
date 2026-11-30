"""Số liệu cho dashboard thống kê: lọc theo khoảng ngày, lớp, học sinh, camera."""

from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from checkin.backend.models import GateEvent, Person, SchoolClass
from checkin.backend.services.policy import load_policy, school_tz

VIOLATION_TYPES = ("helmet", "vehicle", "uniform")
BUCKET_MIN = 10  # độ rộng cột phân bố giờ đến (phút)


def _vehicle_mode(ev: GateEvent) -> str:
    for v in ev.violations:
        if v.violation_type == "vehicle" and (v.detail or {}).get("mode"):
            return v.detail["mode"]
    obs = (ev.observations or {}).get("vehicle") or {}
    if obs.get("association") in (None, "none"):
        return "walking"
    return obs.get("class") or "unknown"


def dashboard(
    db: Session,
    date_from: date,
    date_to: date,
    class_id: int | None = None,
    person_id: int | None = None,
    camera_id: str | None = None,
    granularity: str = "day",
) -> dict[str, Any]:
    tz = school_tz(load_policy(db))

    # Học sinh thuộc phạm vi lọc
    stu_q = select(Person).where(Person.person_type == "student", Person.is_active.is_(True))
    if class_id is not None:
        stu_q = stu_q.where(Person.class_id == class_id)
    if person_id is not None:
        stu_q = stu_q.where(Person.person_id == person_id)
    students = {p.person_id: p for p in db.scalars(stu_q).unique()}
    scoped = class_id is not None or person_id is not None

    # Ngày học = ngày có ít nhất một lượt vào trong toàn trường (không phụ thuộc bộ lọc)
    school_days = sorted(
        db.scalars(
            select(GateEvent.school_date).where(GateEvent.school_date.between(date_from, date_to)).distinct()
        ).all()
    )

    ev_q = select(GateEvent).where(GateEvent.school_date.between(date_from, date_to))
    if camera_id:
        ev_q = ev_q.where(GateEvent.camera_id == camera_id)
    if scoped:
        ev_q = ev_q.where(GateEvent.person_id.in_(list(students) or [-1]))
    events = db.scalars(ev_q.order_by(GateEvent.occurred_at)).unique().all()

    present: dict[date, set[int]] = defaultdict(set)
    first_in: dict[tuple[int, date], Any] = {}
    day = defaultdict(lambda: {"events": 0, "unknown": 0, **{f"fail_{t}": 0 for t in VIOLATION_TYPES}})
    vtotals = {t: Counter() for t in VIOLATION_TYPES}
    vehicles = Counter()
    fails_by_person = Counter()
    fails_dc = Counter()  # (ngày, lớp, loại vi phạm) -> số lượt
    last_fail: dict[int, Any] = {}
    for ev in events:
        d = day[ev.school_date]
        d["events"] += 1
        if ev.face_status != "pass":
            d["unknown"] += 1
            continue
        pid = ev.person_id
        if pid not in students:
            continue  # giáo viên/nhân viên hoặc ngoài phạm vi
        present[ev.school_date].add(pid)
        first_in.setdefault((pid, ev.school_date), ev.occurred_at)
        vehicles[_vehicle_mode(ev)] += 1
        for v in ev.violations:
            vtotals[v.violation_type][v.result] += 1
            if v.result == "fail":
                d[f"fail_{v.violation_type}"] += 1
                fails_dc[(ev.school_date, students[pid].class_id, v.violation_type)] += 1
                fails_by_person[pid] += 1
                last_fail[pid] = ev.occurred_at

    n_students = len(students)
    daily = [
        {
            "date": sd.isoformat(),
            "present": len(present.get(sd, ())),
            "expected": n_students,
            "rate": round(len(present.get(sd, ())) / n_students, 4) if n_students else None,
            **day[sd],
        }
        for sd in school_days
    ]

    # Phân bố giờ đến (giờ địa phương của trường) theo lượt vào đầu tiên mỗi ngày.
    # Chỉ trải trục trên khoảng giờ tập trung (1%–99%); lượt quá sớm / quá muộn gom vào hai cột đầu – cuối
    # để vài lượt bất thường (đến buổi chiều, ra vào buổi tối) không kéo giãn cả biểu đồ.
    minutes = sorted((ts.astimezone(tz).hour * 60 + ts.astimezone(tz).minute) for ts in first_in.values())
    arrivals = []
    if minutes:
        lo_m = minutes[int(0.01 * (len(minutes) - 1))] // BUCKET_MIN * BUCKET_MIN
        hi_m = minutes[int(0.99 * (len(minutes) - 1))] // BUCKET_MIN * BUCKET_MIN
        buckets = Counter(m // BUCKET_MIN * BUCKET_MIN for m in minutes if lo_m <= m < hi_m + BUCKET_MIN)
        before = sum(1 for m in minutes if m < lo_m)
        after = sum(1 for m in minutes if m >= hi_m + BUCKET_MIN)

        def hhmm(m: int) -> str:
            return f"{m // 60:02d}:{m % 60:02d}"

        if before:
            arrivals.append({"label": f"Trước {hhmm(lo_m)}", "count": before, "outlier": True})
        arrivals += [{"label": hhmm(m), "count": buckets.get(m, 0)} for m in range(lo_m, hi_m + 1, BUCKET_MIN)]
        if after:
            arrivals.append({"label": f"Từ {hhmm(hi_m + BUCKET_MIN)}", "count": after, "outlier": True})

    # Theo lớp
    class_names = dict(db.execute(select(SchoolClass.class_id, SchoolClass.name)).all())
    cls_students = Counter(p.class_id for p in students.values())
    cls_present = Counter()
    cls_fails = Counter()
    for pids in present.values():
        for pid in pids:
            cls_present[students[pid].class_id] += 1
    for pid, n in fails_by_person.items():
        cls_fails[students[pid].class_id] += n
    n_days = len(school_days)
    by_class = sorted(
        (
            {
                "class_id": cid,
                "name": class_names.get(cid, "Chưa xếp lớp") if cid is not None else "Chưa xếp lớp",
                "students": cnt,
                "present": cls_present[cid],
                "expected": cnt * n_days,
                "rate": round(cls_present[cid] / (cnt * n_days), 4) if cnt and n_days else None,
                "fails": cls_fails[cid],
            }
            for cid, cnt in cls_students.items()
        ),
        key=lambda x: x["name"],
    )

    series = _series(school_days, granularity, students, present, fails_dc, class_names)

    def person_row(pid: int) -> dict[str, Any]:
        p = students[pid]
        return {
            "person_id": pid,
            "code": p.code,
            "full_name": p.full_name,
            "class_name": p.school_class.name if p.school_class else None,
        }

    top_fail = [
        {**person_row(pid), "fails": n, "last_fail_at": last_fail[pid].isoformat()}
        for pid, n in fails_by_person.most_common(10)
    ]
    days_present = Counter(pid for pids in present.values() for pid in pids)
    top_absent = sorted(
        (
            {**person_row(pid), "absent_days": n_days - days_present[pid], "present_days": days_present[pid]}
            for pid in students
        ),
        key=lambda r: (-r["absent_days"], r["full_name"]),
    )
    top_absent = [r for r in top_absent if r["absent_days"] > 0][:10]

    person_days = None
    if person_id is not None and person_id in students:
        person_days = [
            {
                "date": sd.isoformat(),
                "present": (person_id, sd) in first_in,
                "first_in_at": first_in[(person_id, sd)].isoformat() if (person_id, sd) in first_in else None,
            }
            for sd in school_days
        ]

    total_present = sum(len(v) for v in present.values())
    total_expected = n_students * n_days
    total_events = len(events)
    total_unknown = sum(1 for e in events if e.face_status != "pass")
    return {
        "filters": {
            "date_from": date_from.isoformat(),
            "date_to": date_to.isoformat(),
            "class_id": class_id,
            "person_id": person_id,
            "camera_id": camera_id,
        },
        "summary": {
            "students": n_students,
            "school_days": n_days,
            "present": total_present,
            "expected": total_expected,
            "attendance_rate": round(total_present / total_expected, 4) if total_expected else None,
            "events": total_events,
            "unknown": total_unknown,
            "unknown_rate": round(total_unknown / total_events, 4) if total_events else None,
            "violations": {t: dict(vtotals[t]) for t in VIOLATION_TYPES},
            "fails": sum(vtotals[t]["fail"] for t in VIOLATION_TYPES),
        },
        "daily": daily,
        "series": series,
        "arrivals": arrivals,
        "by_class": by_class,
        "vehicles": [{"mode": k, "count": v} for k, v in vehicles.most_common()],
        "top_fail": top_fail,
        "top_absent": top_absent,
        "person_days": person_days,
    }


def _period_key(d: date, granularity: str) -> tuple[date, str]:
    if granularity == "week":
        start = d - timedelta(days=d.weekday())
        return start, f"Tuần {start:%d/%m}"
    if granularity == "month":
        return d.replace(day=1), f"{d:%m/%Y}"
    return d, f"{d:%d/%m}"


def _series(school_days, granularity, students, present, fails_dc, class_names) -> dict[str, Any]:
    """Tỉ lệ có mặt và số vi phạm theo kỳ (ngày/tuần/tháng): toàn phạm vi lọc và từng lớp."""
    periods: dict[date, dict[str, Any]] = {}
    for sd in school_days:
        key, label = _period_key(sd, granularity)
        periods.setdefault(key, {"label": label, "days": []})["days"].append(sd)
    keys = sorted(periods)
    cls_size = Counter(p.class_id for p in students.values())
    class_ids = sorted(cls_size, key=lambda c: class_names.get(c, "~") if c is not None else "~")

    def block(cid=None) -> dict[str, Any]:
        size = cls_size[cid] if cid is not None else len(students)
        rate, fails = [], {t: [] for t in VIOLATION_TYPES}
        for k in keys:
            days = periods[k]["days"]
            pres = sum(1 for sd in days for pid in present.get(sd, ()) if cid is None or students[pid].class_id == cid)
            exp = size * len(days)
            rate.append(round(pres / exp, 4) if exp else None)
            for t in VIOLATION_TYPES:
                fails[t].append(
                    sum(
                        n for (sd, c, vt), n in fails_dc.items() if vt == t and sd in days and (cid is None or c == cid)
                    )
                )
        return {"rate": rate, "fails": fails, "fails_total": [sum(x) for x in zip(*fails.values(), strict=True)]}

    return {
        "granularity": granularity,
        "labels": [periods[k]["label"] for k in keys],
        "overall": block(),
        "classes": [
            {"class_id": c, "name": class_names.get(c, "Chưa xếp lớp") if c is not None else "Chưa xếp lớp", **block(c)}
            for c in class_ids
        ],
    }


def default_range(today: date, days: int = 30) -> tuple[date, date]:
    return today - timedelta(days=days - 1), today
