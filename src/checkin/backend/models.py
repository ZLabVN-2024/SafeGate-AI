"""Schema dữ liệu tối thiểu (mục 12 tài liệu thiết kế)."""

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from checkin.backend.db import Base, JsonType


def utcnow() -> datetime:
    return datetime.now(UTC)


TS = DateTime(timezone=True)


class SchoolClass(Base):
    __tablename__ = "classes"

    class_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    school_year: Mapped[str] = mapped_column(String(20))

    __table_args__ = (UniqueConstraint("name", "school_year"),)


class Person(Base):
    __tablename__ = "persons"

    person_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # student | staff (staff = thầy cô / nhân viên: nhận diện được là luôn hợp lệ, xem rules.is_exempt)
    person_type: Mapped[str] = mapped_column(String(10))
    code: Mapped[str] = mapped_column(String(50), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))
    class_id: Mapped[int | None] = mapped_column(ForeignKey("classes.class_id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TS, default=utcnow)
    birth_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Chức vụ / bộ môn của thầy cô, nhân viên (VD: "Giáo viên Toán", "Bảo vệ"); học sinh để trống
    position: Mapped[str | None] = mapped_column(String(100), nullable=True)

    school_class: Mapped[SchoolClass | None] = relationship(lazy="joined")


class FaceEmbedding(Base):
    __tablename__ = "face_embeddings"

    embedding_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("persons.person_id"), index=True)
    embedding: Mapped[bytes] = mapped_column(LargeBinary)  # float32, đã chuẩn hóa L2
    model_version: Mapped[str] = mapped_column(String(50))
    quality_score: Mapped[float] = mapped_column(Float)
    source_image_path: Mapped[str] = mapped_column(String(500))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TS, default=utcnow)


class StudentVehicle(Base):
    __tablename__ = "student_vehicles"

    vehicle_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("persons.person_id"), index=True)
    vehicle_class: Mapped[str] = mapped_column(String(20))  # bicycle | electric_bike | motorcycle
    engine_cc: Mapped[int | None] = mapped_column(Integer, nullable=True)
    plate_number: Mapped[str | None] = mapped_column(String(20), nullable=True)
    image_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.user_id"), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)


class Camera(Base):
    __tablename__ = "cameras"

    camera_id: Mapped[str] = mapped_column(String(50), primary_key=True)
    gate_name: Mapped[str] = mapped_column(String(100))
    source_uri: Mapped[str] = mapped_column(String(500))
    config: Mapped[dict] = mapped_column(JsonType, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Gateway(Base):
    """Trạng thái đồng bộ gallery của từng gateway (mục 2.6, 4.6)."""

    __tablename__ = "gateways"

    gateway_id: Mapped[str] = mapped_column(String(50), primary_key=True)
    gallery_version: Mapped[int] = mapped_column(Integer, default=0)
    last_seen_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    sync_requested_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    info: Mapped[dict] = mapped_column(JsonType, default=dict)


class GateEvent(Base):
    __tablename__ = "gate_events"

    event_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("persons.person_id"), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(TS)
    school_date: Mapped[date] = mapped_column(Date)
    direction: Mapped[str] = mapped_column(String(5), default="in")
    camera_id: Mapped[str] = mapped_column(ForeignKey("cameras.camera_id"))
    track_id: Mapped[str] = mapped_column(String(50))
    face_status: Mapped[str] = mapped_column(String(10))  # pass | unknown
    face_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    candidates: Mapped[list] = mapped_column(JsonType, default=list)
    evidence: Mapped[dict] = mapped_column(JsonType, default=dict)
    observations: Mapped[dict] = mapped_column(JsonType, default=dict)  # kết quả AI thô từ gateway
    metrics: Mapped[dict] = mapped_column(JsonType, default=dict)  # latency...
    model_version: Mapped[str] = mapped_column(String(100))
    rule_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(TS, default=utcnow)

    person: Mapped[Person | None] = relationship(lazy="joined")
    violations: Mapped[list["Violation"]] = relationship(lazy="selectin", order_by="Violation.violation_type")

    __table_args__ = (
        Index("ix_gate_events_date_person", "school_date", "person_id"),
        Index("ix_gate_events_camera_time", "camera_id", "occurred_at"),
    )


class DailyAttendance(Base):
    __tablename__ = "daily_attendance"

    person_id: Mapped[int] = mapped_column(ForeignKey("persons.person_id"), primary_key=True)
    school_date: Mapped[date] = mapped_column(Date, primary_key=True)
    first_in_event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("gate_events.event_id"))
    first_in_at: Mapped[datetime] = mapped_column(TS)


class Violation(Base):
    __tablename__ = "violations"

    violation_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("gate_events.event_id"), index=True)
    violation_type: Mapped[str] = mapped_column(String(10))  # uniform | vehicle | helmet
    result: Mapped[str] = mapped_column(String(10))  # pass | fail | unknown
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    detail: Mapped[dict] = mapped_column(JsonType, default=dict)
    evidence_path: Mapped[str | None] = mapped_column(String(500), nullable=True)

    __table_args__ = (UniqueConstraint("event_id", "violation_type"),)


class ManualCorrection(Base):
    __tablename__ = "manual_corrections"

    correction_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_type: Mapped[str] = mapped_column(String(10))  # event | violation
    target_id: Mapped[str] = mapped_column(String(50), index=True)
    value_before: Mapped[dict] = mapped_column(JsonType)
    value_after: Mapped[dict] = mapped_column(JsonType)
    reason: Mapped[str] = mapped_column(Text)
    corrected_by: Mapped[int] = mapped_column(ForeignKey("users.user_id"))
    corrected_at: Mapped[datetime] = mapped_column(TS, default=utcnow)


class User(Base):
    __tablename__ = "users"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))  # admin | gate_staff | viewer
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    audit_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.user_id"), nullable=True)
    action: Mapped[str] = mapped_column(String(50))
    object_type: Mapped[str] = mapped_column(String(50))
    object_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    detail: Mapped[dict] = mapped_column(JsonType, default=dict)
    at: Mapped[datetime] = mapped_column(TS, default=utcnow, index=True)


class Job(Base):
    __tablename__ = "jobs"

    job_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_type: Mapped[str] = mapped_column(String(20))  # tts | cleanup | ...
    payload: Mapped[dict] = mapped_column(JsonType, default=dict)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending|running|done|failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    run_at: Mapped[datetime] = mapped_column(TS, default=utcnow)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (Index("ix_jobs_status_run_at", "status", "run_at"),)


class PolicyConfig(Base):
    __tablename__ = "policy_config"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[object] = mapped_column(JsonType)
    rule_version: Mapped[int] = mapped_column(Integer, default=1)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.user_id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(TS, default=utcnow)
