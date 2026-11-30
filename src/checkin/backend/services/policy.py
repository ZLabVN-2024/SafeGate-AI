"""Đọc/ghi policy_config. Giá trị thiếu lấy từ DEFAULT_POLICY."""

import copy
from datetime import date, datetime, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from checkin.backend.models import PolicyConfig, utcnow
from checkin.rules import DEFAULT_POLICY

# Các khóa không phải "luật": đổi giá trị không làm tăng rule_version
NON_RULE_KEYS = {"gallery_version"}


def load_policy(db: Session) -> dict[str, Any]:
    policy = copy.deepcopy(DEFAULT_POLICY)
    for row in db.scalars(select(PolicyConfig)):
        policy[row.key] = row.value
    return policy


def rule_version(db: Session) -> int:
    v = db.scalar(select(func.max(PolicyConfig.rule_version)).where(PolicyConfig.key.not_in(NON_RULE_KEYS)))
    return int(v or 1)


def set_policy(db: Session, values: dict[str, Any], user_id: int | None) -> int:
    """Ghi nhiều khóa một lúc; trả về rule_version mới. Caller tự commit."""
    unknown = set(values) - set(DEFAULT_POLICY)
    if unknown:
        raise ValueError(f"Khóa cấu hình không hợp lệ: {', '.join(sorted(unknown))}")
    new_version = rule_version(db) + 1
    for key, value in values.items():
        if key in NON_RULE_KEYS:
            continue
        row = db.get(PolicyConfig, key)
        if row is None:
            row = PolicyConfig(key=key)
            db.add(row)
        row.value = value
        row.rule_version = new_version
        row.updated_by = user_id
        row.updated_at = utcnow()
    db.flush()
    return new_version


def gallery_version(db: Session) -> int:
    row = db.get(PolicyConfig, "gallery_version")
    return int(row.value) if row else 0


def bump_gallery_version(db: Session) -> int:
    """Tăng gallery_version một cách nguyên tử. Caller tự commit."""
    row = db.get(PolicyConfig, "gallery_version", with_for_update=True)
    if row is None:
        row = PolicyConfig(key="gallery_version", value=1, rule_version=0)
        db.add(row)
        db.flush()
        return 1
    row.value = int(row.value) + 1
    row.updated_at = utcnow()
    db.flush()
    return row.value


def school_tz(policy: dict[str, Any]) -> tzinfo:
    """Múi giờ tính ngày điểm danh: mặc định theo cấu hình của máy tính ("system"), hoặc tên múi giờ IANA."""
    name = policy.get("timezone") or DEFAULT_POLICY["timezone"]
    if name == "system":
        return datetime.now().astimezone().tzinfo or ZoneInfo("UTC")
    return ZoneInfo(name)


def school_date_of(ts: datetime, policy: dict[str, Any]) -> date:
    return ts.astimezone(school_tz(policy)).date()


def today(policy: dict[str, Any]) -> date:
    return school_date_of(utcnow(), policy)
