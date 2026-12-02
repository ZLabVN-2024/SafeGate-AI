"""Bộ luật nghiệp vụ (mục 2.3, 2.4, 13).

Module thuần (không phụ thuộc DB) để dễ test: nhận quan sát AI của một lượt vào, danh sách xe
đã đăng ký và cấu hình luật; trả về kết quả từng loại vi phạm với pass/fail/unknown độc lập.
"""

from dataclasses import dataclass, field
from typing import Any

PASS, FAIL, UNKNOWN = "pass", "fail", "unknown"

VEHICLE_CLASSES = ("bicycle", "electric_bike", "motorcycle")

# Loại người được miễn kiểm tra nề nếp: thầy cô / nhân viên nhà trường đã nhận diện được khuôn mặt thì LUÔN đi
# luồng hợp lệ (không áp luật mũ / xe / đồng phục, không tạo vi phạm, loa đọc lời chào riêng).
EXEMPT_PERSON_TYPES = frozenset({"staff"})


def is_exempt(person_type: str | None) -> bool:
    """True nếu người đã nhận diện thuộc diện luôn hợp lệ (giáo viên / nhân viên)."""
    return person_type in EXEMPT_PERSON_TYPES

DEFAULT_POLICY: dict[str, Any] = {
    "timezone": "system",
    # Nhận diện khuôn mặt (cosine similarity ArcFace)
    "face_match_threshold": 0.45,
    "face_match_margin": 0.05,
    "face_top_k": 5,
    # Chống trùng tại gateway
    "dedup_window_seconds": 10,
    "unknown_dedup_similarity": 0.5,
    # Phương tiện: kết quả AI nào được coi là tương thích với loại xe đã đăng ký
    "vehicle_compatibility": {
        "bicycle": ["bicycle"],
        "electric_bike": ["bicycle", "motorcycle"],
        "motorcycle": ["motorcycle"],
    },
    "vehicle_min_confidence": 0.4,
    "helmet_required_vehicles": ["electric_bike", "motorcycle"],
    "motorcycle_max_cc": 50,
    # Đối chiếu dáng xe (model Cub 50cc / xe máy thường): xe đăng ký <= motorcycle_max_cc mà camera thấy rõ
    # dáng xe máy thường thì kết quả phương tiện là "Chưa rõ" (xe không khớp đăng ký), không kết luận vi phạm
    "motorcycle_subtype_check": True,
    "vehicle_subtype_min_confidence": 0.7,
    "helmet_min_confidence": 0.5,
    # Chưa đăng ký xe (hoặc không khớp): xét có phải đội mũ theo loại xe AI ở chốt (xe điện / xe máy phải đội)
    "helmet_use_ai_vehicle_type": True,
    # Chưa đăng ký xe: kết luận phương tiện theo loại xe AI ở chốt (đi bộ / xe đạp / xe điện / xe 50cc dáng Cub = đạt,
    # xe máy thường = vi phạm khi có motorcycle_max_cc); tắt thì "chưa đăng ký xe" -> chưa rõ như cũ
    "vehicle_use_ai_type": True,
    "ai_vehicle_type_min_confidence": 0.6,
    # Đồng phục: model học trên ảnh chụp ở hành lang, chưa kiểm tra trên camera cổng -> mặc định tắt.
    # Khi tắt, nhãn AI vẫn được ghi vào chi tiết để đối chiếu.
    "uniform_check_enabled": False,
    "uniform_min_confidence": 0.85,
    # Mẫu đồng phục model đã nhận ra nhưng chưa đủ dữ liệu kiểm chứng: kết luận "chưa rõ" (cần xem lại) thay vì tự
    # cho đạt. ao_the_duc mới học từ 1 video; thử bỏ-một-video có 1 áo thường phục sáng màu bị nhận nhầm là áo thể dục.
    "uniform_review_labels": ["ao_the_duc"],
    # Bằng chứng
    "evidence_retention_days": 30,
    "evidence_clip_enabled": False,
    # Âm thanh cảnh báo thu sẵn (static/audio) phát tại trạm: chuông + câu đọc theo kết quả đạt / vi phạm / chưa nhận
    # diện. Bật thì dùng thay cho đọc TTS. Trang Giám sát trên trình duyệt có nút bật/tắt âm thanh riêng.
    "audio_enabled": False,
    # Đọc cụ thể từng lỗi (mũ, phương tiện, đồng phục); tắt thì chỉ đọc câu chung "Mời em gặp thầy cô trực cổng"
    "audio_violation_detail": True,
    # Loa
    "tts_enabled": False,
    "tts_voice_rate": 170,
    "tts_messages": {
        "welcome": "Xin chào {short_name}",
        "staff_welcome": "Kính chào thầy cô {short_name}",
        "violation": "Mời bạn vừa qua cổng gặp nhân viên trực cổng",
        # Chế độ chốt
        "look_at_camera": "Mời bạn nhìn vào camera",
        "unknown": "Chưa nhận diện được, mời bạn gặp nhân viên trực cổng",
    },
    # Phiên bản gallery khuôn mặt (tăng mỗi khi dữ liệu đăng ký thay đổi)
    "gallery_version": 0,
}


@dataclass
class RegisteredVehicle:
    vehicle_id: int
    vehicle_class: str
    engine_cc: int | None = None
    plate_number: str | None = None


@dataclass
class RuleResult:
    violation_type: str
    result: str
    confidence: float | None = None
    detail: dict[str, Any] = field(default_factory=dict)


def evaluate(
    observations: dict[str, Any],
    vehicles: list[RegisteredVehicle],
    policy: dict[str, Any],
) -> list[RuleResult]:
    """Áp luật cho một học sinh đã được nhận diện.

    observations (do gateway gửi lên):
      vehicle: {"association": "none"|"ok"|"ambiguous", "class": str|None, "confidence": float}
      helmet:  {"status": "on"|"off"|"unknown", "confidence": float}
      uniform: {"status": "pass"|"fail"|"unknown", "confidence": float}
    """
    results: list[RuleResult] = []
    results.append(_uniform(observations.get("uniform") or {}, policy))
    vehicle_result, resolved_class = _vehicle(observations.get("vehicle") or {}, vehicles, policy)
    results.append(vehicle_result)
    if resolved_class is None and policy.get("helmet_use_ai_vehicle_type"):
        resolved_class = _ai_vehicle_class(observations.get("vehicle") or {}, policy)
    helmet = _helmet(observations.get("helmet") or {}, vehicle_result, resolved_class, policy)
    if helmet is not None:
        results.append(helmet)
    return results


def _uniform(obs: dict[str, Any], policy: dict[str, Any]) -> RuleResult:
    conf = obs.get("confidence")
    detail: dict[str, Any] = {}
    if obs.get("label"):
        detail["ai_label"] = obs["label"]
    if obs.get("best_uniform"):
        detail["ai_best_uniform"] = obs["best_uniform"]
    if not obs or obs.get("reason") == "model_not_available":
        return RuleResult("uniform", UNKNOWN, None, {"reason": "model_not_available"})
    if not policy.get("uniform_check_enabled"):
        return RuleResult("uniform", UNKNOWN, conf, {"reason": "check_disabled", **detail})
    status = obs.get("status", UNKNOWN)
    if status not in (PASS, FAIL):
        return RuleResult("uniform", UNKNOWN, conf, {"reason": obs.get("reason", "low_confidence"), **detail})
    if (conf or 0) < policy.get("uniform_min_confidence", 0.85):
        return RuleResult("uniform", UNKNOWN, conf, {"reason": "low_confidence", **detail})
    if status == PASS and obs.get("label") in (policy.get("uniform_review_labels") or []):
        return RuleResult("uniform", UNKNOWN, conf, {"reason": "label_needs_review", **detail})
    return RuleResult("uniform", status, conf, detail)


def _vehicle(
    obs: dict[str, Any], vehicles: list[RegisteredVehicle], policy: dict[str, Any]
) -> tuple[RuleResult, str | None]:
    association = obs.get("association", "none")
    ai_class = obs.get("class")
    conf = obs.get("confidence")
    detail: dict[str, Any] = {"ai_class": ai_class, "association": association}
    vtype = obs.get("vehicle_type") or {}
    if vtype.get("label"):
        detail["ai_type"] = vtype["label"]
        detail["ai_type_confidence"] = vtype.get("confidence")

    if association == "none":
        detail["mode"] = "walking"
        return RuleResult("vehicle", PASS, conf, detail), None
    if association != "ok":
        detail["reason"] = "association_ambiguous"
        return RuleResult("vehicle", UNKNOWN, conf, detail), None
    if ai_class not in VEHICLE_CLASSES or (conf is not None and conf < policy["vehicle_min_confidence"]):
        detail["reason"] = "low_confidence"
        return RuleResult("vehicle", UNKNOWN, conf, detail), None
    if not vehicles:
        if policy.get("vehicle_use_ai_type") and vtype.get("source") == "family_model":
            return _vehicle_from_ai(vtype, detail, policy)
        detail["reason"] = "vehicle_not_registered"
        return RuleResult("vehicle", UNKNOWN, conf, detail), None

    compat: dict[str, list[str]] = policy["vehicle_compatibility"]
    matches = [v for v in vehicles if ai_class in compat.get(v.vehicle_class, [v.vehicle_class])]
    if not matches:
        detail["reason"] = "vehicle_mismatch"
        detail["registered"] = [v.vehicle_class for v in vehicles]
        return RuleResult("vehicle", UNKNOWN, conf, detail), None

    # Ưu tiên xe đăng ký trùng đúng loại AI thấy
    matches.sort(key=lambda v: v.vehicle_class != ai_class)
    vehicle = matches[0]
    detail.update(
        registered_vehicle_id=vehicle.vehicle_id,
        registered_class=vehicle.vehicle_class,
        engine_cc=vehicle.engine_cc,
        plate_number=vehicle.plate_number,
        mode=vehicle.vehicle_class,
    )
    if vehicle.vehicle_class == "motorcycle":
        max_cc = policy.get("motorcycle_max_cc")
        if max_cc is not None:
            if vehicle.engine_cc is None:
                detail["reason"] = "engine_cc_missing"
                return RuleResult("vehicle", UNKNOWN, conf, detail), vehicle.vehicle_class
            if vehicle.engine_cc > max_cc:
                detail["reason"] = "engine_cc_exceeded"
                return RuleResult("vehicle", FAIL, conf, detail), vehicle.vehicle_class
        subtype = obs.get("subtype") or {}
        if subtype:
            detail["ai_subtype"] = subtype.get("label")
            detail["ai_subtype_confidence"] = subtype.get("confidence")
        if (
            policy.get("motorcycle_subtype_check")
            and max_cc is not None
            and vehicle.engine_cc is not None
            and vehicle.engine_cc <= max_cc
            and subtype.get("label") == "xe_thuong"
            and (subtype.get("confidence") or 0) >= policy.get("vehicle_subtype_min_confidence", 0.7)
        ):
            detail["reason"] = "vehicle_mismatch"
            detail["mismatch"] = "subtype"
            return RuleResult("vehicle", UNKNOWN, conf, detail), vehicle.vehicle_class
    return RuleResult("vehicle", PASS, conf, detail), vehicle.vehicle_class


# Loại xe AI (checkin.vision.vehicle_family) -> loại xe dùng trong luật
AI_TYPE_TO_CLASS = {
    "xe_dap": "bicycle",
    "xe_dien": "electric_bike",
    "xe_may": "motorcycle",
    "xe_may_50cc": "motorcycle",
    "xe_may_thuong": "motorcycle",
}


def _vehicle_from_ai(
    vtype: dict[str, Any], detail: dict[str, Any], policy: dict[str, Any]
) -> tuple[RuleResult, str | None]:
    """Học sinh chưa đăng ký xe: kết luận theo loại xe camera thấy (quy ước nhà trường: dáng Cub = xe 50cc)."""
    label, conf = vtype.get("label"), vtype.get("confidence")
    detail["source"] = "ai"
    if conf is None or conf < policy.get("ai_vehicle_type_min_confidence", 0.6) or label not in AI_TYPE_TO_CLASS:
        detail["reason"] = "low_confidence"
        return RuleResult("vehicle", UNKNOWN, conf, detail), None
    resolved = AI_TYPE_TO_CLASS[label]
    detail["mode"] = resolved
    if label == "xe_may_thuong" and policy.get("motorcycle_max_cc") is not None:
        detail["reason"] = "ai_over_50cc"
        return RuleResult("vehicle", FAIL, vtype.get("subtype_confidence") or conf, detail), resolved
    if label == "xe_may" and policy.get("motorcycle_max_cc") is not None:
        detail["reason"] = "vehicle_subtype_unknown"  # xe máy nhưng chưa rõ dáng Cub hay xe thường
        return RuleResult("vehicle", UNKNOWN, conf, detail), resolved
    return RuleResult("vehicle", PASS, conf, detail), resolved


def _ai_vehicle_class(obs: dict[str, Any], policy: dict[str, Any]) -> str | None:
    vtype = obs.get("vehicle_type") or {}
    if obs.get("association") != "ok" or vtype.get("source") != "family_model":
        return None  # chỉ tin model nhóm xe; lớp YOLO không phân biệt được xe điện với xe máy
    conf = vtype.get("confidence")
    if conf is None or conf < policy.get("ai_vehicle_type_min_confidence", 0.6):
        return None
    return AI_TYPE_TO_CLASS.get(vtype.get("label"))


def _helmet(
    obs: dict[str, Any], vehicle: RuleResult, resolved_class: str | None, policy: dict[str, Any]
) -> RuleResult | None:
    if vehicle.detail.get("mode") == "walking":
        return None
    if resolved_class is None:
        # Có phương tiện nhưng không xác định được loại: không biết có phải đội mũ hay không
        return RuleResult("helmet", UNKNOWN, None, {"reason": "vehicle_unresolved"})
    if resolved_class not in policy["helmet_required_vehicles"]:
        return None
    status = obs.get("status", UNKNOWN)
    conf = obs.get("confidence")
    if status == "on" and (conf or 0) >= policy["helmet_min_confidence"]:
        return RuleResult("helmet", PASS, conf, {"vehicle_class": resolved_class})
    if status == "off" and (conf or 0) >= policy["helmet_min_confidence"]:
        return RuleResult("helmet", FAIL, conf, {"vehicle_class": resolved_class})
    return RuleResult(
        "helmet", UNKNOWN, conf, {"vehicle_class": resolved_class, "reason": obs.get("reason", "low_confidence")}
    )


# Barrier: chỉ mũ bảo hiểm và phương tiện quyết định mở barrier. Đồng phục vẫn cho qua (chỉ ghi để chấm thi đua).
BARRIER_BLOCKING = ("helmet", "vehicle")


def barrier_allows(event: dict[str, Any], block_unknown: bool = False) -> tuple[bool, str]:
    """Kết quả một lượt có được mở barrier không: (cho qua?, lý do ngắn).

    event: {"person": {...} | None, "exempt": bool, "violations": [{"violation_type", "result", "detail"}]}
    - Chưa nhận diện được khuôn mặt -> không mở (mời gặp nhân viên trực cổng).
    - Thầy cô / nhân viên -> luôn mở.
    - Vi phạm mũ bảo hiểm hoặc phương tiện -> không mở. Vi phạm đồng phục vẫn mở.
    - block_unknown: mũ / phương tiện "chưa rõ" cũng không mở (mặc định vẫn mở).
    """
    person = event.get("person")
    if person is None:
        return False, "chưa nhận diện"
    if event.get("exempt") or is_exempt(person.get("person_type")):
        return True, "thầy cô / nhân viên"
    for v in event.get("violations") or []:
        if v.get("violation_type") not in BARRIER_BLOCKING:
            continue
        if v.get("result") == FAIL:
            return False, f"vi phạm {v['violation_type']}"
        if block_unknown and v.get("result") == UNKNOWN and (v.get("detail") or {}).get("reason") != "check_disabled":
            return False, f"{v['violation_type']} chưa rõ"
    return True, "hợp lệ"
