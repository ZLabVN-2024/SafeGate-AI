import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["admin", "gate_staff", "viewer"]
PersonType = Literal["student", "staff"]
VehicleClass = Literal["bicycle", "electric_bike", "motorcycle"]
Result = Literal["pass", "fail", "unknown"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginIn(BaseModel):
    username: str
    password: str


class UserIn(BaseModel):
    username: str
    password: str = Field(min_length=6)
    role: Role


class UserUpdate(BaseModel):
    password: str | None = Field(default=None, min_length=6)
    role: Role | None = None
    is_active: bool | None = None


class UserOut(ORM):
    user_id: int
    username: str
    role: str
    is_active: bool


class ClassIn(BaseModel):
    name: str
    school_year: str


class ClassOut(ORM):
    class_id: int
    name: str
    school_year: str


class PersonIn(BaseModel):
    person_type: PersonType = "student"
    code: str
    full_name: str
    class_id: int | None = None
    is_active: bool = True
    birth_date: date | None = None
    position: str | None = Field(None, max_length=100)


class PersonUpdate(BaseModel):
    person_type: PersonType | None = None
    code: str | None = None
    full_name: str | None = None
    class_id: int | None = None
    is_active: bool | None = None
    birth_date: date | None = None
    position: str | None = Field(None, max_length=100)


class PersonOut(ORM):
    person_id: int
    person_type: str
    code: str
    full_name: str
    class_id: int | None
    class_name: str | None = None
    is_active: bool
    face_count: int = 0
    vehicle_count: int = 0
    birth_date: date | None = None
    position: str | None = None


class FaceOut(ORM):
    embedding_id: int
    person_id: int
    model_version: str
    quality_score: float
    is_active: bool
    created_at: datetime
    source_image_path: str = ""
    source: str = "upload"  # upload | gate (ảnh chụp tại chốt)


class ClusterEnrollIn(BaseModel):
    event_ids: list[str] = Field(min_length=1, max_length=500)
    person_id: int | None = None  # gán cho người có sẵn; không có thì tạo mới từ full_name + class_id
    full_name: str | None = None
    person_type: PersonType = "student"  # staff = thầy cô / nhân viên (không cần lớp, luôn hợp lệ)
    class_id: int | None = None
    position: str | None = Field(None, max_length=100)
    birth_date: date | None = None
    max_images: int = Field(8, ge=3, le=15)


class EventEnrollIn(BaseModel):
    person_id: int
    reason: str = Field("Đăng ký FaceID từ ảnh chụp tại chốt", min_length=3)


class VehicleIn(BaseModel):
    vehicle_class: VehicleClass
    engine_cc: int | None = None
    plate_number: str | None = None
    is_active: bool = True


class VehicleUpdate(BaseModel):
    vehicle_class: VehicleClass | None = None
    engine_cc: int | None = None
    plate_number: str | None = None
    is_active: bool | None = None


class VehicleOut(ORM):
    vehicle_id: int
    person_id: int
    vehicle_class: str
    engine_cc: int | None
    plate_number: str | None
    image_path: str | None
    is_active: bool
    verified_by: int | None
    verified_at: datetime | None


class CameraIn(BaseModel):
    camera_id: str
    gate_name: str
    source_uri: str
    config: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class CameraUpdate(BaseModel):
    gate_name: str | None = None
    source_uri: str | None = None
    config: dict[str, Any] | None = None
    is_active: bool | None = None


class CameraOut(ORM):
    camera_id: str
    gate_name: str
    source_uri: str
    config: dict[str, Any]
    is_active: bool


class Candidate(BaseModel):
    person_id: int
    score: float


class EventIn(BaseModel):
    """Event do gateway gửi lên (phần JSON 'meta' của request multipart)."""

    event_id: uuid.UUID
    camera_id: str
    track_id: str
    occurred_at: datetime
    person_id: int | None = None
    face_status: Literal["pass", "unknown"] = "unknown"
    face_confidence: float | None = None
    candidates: list[Candidate] = Field(default_factory=list)
    observations: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    model_version: str = "unknown"


class HeartbeatIn(BaseModel):
    gateway_id: str
    gallery_version: int
    camera_ids: list[str] = Field(default_factory=list)
    stats: dict[str, Any] = Field(default_factory=dict)


class EventCorrectionIn(BaseModel):
    person_id: int | None  # None = đánh dấu lại là unknown
    reason: str = Field(min_length=3)


class ViolationCorrectionIn(BaseModel):
    result: Result
    reason: str = Field(min_length=3)


class PolicyUpdate(BaseModel):
    values: dict[str, Any]


class AttendanceRow(BaseModel):
    person_id: int
    code: str
    full_name: str
    class_name: str | None
    present: bool
    first_in_at: datetime | None
    first_in_event_id: str | None
    last_at: datetime | None = None


class StatsQuery(BaseModel):
    date_from: date
    date_to: date
