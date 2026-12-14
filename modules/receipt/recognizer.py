"""영수증 OCR 연결 지점. 인식 결과는 사용자 확인 전까지 초안으로 남는다."""
import os
from dataclasses import dataclass, field
from datetime import date


class RecognizerUnavailable(Exception):
    """인식 엔진이 연결되지 않았거나 키가 없음."""


class RecognitionError(Exception):
    """엔진은 있으나 이 이미지를 읽지 못함."""


@dataclass
class RecognizedLine:
    raw_name: str | None
    quantity: float | None = None
    unit: str | None = None
    line_amount: int | None = None
    kind: str = "product"  # product | discount | fee
    ingredient: str | None = None  # LLM이 찾은 식재료 이름
    storage: str | None = None  # 이미지 AI가 고른 보관 방법 (냉장·냉동·실온)
    not_food: bool = False  # AI 재확인에서 '먹는 것 아님'이라고 답함 → 사전이 붙인 이름을 지움
    unsure: bool = False
    full_name: str | None = None  # 영수증 글자가 잘렸을 때 AI가 알려 준 전체 상품명 (matcher.completed_name으로 확인 후 사용)  # 수상한 이름인데 AI 재확인도 못 함 → 사전 이름을 넣지 않고 빈칸(제안 버튼으로 고름)


@dataclass
class RecognitionResult:
    engine: str
    store_raw: str | None = None
    purchased_on: date | None = None
    paid_total: int | None = None
    lines: list[RecognizedLine] = field(default_factory=list)


class ReceiptRecognizer:
    name = "base"

    def recognize(self, image: bytes, content_type: str) -> RecognitionResult:  # pragma: no cover - 인터페이스
        raise NotImplementedError


class UnconfiguredRecognizer(ReceiptRecognizer):
    name = "unconfigured"

    def recognize(self, image: bytes, content_type: str) -> RecognitionResult:
        raise RecognizerUnavailable(
            "영수증 자동 인식(OCR/AI)이 아직 연결되지 않았어요. 사진은 저장했으니 아래에서 직접 입력해 확인해 주세요."
        )


def get_recognizer() -> ReceiptRecognizer:
    """Local EasyOCR is the default; setting 'none' opts out."""
    engine = os.environ.get("RECEIPT_RECOGNIZER", "easyocr").strip().lower()
    if engine == "easyocr":
        from .easyocr_recognizer import EasyOCRRecognizer
        return EasyOCRRecognizer()
    return UnconfiguredRecognizer()
