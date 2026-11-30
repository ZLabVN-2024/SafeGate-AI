"""So kết quả replay của gateway với ground truth (mục 11.2, 11.3).

Ground truth (JSON):
{
  "entries": [                       # mỗi lượt đi VÀO cần được ghi nhận
    {"person_id": 6, "start": 0.0, "end": 4.0, "vehicle": "walking", "helmet": null},
    {"person_id": null, "start": 10, "end": 13}          # người lạ: phải ra unknown
  ],
  "non_entries": [                   # đi ra / đi ngang: không được tạo event
    {"start": 20, "end": 25, "note": "đi ra"}
  ],
  "tolerance_s": 1.0
}
Kết quả: file JSONL do `checkin gateway --output` sinh ra (mỗi dòng một event, có metrics.first_ts/decision_ts).
"""

import json
from pathlib import Path
from typing import Any

import numpy as np


def load_results(path: str | Path) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _overlap(ev: dict, seg: dict, tol: float) -> float:
    a0, a1 = ev["metrics"]["first_ts"], ev["metrics"]["decision_ts"]
    b0, b1 = seg["start"] - tol, seg["end"] + tol
    return max(0.0, min(a1, b1) - max(a0, b0)) + (1e-6 if a0 <= b1 and a1 >= b0 else 0.0)


def _pct(values: list[float], q: float) -> float | None:
    return round(float(np.percentile(values, q)), 3) if values else None


def evaluate(gt: dict[str, Any], events: list[dict[str, Any]]) -> dict[str, Any]:
    tol = float(gt.get("tolerance_s", 1.0))
    entries = gt.get("entries", [])
    non_entries = gt.get("non_entries", [])
    matched: dict[int, list[dict]] = {i: [] for i in range(len(entries))}
    false_events, direction_errors = [], []

    # Ghép event với lượt vào theo 3 lượt: đúng người -> lượt vào chưa có event -> phần còn lại là trùng
    cands = {}
    for k, ev in enumerate(events):
        cands[k] = sorted(
            ((_overlap(ev, seg, tol), i) for i, seg in enumerate(entries) if _overlap(ev, seg, tol) > 0),
            reverse=True,
        )
    pending = sorted(cands, key=lambda k: events[k]["metrics"]["first_ts"])
    for rule in ("same_person", "free", "any"):
        rest = []
        for k in pending:
            ev = events[k]
            choice = None
            for _, i in cands[k]:
                same = ev.get("person_id") is not None and entries[i].get("person_id") == ev.get("person_id")
                if rule == "same_person" and same and not matched[i]:
                    choice = i
                elif rule == "free" and not matched[i]:
                    choice = i
                elif rule == "any":
                    choice = i if same or choice is None else choice
                if choice is not None and rule != "any":
                    break
            if choice is None:
                rest.append(k)
            else:
                matched[choice].append(ev)
        pending = rest
    for k in pending:
        ev = events[k]
        if any(_overlap(ev, seg, tol) > 0 for seg in non_entries):
            direction_errors.append(ev)
        else:
            false_events.append(ev)

    detected = [i for i, evs in matched.items() if evs]
    duplicates = sum(max(0, len(evs) - 1) for evs in matched.values())

    # Nhận diện khuôn mặt: dùng event đầu tiên của mỗi lượt vào
    id_stats = {"correct": 0, "false_accept": 0, "unknown_known": 0, "unknown_stranger_ok": 0, "stranger_accepted": 0}
    vehicle_ok = vehicle_total = helmet_ok = helmet_total = 0
    details = []
    for i, seg in enumerate(entries):
        evs = matched[i]
        row: dict[str, Any] = {"entry": i, "gt_person": seg.get("person_id"), "events": len(evs)}
        if evs:
            ev = evs[0]
            pid = ev.get("person_id")
            row.update(pred_person=pid, face_status=ev.get("face_status"), score=ev.get("face_confidence"))
            if seg.get("person_id") is None:
                if pid is None:
                    id_stats["unknown_stranger_ok"] += 1
                else:
                    id_stats["stranger_accepted"] += 1
            elif pid is None:
                id_stats["unknown_known"] += 1
            elif pid == seg["person_id"]:
                id_stats["correct"] += 1
            else:
                id_stats["false_accept"] += 1
            obs = ev.get("observations", {})
            if seg.get("vehicle"):
                v = obs.get("vehicle", {})
                pred = "walking" if v.get("association") == "none" else v.get("class") or "unknown_vehicle"
                gt_v = seg["vehicle"]
                # Xe điện chưa có lớp riêng: AI thấy bicycle/motorcycle đều được tính là đúng
                ok = pred == gt_v or (gt_v == "electric_bike" and pred in ("bicycle", "motorcycle"))
                vehicle_total += 1
                vehicle_ok += ok
                row.update(vehicle_gt=gt_v, vehicle_pred=pred)
            if seg.get("helmet") is not None:
                h = (obs.get("helmet") or {}).get("status", "unknown")
                helmet_total += 1
                helmet_ok += (h == "on") == bool(seg["helmet"]) and h != "unknown"
                row.update(helmet_gt=seg["helmet"], helmet_pred=h)
        details.append(row)

    known = [s for s in entries if s.get("person_id") is not None]
    lat = [e["metrics"]["track_to_decision_s"] for e in events if "track_to_decision_s" in e.get("metrics", {})]
    wall = [e["metrics"]["wall_latency_s"] for e in events if "wall_latency_s" in e.get("metrics", {})]
    infer = [e["metrics"]["infer_ms_avg"] for e in events if "infer_ms_avg" in e.get("metrics", {})]
    n_events = len(events)
    return {
        "entries": len(entries),
        "events": n_events,
        "detected_entries": len(detected),
        "entry_recall": round(len(detected) / len(entries), 4) if entries else None,
        "missed_entries": [i for i, evs in matched.items() if not evs],
        "duplicate_events": duplicates,
        "duplicate_rate": round(duplicates / n_events, 4) if n_events else 0.0,
        "false_events": len(false_events),
        "direction_errors": len(direction_errors),
        "direction_accuracy": round(1 - len(direction_errors) / len(non_entries), 4) if non_entries else None,
        "identity": id_stats,
        "face_accuracy_known": round(id_stats["correct"] / len(known), 4) if known else None,
        "far": round(
            (id_stats["false_accept"] + id_stats["stranger_accepted"]) / max(1, len(detected)), 4
        ),  # gán nhầm người / số lượt vào phát hiện được
        "frr_unknown_rate_known": round(id_stats["unknown_known"] / len(known), 4) if known else None,
        "unknown_rate": round(sum(1 for e in events if e.get("person_id") is None) / n_events, 4) if n_events else 0.0,
        "vehicle_accuracy": round(vehicle_ok / vehicle_total, 4) if vehicle_total else None,
        "helmet_accuracy": round(helmet_ok / helmet_total, 4) if helmet_total else None,
        "latency_track_to_decision_s": {"p50": _pct(lat, 50), "p95": _pct(lat, 95), "p99": _pct(lat, 99)},
        "latency_wall_s": {"p50": _pct(wall, 50), "p95": _pct(wall, 95), "p99": _pct(wall, 99)},
        "infer_ms_per_frame": {"p50": _pct(infer, 50), "p95": _pct(infer, 95)},
        "details": details,
    }


def main(gt_path: str, results_path: str, report_path: str | None = None) -> dict[str, Any]:
    gt = json.loads(Path(gt_path).read_text(encoding="utf-8"))
    report = evaluate(gt, load_results(results_path))
    summary = {k: v for k, v in report.items() if k != "details"}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if report_path:
        Path(report_path).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Đã ghi báo cáo: {report_path}")
    return report
