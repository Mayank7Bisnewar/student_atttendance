from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

try:
    from pymongo import ASCENDING, AsyncMongoClient
    from pymongo.errors import BulkWriteError, DuplicateKeyError
except ImportError:  # MongoDB remains optional when using the memory adapter.
    ASCENDING = None
    AsyncMongoClient = None  # type: ignore[assignment,misc]
    BulkWriteError = Exception
    DuplicateKeyError = Exception

from app.core.config import Settings


ROLE_COLLECTIONS = {
    "admins": "admin",
    "hods": "hod",
    "teachers": "teacher",
    "students": "student",
}
LEGACY_ACCOUNT_COLLECTIONS = {
    "admins": "admin",
    "hods": "hod",
    "teachers": "teacher",
    "students": "student",
}


class DuplicateRecordError(Exception):
    pass


class MemoryCollection:
    def __init__(self) -> None:
        self.documents: dict[str, dict[str, Any]] = {}


class Database:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client: Any = None
        self.database: Any = None
        self.memory: dict[str, MemoryCollection] = {}

    async def connect(self) -> None:
        if self.settings.database_mode == "memory":
            return
        if self.settings.database_mode != "mongodb":
            raise RuntimeError("DATABASE_MODE must be 'memory' or 'mongodb'")
        if AsyncMongoClient is None:
            raise RuntimeError("PyMongo Async is required when DATABASE_MODE=mongodb")

        self.client = AsyncMongoClient(
            self.settings.mongodb_url,
            serverSelectionTimeoutMS=500,
            tz_aware=True,
        )
        self.database = self.client[self.settings.db_name]
        try:
            await self.client.admin.command("ping")
            await self._migrate_legacy_accounts()
            await self._create_indexes()
        except Exception as error:
            await self.client.close()
            self.client = None
            self.database = None
            raise RuntimeError("MongoDB startup or schema migration failed") from error

    async def close(self) -> None:
        if self.client is not None:
            await self.client.close()
            self.client = None
            self.database = None

    def _collection_name(self, name: str) -> str:
        return "accounts" if name in ROLE_COLLECTIONS else name

    def _query(self, name: str, query: dict[str, Any]) -> dict[str, Any]:
        result = dict(query)
        role = ROLE_COLLECTIONS.get(name)
        if role:
            result["role"] = role
        return result

    def collection(self, name: str) -> Any:
        collection_name = self._collection_name(name)
        if self.database is not None:
            return self.database[collection_name]
        return self.memory.setdefault(collection_name, MemoryCollection())

    async def find_one(
        self, name: str, query: dict[str, Any]
    ) -> dict[str, Any] | None:
        collection = self.collection(name)
        query = self._query(name, query)
        if isinstance(collection, MemoryCollection):
            return next(
                (
                    document
                    for document in collection.documents.values()
                    if all(document.get(key) == value for key, value in query.items())
                ),
                None,
            )
        return await collection.find_one(query)

    async def find_many(
        self, name: str, query: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        collection = self.collection(name)
        query = self._query(name, query or {})
        if isinstance(collection, MemoryCollection):
            return [
                document
                for document in collection.documents.values()
                if all(document.get(key) == value for key, value in query.items())
            ]
        return [document async for document in collection.find(query)]

    async def find_accounts_by_email(self, email: str) -> list[dict[str, Any]]:
        normalized_email = email.strip().casefold()
        if self.database is None:
            accounts = await self.find_many("accounts")
            return [
                account
                for account in accounts
                if isinstance(
                    account.get("email_normalized") or account.get("email"), str
                )
                and (account.get("email_normalized") or account["email"]).casefold()
                == normalized_email
            ]
        return await self.find_many(
            "accounts", {"email_normalized": normalized_email}
        )

    async def insert(self, name: str, document: dict[str, Any]) -> None:
        collection = self.collection(name)
        stored = dict(document)
        if name in ROLE_COLLECTIONS:
            stored["role"] = ROLE_COLLECTIONS[name]
            email = stored.get("email")
            if email:
                stored["email"] = email.strip()
                stored["email_normalized"] = email.strip().casefold()
        if isinstance(collection, MemoryCollection):
            collection.documents[stored["id"]] = stored
            return
        try:
            await collection.insert_one(stored)
        except DuplicateKeyError as error:
            raise DuplicateRecordError from error

    async def insert_many(self, name: str, documents: list[dict[str, Any]]) -> None:
        collection = self.collection(name)
        stored_documents = []
        for document in documents:
            stored = dict(document)
            if name in ROLE_COLLECTIONS:
                stored["role"] = ROLE_COLLECTIONS[name]
                email = stored.get("email")
                if email:
                    stored["email"] = email.strip()
                    stored["email_normalized"] = email.strip().casefold()
            stored_documents.append(stored)

        if isinstance(collection, MemoryCollection):
            if any(document["id"] in collection.documents for document in stored_documents):
                raise DuplicateRecordError
            collection.documents.update(
                {document["id"]: document for document in stored_documents}
            )
            return
        try:
            await collection.insert_many(stored_documents, ordered=True)
        except DuplicateKeyError as error:
            raise DuplicateRecordError from error
        except BulkWriteError as error:
            write_errors = (error.details or {}).get("writeErrors", [])
            if any(item.get("code") == 11000 for item in write_errors):
                raise DuplicateRecordError from error
            raise

    async def replace(
        self, name: str, resource_id: str, document: dict[str, Any]
    ) -> bool:
        collection = self.collection(name)
        stored = dict(document)
        if name in ROLE_COLLECTIONS:
            stored["role"] = ROLE_COLLECTIONS[name]
            email = stored.get("email")
            if email:
                stored["email"] = email.strip()
                stored["email_normalized"] = email.strip().casefold()
        query = self._query(name, {"id": resource_id})
        if isinstance(collection, MemoryCollection):
            if resource_id not in collection.documents:
                return False
            existing = collection.documents[resource_id]
            if name in ROLE_COLLECTIONS and existing.get("role") != ROLE_COLLECTIONS[name]:
                return False
            collection.documents[resource_id] = stored
            return True
        try:
            result = await collection.replace_one(query, stored)
        except DuplicateKeyError as error:
            raise DuplicateRecordError from error
        return result.matched_count > 0

    async def delete(self, name: str, resource_id: str) -> bool:
        collection = self.collection(name)
        query = self._query(name, {"id": resource_id})
        if isinstance(collection, MemoryCollection):
            document = collection.documents.get(resource_id)
            if document is None or (
                name in ROLE_COLLECTIONS
                and document.get("role") != ROLE_COLLECTIONS[name]
            ):
                return False
            del collection.documents[resource_id]
            return True
        result = await collection.delete_one(query)
        return result.deleted_count > 0

    async def _migrate_legacy_accounts(self) -> None:
        """Copy old role collections into accounts without deleting their sources."""
        accounts = self.database["accounts"]
        enrollments = self.database["face_enrollments"]
        async for account in accounts.find(
            {"role": {"$in": list(ROLE_COLLECTIONS.values())}}
        ):
            email = account.get("email")
            if email:
                normalized = email.strip().casefold()
                await accounts.update_one(
                    {"_id": account["_id"]},
                    {"$set": {"email": email.strip(), "email_normalized": normalized}},
                )

        for collection_name, role in LEGACY_ACCOUNT_COLLECTIONS.items():
            async for legacy in self.database[collection_name].find({}):
                legacy.pop("_id", None)
                embeddings = legacy.pop("face_embeddings", [])
                photo_paths = legacy.pop("face_photo_paths", [])
                email = legacy.get("email")
                if email:
                    legacy["email"] = email.strip()
                    legacy["email_normalized"] = email.strip().casefold()
                legacy["role"] = role

                existing = await accounts.find_one({"id": legacy["id"]})
                if existing is None:
                    if legacy.get("email_normalized") and await accounts.find_one(
                        {"email_normalized": legacy["email_normalized"]}
                    ):
                        raise RuntimeError(
                            f"Duplicate account email during migration: {legacy['email']}"
                        )
                    await accounts.insert_one(legacy)
                elif existing.get("role") != role:
                    raise RuntimeError(
                        f"Account ID {legacy['id']} has conflicting roles"
                    )

                if role == "student" and (embeddings or photo_paths):
                    await enrollments.update_one(
                        {"student_id": legacy["id"]},
                        {
                            "$setOnInsert": {
                                "id": legacy["id"],
                                "student_id": legacy["id"],
                                "embeddings": embeddings,
                                "photo_paths": photo_paths,
                                "model_version": "legacy",
                            }
                        },
                        upsert=True,
                    )

    async def _create_indexes(self) -> None:
        """Create identity and attendance constraints before serving requests."""
        for name in (
            "accounts",
            "face_enrollments",
            "face_enrollment_challenges",
            "face_enrollment_flags",
            "face_enrollment_exceptions",
            "cameras",
            "sessions",
            "timetables",
            "academic_calendar",
            "attendance_slots",
            "attendance_evidence",
            "attendance",
        ):
            await self.database[name].create_index("id", unique=True)

        await self.database["accounts"].create_index(
            "email_normalized",
            unique=True,
            partialFilterExpression={"email_normalized": {"$type": "string"}},
            name="uq_accounts_email",
        )
        await self.database["accounts"].create_index(
            [("role", ASCENDING), ("class_name", ASCENDING), ("roll_no", ASCENDING)],
            unique=True,
            partialFilterExpression={"role": "student"},
            name="uq_student_class_roll",
        )
        await self.database["face_enrollments"].create_index(
            "student_id", unique=True, name="uq_face_enrollment_student"
        )
        await self.database["face_enrollment_challenges"].create_index(
            "expires_at", expireAfterSeconds=0, name="ttl_face_enrollment_challenges"
        )
        await self.database["sessions"].create_index(
            [("active", ASCENDING), ("starts_at", ASCENDING)],
            name="ix_sessions_active_start",
        )
        await self.database["attendance_slots"].create_index(
            [("session_id", ASCENDING), ("slot", ASCENDING)],
            unique=True,
            name="uq_session_slot",
        )
        await self.database["attendance_evidence"].create_index(
            [("session_id", ASCENDING), ("student_id", ASCENDING)],
            unique=True,
            name="uq_session_student_evidence",
        )
        await self.database["attendance"].create_index(
            [("session_id", ASCENDING), ("student_id", ASCENDING)],
            unique=True,
            name="uq_session_student_attendance",
        )

    async def advance_face_enrollment_challenge(
        self,
        challenge_id: str,
        student_id: str,
        step: int,
        photo_digest: str,
        now: datetime,
    ) -> bool:
        collection = self.collection("face_enrollment_challenges")
        query: dict[str, Any] = {
            "id": challenge_id,
            "student_id": student_id,
            "status": "active",
            "next_step": step,
            "expires_at": {"$gt": now},
        }
        if isinstance(collection, MemoryCollection):
            challenge = collection.documents.get(challenge_id)
            if challenge is None or any(
                challenge.get(key) != value
                for key, value in query.items()
                if key != "expires_at"
            ):
                return False
            if challenge["expires_at"] <= now:
                return False
            challenge["photo_digests"][step] = photo_digest
            challenge["next_step"] = step + 1
            return True
        result = await collection.update_one(
            query,
            {
                "$set": {f"photo_digests.{step}": photo_digest},
                "$inc": {"next_step": 1},
            },
        )
        return result.modified_count == 1

    async def consume_face_enrollment_challenge(
        self,
        challenge_id: str,
        student_id: str,
        photo_digests: list[str],
        now: datetime,
    ) -> bool:
        collection = self.collection("face_enrollment_challenges")
        query: dict[str, Any] = {
            "id": challenge_id,
            "student_id": student_id,
            "status": "active",
            "next_step": len(photo_digests),
            "photo_digests": photo_digests,
            "expires_at": {"$gt": now},
        }
        if isinstance(collection, MemoryCollection):
            challenge = collection.documents.get(challenge_id)
            if challenge is None or any(
                challenge.get(key) != value
                for key, value in query.items()
                if key != "expires_at"
            ):
                return False
            if challenge["expires_at"] <= now:
                return False
            challenge["status"] = "consumed"
            return True
        result = await collection.update_one(
            query, {"$set": {"status": "consumed"}}
        )
        return result.modified_count == 1


@asynccontextmanager
async def lifespan_database(settings: Settings) -> AsyncIterator[Database]:
    database = Database(settings)
    await database.connect()
    try:
        yield database
    finally:
        await database.close()