"""프로젝트 .env 설정. 키는 서버에서만 사용합니다."""
from pathlib import Path
import os
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env", override=False, encoding="utf-8-sig", interpolate=False)

RECOMMENDATION_LIMIT = 5
RECOMMENDATION_CANDIDATES = 15
# Active recommendation API uses standard IDs; the above limits belong to legacy helpers.
COVERAGE_RECOMMENDATION_LIMIT = 20
REQUESTED_RECOMMENDATION_LIMIT = 10
REQUESTED_FALLBACK_LIMIT = 5
# Names only: current dictionary/alias rows resolve all exclusion IDs at query time.
EXCLUDED_PANTRY_NAMES = (
    "물", "소금", "후추", "후춧가루", "흰후추", "설탕", "식초", "참기름", "식용유",
    "올리브유", "올리브오일", "깨", "참깨", "통깨", "맛술", "청주", "미림", "정종", "꿀",
)
# 사용자와 합의한 목록만 보유로 가정. 간장·고춧가루·장은 포함하지 않는다.
ASSUMED_PANTRY = (
    "소금", "후추", "설탕", "식초", "참기름", "식용유", "올리브유", "올리브오일",
    "깨", "맛술", "청주", "미림", "정종", "꿀", "물",
)

SOY_SAUCE_ALIASES = ("간장", "저염간장", "저염 간장")


def setting(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


class RecipeError(Exception):
    def __init__(self, message: str, status: int = 503):
        self.message, self.status = message, status
        super().__init__(message)
