"""개인정보, 식단 설정, 냉장고 초대와 소비 통계 API."""

from datetime import date
from pathlib import Path
import sqlite3
from typing import Annotated, Literal

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from modules.auth.router import normalized_email
from modules.profile.consumption import consumption_summary, statistics_summary
from shared.account_db import account_db
from shared.account_session import current_user

from shared.supabase_account import SupabaseUser, call

router = APIRouter(prefix="/api/profile", tags=["profile"])
UserID = Annotated[int | SupabaseUser, Depends(current_user)]


class ProfileUpdate(BaseModel):
    name: Annotated[str, Field(max_length=40)]
    email: Annotated[str, Field(max_length=254)]
    birth: date | None = None
    constitution: Annotated[str | None, Field(max_length=40)] = None
    height: Annotated[float | None, Field(ge=50, le=250)] = None
    weight: Annotated[float | None, Field(ge=10, le=300)] = None
    diet: Literal[
        "일반 식단", "한식", "일식", "중식", "고단백 식단", "저탄수 식단",
        "저염 식단", "간편 식단", "비건 식단", "유제품·달걀 허용 채식",
        "채소 중심 식단",
    ] = "일반 식단"
    allergy: Annotated[str | None, Field(max_length=80)] = None
    allergy_status: Literal["yes", "no"] | None = None
    excluded_ingredients: Annotated[str | None, Field(max_length=80)] = None
    shared: bool = False


class InviteTarget(BaseModel):
    email: Annotated[str, Field(min_length=3, max_length=254)]


@router.get("/status", summary="마이페이지 모듈 연결 확인")
def module_status() -> dict[str, str]:
    return {"module": "profile", "status": "ok"}


@router.get("/screen", include_in_schema=False)
def profile_screen() -> FileResponse:
    return FileResponse(Path(__file__).with_name("account.html"), media_type="text/html; charset=utf-8")


@router.get("/me")
def read_profile(user_id: UserID) -> dict:
    if isinstance(user_id, SupabaseUser):
        rows = call(user_id.config, "/rest/v1/profiles?select=id,email&id=eq."+user_id.id,
                    token=user_id.access_token)
        if not rows:
            raise HTTPException(404, "Supabase 프로필을 찾을 수 없어요.")
        profile = user_id.rpc("aimeal_profile")
        profile.update(rows[0])
        return profile
    with account_db() as db:
        profile = dict(db.execute(
            """SELECT name, email, birth, constitution, height, weight, diet,
                      allergy, allergy_status, excluded_ingredients, shared
               FROM account_users WHERE id = ?""", (user_id,)
        ).fetchone())
        profile["shared"] = bool(profile["shared"])
        profile["consumption"] = consumption_summary(db, user_id)
        profile["consumption_statistics"] = statistics_summary(db, user_id)
    return profile


@router.put("/me")
def update_profile(data: ProfileUpdate, user_id: UserID, request: Request) -> dict:
    name = data.name.strip()
    email = normalized_email(data.email)
    if not name:
        raise HTTPException(422, "닉네임을 입력해 주세요.")
    if data.birth and data.birth > date.today():
        raise HTTPException(422, "생년월일을 확인해 주세요.")
    if isinstance(user_id, SupabaseUser):
        if data.allergy_status == "yes" and not (data.allergy or "").strip():
            raise HTTPException(422, "알레르기가 있는 음식을 입력해 주세요.")
        profile = user_id.rpc("aimeal_save_profile", p_changes=data.model_dump(mode="json", exclude_unset=True))
        if email != user_id.email.casefold():
            # 변경 확인 메일 링크도 에이밀 로그인 화면으로 돌아오게 (Supabase Redirect URLs에 있어야 함)
            back = quote(str(request.base_url) + "api/profile/screen", safe="")
            updated = call(user_id.config, "/auth/v1/user?redirect_to=" + back, method="PUT",
                           body={"email": email}, token=user_id.access_token)
            profile["email_change_pending"] = updated.get("email", "").casefold() != email
        return profile
    try:
        with account_db() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute(
                "SELECT allergy_status, allergy, excluded_ingredients FROM account_users WHERE id = ?",
                (user_id,),
            ).fetchone()
            fields = data.model_fields_set
            status = data.allergy_status if "allergy_status" in fields else current["allergy_status"]
            allergy = ((data.allergy or "").strip() or None) if "allergy" in fields else current["allergy"]
            exclusions = (
                (data.excluded_ingredients or "").strip() or None
                if "excluded_ingredients" in fields else current["excluded_ingredients"]
            )
            if status == "yes" and not allergy:
                raise HTTPException(422, "알레르기가 있는 음식을 입력해 주세요.")
            if status == "no":
                allergy = None
            db.execute(
                """UPDATE account_users SET name = ?, email = ?, birth = ?, constitution = ?,
                   height = ?, weight = ?, diet = ?, allergy = ?, allergy_status = ?,
                   excluded_ingredients = ?, shared = ? WHERE id = ?""",
                (name, email, data.birth.isoformat() if data.birth else None,
                 data.constitution.strip() if data.constitution else None,
                 data.height, data.weight, data.diet, allergy, status,
                 exclusions, data.shared, user_id),
            )
    except sqlite3.IntegrityError as error:
        detail = "이미 사용 중인 닉네임이에요." if str(error) == "aimeal_nickname_in_use" else "이미 사용 중인 이메일이에요."
        raise HTTPException(409, detail) from None
    return read_profile(user_id)


def _candidate(db: sqlite3.Connection, email: str, owner_id: int) -> sqlite3.Row:
    target = db.execute(
        "SELECT id, name FROM account_users WHERE email = ? AND email_verified = 1", (email,),
    ).fetchone()
    if target is None:
        raise HTTPException(404, "해당 이메일의 사용자를 찾을 수 없어요.")
    if target["id"] == owner_id:
        raise HTTPException(422, "내 계정에는 초대를 보낼 수 없어요.")
    return target


@router.post("/invitations/lookup")
def lookup_user(data: InviteTarget, user_id: UserID) -> dict:
    email = normalized_email(data.email)
    if isinstance(user_id, SupabaseUser):
        return user_id.rpc("aimeal_invitation_target_by_email", p_email=email)
    with account_db() as db:
        target = _candidate(db, email, user_id)
        duplicate = db.execute(
            """SELECT 1 FROM refrigerator_invitations
               WHERE owner_id = ? AND recipient_id = ? AND status IN ('pending', 'accepted')""",
            (user_id, target["id"]),
        ).fetchone()
    if duplicate:
        raise HTTPException(409, "이미 구성원이거나 초대 대기 중이에요.")
    return {"name": target["name"]}


@router.post("/invitations", status_code=201)
def send_invite(data: InviteTarget, user_id: UserID) -> dict:
    email = normalized_email(data.email)
    if isinstance(user_id, SupabaseUser):
        return user_id.rpc("aimeal_invite_by_email", p_email=email)
    with account_db() as db:
        db.execute("BEGIN IMMEDIATE")
        target = _candidate(db, email, user_id)
        invite = db.execute(
            """INSERT INTO refrigerator_invitations (owner_id, recipient_id, status)
               VALUES (?, ?, 'pending')
               ON CONFLICT(owner_id, recipient_id) WHERE status IN ('pending', 'accepted')
               DO NOTHING
               RETURNING id, status""",
            (user_id, target["id"]),
        ).fetchone()
        if not invite:
            raise HTTPException(409, "이미 구성원이거나 초대 대기 중이에요.")
    return dict(invite)


@router.get("/members")
def read_members(user_id: UserID) -> dict:
    if isinstance(user_id, SupabaseUser):
        return user_id.rpc("aimeal_members")
    with account_db() as db:
        sent = db.execute(
            """SELECT i.id, i.status, u.name
               FROM refrigerator_invitations i JOIN account_users u ON u.id = i.recipient_id
               WHERE i.owner_id = ? AND i.status IN ('pending', 'accepted') ORDER BY i.id DESC""",
            (user_id,),
        ).fetchall()
        received = db.execute(
            """SELECT i.id, i.status, u.name
               FROM refrigerator_invitations i JOIN account_users u ON u.id = i.owner_id
               WHERE i.recipient_id = ? AND i.status IN ('pending', 'accepted') ORDER BY i.id DESC""",
            (user_id,),
        ).fetchall()
    return {"sent": [dict(row) for row in sent], "received": [dict(row) for row in received]}


@router.get("/members/{invitation_id}")
def member_profile(invitation_id: int, user_id: UserID) -> dict:
    if isinstance(user_id, SupabaseUser):
        return user_id.rpc("aimeal_member", p_invitation=invitation_id)
    with account_db() as db:
        member = db.execute(
            """SELECT u.name,
                      CASE WHEN u.id = i.owner_id THEN '소유자' ELSE '구성원' END AS role
               FROM refrigerator_invitations i JOIN account_users u
                 ON u.id = CASE WHEN i.owner_id = ? THEN i.recipient_id ELSE i.owner_id END
               WHERE i.id = ? AND ? IN (i.owner_id, i.recipient_id) AND i.status = 'accepted'""",
            (user_id, invitation_id, user_id),
        ).fetchone()
    if not member:
        raise HTTPException(404, "구성원을 찾을 수 없어요.")
    return dict(member)


@router.post("/invitations/{invitation_id}/{action}")
def update_invite(
    invitation_id: int, action: Literal["accept", "decline", "cancel"], user_id: UserID
) -> dict:
    if isinstance(user_id, SupabaseUser):
        return user_id.rpc("aimeal_respond_invitation", p_invitation=invitation_id, p_action=action)
    statuses = {"accept": "accepted", "decline": "declined", "cancel": "cancelled"}
    with account_db() as db:
        updated = db.execute(
            """UPDATE refrigerator_invitations SET status = ?
               WHERE id = ? AND status = 'pending'
                 AND ((? = 'cancel' AND owner_id = ?)
                   OR (? IN ('accept', 'decline') AND recipient_id = ?))
               RETURNING id, status""",
            (statuses[action], invitation_id, action, user_id, action, user_id),
        ).fetchone()
    if not updated:
        raise HTTPException(404, "처리할 수 있는 초대를 찾을 수 없어요.")
    return dict(updated)
