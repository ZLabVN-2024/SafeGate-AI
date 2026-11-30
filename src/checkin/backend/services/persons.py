"""Xóa hẳn một người khỏi CSDL: khuôn mặt (FaceID), xe, điểm danh và (tùy chọn) lịch sử lượt vào."""

import logging
from dataclasses import dataclass, field

from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.orm import Session

from checkin.backend.models import (
    DailyAttendance,
    FaceEmbedding,
    GateEvent,
    ManualCorrection,
    Person,
    StudentVehicle,
    Violation,
)
from checkin.backend.services.policy import bump_gallery_version
from checkin.config import get_settings

log = logging.getLogger(__name__)


@dataclass
class DeleteResult:
    faces: int = 0
    vehicles: int = 0
    attendance: int = 0
    events_deleted: int = 0
    events_unlinked: int = 0
    files: list[str] = field(default_factory=list)  # đường dẫn tương đối trong data/, xóa sau khi commit

    def summary(self) -> dict[str, int]:
        return {
            "faces": self.faces,
            "vehicles": self.vehicles,
            "attendance": self.attendance,
            "events_deleted": self.events_deleted,
            "events_unlinked": self.events_unlinked,
        }


def delete_person(db: Session, person: Person, delete_events: bool = False) -> DeleteResult:
    """Xóa người và mọi dữ liệu gắn với người đó (chưa commit).

    delete_events=False: giữ các lượt vào để thống kê toàn trường không đổi, nhưng gỡ tên (lượt thành "không xác
    định", bỏ kết quả vi phạm gắn với người này). delete_events=True: xóa luôn lượt vào, vi phạm, ảnh bằng chứng.
    """
    pid = person.person_id
    res = DeleteResult()

    faces = db.scalars(select(FaceEmbedding).where(FaceEmbedding.person_id == pid)).all()
    res.faces = len(faces)
    res.files += [f.source_image_path for f in faces if f.source_image_path]
    vehicles = db.scalars(select(StudentVehicle).where(StudentVehicle.person_id == pid)).all()
    res.vehicles = len(vehicles)
    res.files += [v.image_path for v in vehicles if v.image_path]

    res.attendance = db.execute(delete(DailyAttendance).where(DailyAttendance.person_id == pid)).rowcount or 0
    db.execute(delete(FaceEmbedding).where(FaceEmbedding.person_id == pid))
    db.execute(delete(StudentVehicle).where(StudentVehicle.person_id == pid))

    events = db.scalars(select(GateEvent).where(GateEvent.person_id == pid)).unique().all()
    event_ids = [e.event_id for e in events]
    if event_ids:
        vio_ids = [str(v) for v in db.scalars(select(Violation.violation_id).where(Violation.event_id.in_(event_ids)))]
        db.execute(delete(Violation).where(Violation.event_id.in_(event_ids)))
        if delete_events:
            db.execute(
                delete(ManualCorrection).where(
                    or_(
                        and_(
                            ManualCorrection.target_type == "event",
                            ManualCorrection.target_id.in_([str(i) for i in event_ids]),
                        ),
                        and_(ManualCorrection.target_type == "violation", ManualCorrection.target_id.in_(vio_ids)),
                    )
                )
            )
            # lượt đầu trong ngày của người khác không bao giờ trỏ tới lượt của người này, nhưng chặn cho chắc
            db.execute(delete(DailyAttendance).where(DailyAttendance.first_in_event_id.in_(event_ids)))
            for e in events:
                res.files += [p for p in (e.evidence or {}).values() if isinstance(p, str)]
            db.execute(delete(GateEvent).where(GateEvent.event_id.in_(event_ids)))
            res.events_deleted = len(event_ids)
        else:
            db.execute(
                update(GateEvent)
                .where(GateEvent.event_id.in_(event_ids))
                .values(person_id=None, face_status="unknown")
                .execution_options(synchronize_session=False)
            )
            res.events_unlinked = len(event_ids)

    for e in events:  # đã sửa/xóa bằng câu lệnh hàng loạt: bỏ bản trong session để flush không đụng lại
        for obj in (*e.violations, e):
            if obj in db:
                db.expunge(obj)
    for obj in (*faces, *vehicles):
        if obj in db:
            db.expunge(obj)
    db.delete(person)
    if res.faces:
        bump_gallery_version(db)  # trạm tải lại gallery, không còn nhận ra người đã xóa
    db.flush()
    return res


def remove_files(rel_paths: list[str]) -> int:
    """Xóa file trong data/ (bỏ qua đường dẫn ra ngoài data/ hoặc không tồn tại)."""
    base = get_settings().data_dir.resolve()
    n = 0
    for rel in set(rel_paths):
        try:
            path = (base / rel).resolve()
            if path.is_relative_to(base) and path.is_file():
                path.unlink()
                n += 1
        except OSError as e:
            log.warning("Không xóa được %s: %s", rel, e)
    return n
