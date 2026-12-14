"""홈과 개별 기능에서 함께 쓰는 선택 냉장고. 쿠키 값도 서버에서 구성원을 검사합니다."""
from uuid import UUID

from fastapi import HTTPException, Request, Response

from shared.database import pooled

ACTIVE_FRIDGE_COOKIE = "aimeal_active_fridge"


def authorized_fridge(user_id: str, fridge_id: str) -> str:
    try:
        fid = str(UUID(str(fridge_id)))
    except (ValueError, TypeError):
        raise HTTPException(422, "냉장고 번호를 확인해 주세요.") from None
    with pooled() as conn:
        row = conn.execute("""SELECT f.id FROM public.fridges f
            JOIN public.fridge_members m ON m.fridge_id=f.id
            WHERE f.id=%s AND f.use_yn AND m.user_id=%s AND m.use_yn""", (fid, user_id)).fetchone()
    if row is None:
        raise HTTPException(404, "냉장고가 없거나 참여 권한이 없어요.")
    return fid


def remember_fridge(request: Request, response: Response, fid: str):
    response.set_cookie(ACTIVE_FRIDGE_COOKIE, fid, httponly=True, samesite="lax",
                        secure=request.url.scheme == "https", max_age=7 * 86400)
