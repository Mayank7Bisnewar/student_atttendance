import asyncio
import os
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.core.database import AsyncMongoClient, Database, DuplicateRecordError


MONGODB_TEST_URL = os.getenv("MONGODB_TEST_URL")
pytestmark = pytest.mark.skipif(
    not MONGODB_TEST_URL,
    reason="Set MONGODB_TEST_URL to run MongoDB integration tests",
)


def test_legacy_accounts_migrate_and_indexes_are_created() -> None:
    async def run() -> None:
        db_name = f"attendance_migration_test_{uuid4().hex}"
        client = AsyncMongoClient(MONGODB_TEST_URL, tz_aware=True)
        database = Database(
            Settings(
                database_mode="mongodb",
                mongodb_url=MONGODB_TEST_URL,
                db_name=db_name,
            )
        )
        try:
            await client.admin.command("ping")
            mongo_db = client[db_name]
            await mongo_db["admins"].insert_one(
                {"id": "admin-legacy", "name": "Admin", "email": " ADMIN@example.com "}
            )
            await mongo_db["teachers"].insert_one(
                {
                    "id": "teacher-legacy",
                    "name": "Teacher",
                    "email": "teacher@example.com",
                }
            )
            await mongo_db["students"].insert_one(
                {
                    "id": "student-legacy",
                    "name": "Student",
                    "email": "student@example.com",
                    "class_name": "CSE",
                    "roll_no": "42",
                    "face_embeddings": [[0.1, 0.2]],
                    "face_photo_paths": ["student-legacy/1.jpg"],
                }
            )

            await database.connect()

            admin = await database.find_one("admins", {"id": "admin-legacy"})
            teacher = await database.find_one("teachers", {"id": "teacher-legacy"})
            student = await database.find_one("students", {"id": "student-legacy"})
            assert admin and admin["role"] == "admin"
            assert admin["email_normalized"] == "admin@example.com"
            assert teacher and teacher["role"] == "teacher"
            assert student and student["role"] == "student"
            assert "face_embeddings" not in student
            enrollment = await database.find_one(
                "face_enrollments", {"student_id": "student-legacy"}
            )
            assert enrollment is not None
            assert enrollment["embeddings"] == [[0.1, 0.2]]
            assert enrollment["photo_paths"] == ["student-legacy/1.jpg"]
            assert await mongo_db["students"].count_documents({}) == 1

            accounts_indexes_cursor = await mongo_db["accounts"].list_indexes()
            accounts_indexes = {
                index["name"]: index async for index in accounts_indexes_cursor
            }
            assert accounts_indexes["uq_accounts_email"]["unique"] is True
            assert accounts_indexes["uq_student_class_roll"]["unique"] is True
            assert accounts_indexes["id_1"]["unique"] is True
            timetable_indexes_cursor = await mongo_db["timetables"].list_indexes()
            timetable_indexes = {
                index["name"]: index async for index in timetable_indexes_cursor
            }
            assert timetable_indexes["id_1"]["unique"] is True

            with pytest.raises(DuplicateRecordError):
                await database.insert(
                    "students",
                    {
                        "id": "student-duplicate",
                        "email": "ADMIN@example.com",
                        "class_name": "Other",
                        "roll_no": "100",
                    },
                )

            await database.close()
            await database.connect()
            assert len(await database.find_many("accounts")) == 3
            assert await mongo_db["face_enrollments"].count_documents({}) == 1
        finally:
            await database.close()
            await client.drop_database(db_name)
            await client.close()

    asyncio.run(run())


def test_conflicting_legacy_accounts_fail_startup_without_deleting_source() -> None:
    async def run() -> None:
        db_name = f"attendance_migration_test_{uuid4().hex}"
        client = AsyncMongoClient(MONGODB_TEST_URL, tz_aware=True)
        database = Database(
            Settings(
                database_mode="mongodb",
                mongodb_url=MONGODB_TEST_URL,
                db_name=db_name,
            )
        )
        try:
            await client.admin.command("ping")
            mongo_db = client[db_name]
            await mongo_db["admins"].insert_one(
                {"id": "admin-legacy", "name": "Admin", "email": "same@example.com"}
            )
            await mongo_db["students"].insert_one(
                {
                    "id": "student-legacy",
                    "name": "Student",
                    "email": " SAME@example.com ",
                    "class_name": "CSE",
                    "roll_no": "42",
                }
            )

            with pytest.raises(
                RuntimeError, match="MongoDB startup or schema migration failed"
            ) as error:
                await database.connect()
            assert "Duplicate account email during migration" in str(error.value.__cause__)
            assert await mongo_db["admins"].count_documents({}) == 1
            assert await mongo_db["students"].count_documents({}) == 1
            assert await mongo_db["accounts"].count_documents({}) == 1
        finally:
            await database.close()
            await client.drop_database(db_name)
            await client.close()

    asyncio.run(run())
