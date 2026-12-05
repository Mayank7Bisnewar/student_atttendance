from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings

bearer_auth = HTTPBearer(auto_error=False)


def email_matches(account: dict[str, Any], email: str) -> bool:
    account_email = account.get("email")
    return isinstance(account_email, str) and account_email.casefold() == email.casefold()


def verify_firebase_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    if not settings.firebase_project_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Firebase authentication is not configured",
        )

    try:
        import firebase_admin
        from firebase_admin import auth, exceptions
        from google.auth.exceptions import DefaultCredentialsError
    except ImportError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Firebase Admin SDK is not installed",
        ) from error

    try:
        app = firebase_admin.get_app()
    except ValueError:
        try:
            app = firebase_admin.initialize_app(
                options={"projectId": settings.firebase_project_id}
            )
        except (DefaultCredentialsError, ValueError) as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Firebase Admin credentials are not configured",
            ) from error

    try:
        return auth.verify_id_token(token, app=app, check_revoked=True)
    except DefaultCredentialsError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Firebase Admin credentials are not configured",
        ) from error
    except exceptions.FirebaseError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Firebase ID token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Firebase ID token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error


def firebase_identity(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_auth),
) -> dict[str, Any]:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer token required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    claims = verify_firebase_token(credentials.credentials)
    email = claims.get("email")
    if not email or claims.get("email_verified") is not True:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A verified Firebase email is required",
        )
    return claims


async def current_account(
    request: Request, claims: dict[str, Any] = Depends(firebase_identity)
) -> dict[str, Any]:
    email = claims["email"]
    accounts = await request.app.state.database.find_accounts_by_email(email)
    if not accounts:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No account is assigned to this email",
        )
    if len(accounts) > 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="More than one account is assigned to this email",
        )
    return accounts[0]


def require_admin(account: dict[str, Any] = Depends(current_account)) -> dict[str, Any]:
    if account.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required",
        )
    return account


def require_admin_or_hod(
    account: dict[str, Any] = Depends(current_account),
) -> dict[str, Any]:
    if account.get("role") not in {"admin", "hod"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator or HOD access required",
        )
    return account


def require_student_roster_access(
    account: dict[str, Any] = Depends(current_account),
) -> dict[str, Any]:
    if account.get("role") not in {"admin", "hod", "teacher"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Staff access required",
        )
    return account


def require_teacher_or_admin(
    account: dict[str, Any] = Depends(current_account),
) -> dict[str, Any]:
    if account.get("role") not in {"admin", "teacher"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Teacher or administrator access required",
        )
    return account


def require_teacher(
    account: dict[str, Any] = Depends(current_account),
) -> dict[str, Any]:
    if account.get("role") != "teacher":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Teacher access required",
        )
    return account


def require_attendance_viewer(
    account: dict[str, Any] = Depends(current_account),
) -> dict[str, Any]:
    if account.get("role") not in {"admin", "hod", "teacher"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Staff attendance access required",
        )
    return account


def require_student(account: dict[str, Any] = Depends(current_account)) -> dict[str, Any]:
    if account.get("role") != "student":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Student access required",
        )
    return account
