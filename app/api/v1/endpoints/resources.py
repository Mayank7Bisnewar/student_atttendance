from datetime import datetime, timezone
from typing import Any, TypeVar

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from app.models.common import (
    Attendance, AttendanceCreate, Camera, CameraCreate, Course, CourseCreate,
    FaceAsset, Log, LogCreate, Session, SessionCreate, Student, StudentCreate,
    Teacher, TeacherCreate,
)

router = APIRouter(prefix="/api/v1")
ModelT = TypeVar("ModelT", bound=BaseModel)


def _store(request: Request, collection: str) -> dict[str, dict[str, Any]]:
    return request.app.state.database.collection(collection).documents


def _create(request: Request, collection: str, payload: ModelT) -> ModelT:
    data = payload.model_dump() if hasattr(payload, "model_dump") else payload.dict()
    if collection == "teachers":
        if data.get("password") and not data.get("password_hash"):
            from app.core.security import hash_password
            data["password_hash"] = hash_password(data["password"])
    _store(request, collection)[data["id"]] = data
    return payload


def _list(request: Request, collection: str, model: type[ModelT]) -> list[ModelT]:
    return [model(**item) for item in _store(request, collection).values()]


def _get(request: Request, collection: str, item_id: str, model: type[ModelT]) -> ModelT:
    item = _store(request, collection).get(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Resource not found")
    return model(**item)


def _delete(request: Request, collection: str, item_id: str) -> None:
    if _store(request, collection).pop(item_id, None) is None:
        raise HTTPException(status_code=404, detail="Resource not found")


def _update(request: Request, collection: str, item_id: str, payload: BaseModel, model: type[ModelT]) -> ModelT:
    current = _get(request, collection, item_id, model)
    updates = payload.model_dump(exclude_unset=True) if hasattr(payload, "model_dump") else payload.dict(exclude_unset=True)
    data = current.model_dump() if hasattr(current, "model_dump") else current.dict()
    data.update(updates)
    data["updated_at"] = datetime.utcnow()
    _store(request, collection)[item_id] = data
    return model(**data)


def register_crud(
    path: str,
    collection: str,
    model: type[ModelT],
    create_model: type[BaseModel],
    tag: str | None = None,
) -> None:
    tags = [tag] if tag else [collection.capitalize()]
    item_title = tag or collection.capitalize()

    @router.post(
        path,
        response_model=model,
        status_code=status.HTTP_201_CREATED,
        tags=tags,
        summary=f"Create {item_title}",
    )
    async def create(request: Request, payload: create_model) -> ModelT:  # type: ignore[valid-type]
        return _create(request, collection, model(**(payload.model_dump() if hasattr(payload, "model_dump") else payload.dict())))

    @router.get(
        path,
        response_model=list[model],  # type: ignore[valid-type]
        tags=tags,
        summary=f"List All {item_title}",
    )
    async def list_items(request: Request) -> list[ModelT]:
        return _list(request, collection, model)

    @router.get(
        f"{path}/{{item_id}}",
        response_model=model,
        tags=tags,
        summary=f"Get {item_title} by ID",
    )
    async def get_item(request: Request, item_id: str) -> ModelT:
        return _get(request, collection, item_id, model)

    @router.put(
        f"{path}/{{item_id}}",
        response_model=model,
        tags=tags,
        summary=f"Update {item_title}",
    )
    async def update(request: Request, item_id: str, payload: create_model) -> ModelT:  # type: ignore[valid-type]
        return _update(request, collection, item_id, payload, model)

    @router.delete(
        f"{path}/{{item_id}}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=tags,
        summary=f"Delete {item_title}",
    )
    async def delete(request: Request, item_id: str) -> None:
        _delete(request, collection, item_id)


register_crud("/students", "students", Student, StudentCreate, tag="Students")
register_crud("/teachers", "teachers", Teacher, TeacherCreate, tag="Teachers")
register_crud("/classes", "classes", Course, CourseCreate, tag="Classes")
register_crud("/cameras", "cameras", Camera, CameraCreate, tag="Cameras")
register_crud("/sessions", "sessions", Session, SessionCreate, tag="Sessions")
register_crud("/attendance", "attendance", Attendance, AttendanceCreate, tag="Attendance")
register_crud("/logs", "logs", Log, LogCreate, tag="Logs")


@router.get(
    "/students/{student_id}/gallery",
    tags=["Students"],
    summary="Get Student Face Gallery",
)
async def get_student_gallery(request: Request, student_id: str) -> dict[str, Any]:
    """Retrieve student baseline ERP photo and auto-harvested multi-angle face assets."""
    student = _get(request, "students", student_id, Student)
    return {
        "student_id": student.id,
        "name": student.name,
        "roll_no": student.roll_no,
        "class_name": student.class_name,
        "total_assets": len(student.assets),
        "assets": [a.model_dump() if hasattr(a, "model_dump") else a.dict() for a in student.assets],
    }


@router.post(
    "/students/{student_id}/assets",
    status_code=status.HTTP_201_CREATED,
    tags=["Students"],
    summary="Upload/Update Student Face Asset",
)
async def add_student_asset(request: Request, student_id: str, asset: FaceAsset) -> dict[str, Any]:
    """Append or replace an auto-harvested FaceAsset in the student's gallery."""
    student = _get(request, "students", student_id, Student)
    # Replace existing asset in the same slot if present, otherwise append
    new_assets = [a for a in student.assets if a.slot != asset.slot]
    new_assets.append(asset)
    student.assets = new_assets
    student_data = student.model_dump() if hasattr(student, "model_dump") else student.dict()
    student_data["updated_at"] = datetime.now(timezone.utc)
    _store(request, "students")[student_id] = student_data

    return {
        "status": "success",
        "student_id": student_id,
        "slot": asset.slot,
        "total_assets": len(new_assets),
    }