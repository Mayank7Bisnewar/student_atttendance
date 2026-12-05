from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.core.firebase_auth import current_account, firebase_identity
router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])


class StudentRegistration(BaseModel):
    name: str = Field(min_length=1)
    roll_no: str = Field(min_length=1)
    class_name: str = Field(min_length=1)
    department: str | None = None


def _account_response(account: dict[str, Any]) -> dict[str, Any]:
    response = {
        "id": account["id"],
        "email": account["email"],
        "name": account["name"],
        "role": account["role"],
    }
    if "department" in account:
        response["department"] = account["department"]
    return response


@router.get("/session")
async def session(account: dict[str, Any] = Depends(current_account)) -> dict[str, str]:
    return _account_response(account)


@router.post("/register/student", status_code=status.HTTP_201_CREATED)
async def register_student(
    request: Request,
    payload: StudentRegistration,
    claims: dict[str, Any] = Depends(firebase_identity),
) -> dict[str, str]:
    email = claims["email"]
    database = request.app.state.database
    accounts = await database.find_accounts_by_email(email)
    if accounts:
        student = next(
            (account for account in accounts if account.get("role") == "student"),
            None,
        )
        if student is not None and len(accounts) == 1:
            return _account_response(student)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account already exists for this email",
        )

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Your school email has not been approved for student access",
    )
