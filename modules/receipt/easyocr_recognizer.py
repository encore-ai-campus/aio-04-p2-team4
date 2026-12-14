"""Conservative Korean receipt OCR using local EasyOCR.

OCR extracts visible text. When an LLM is configured it picks the products from
that text (the photo is never sent); otherwise the rules below do. Ambiguous merchant, quantities and totals remain
empty for the review screen; this module never confirms a purchase.
"""
from datetime import date
from contextlib import redirect_stdout
from io import BytesIO
import os
import re

from modules.shopping.sites import sites
from shared.llm import LLMUnavailable

from . import llm_extractor
from .recognizer import ReceiptRecognizer, RecognitionError, RecognizerUnavailable, RecognitionResult, RecognizedLine


_reader = None
_MONEY = re.compile(r"(?<![\da-zA-Z가-힣])(-?\d{1,3}(?:,\d{3})+|-?\d{3,8})(?:\s*원)?(?![\da-zA-Z가-힣])")
_DATE = re.compile(r"(20\d{2})[.\-/년 ]+([01]?\d)[.\-/월 ]+([0-3]?\d)")
_QTY = re.compile(r"(?<!\d)(\d+(?:\.\d+)?)\s*(개|팩|봉|병|캔|모|판|단|kg|g|L|ml)(?![가-힣a-zA-Z])")
_TOTAL = re.compile(r"^[합함]\s*계|총\s*(?:금액|액|합계)|결제\s*(?:금액|합계)|받을\s*금액|최종\s*금액")
_SKIP = re.compile(r"사업자|대표자|전화|주소|카드번호|승인번호|부가세|과세|면세|거스름돈|현금영수증|영수증번호|거래번호|고객센터")


def _reader_instance():
    global _reader
    if _reader is None:
        try:
            import easyocr
        except ImportError as error:
            raise RecognizerUnavailable("EasyOCR가 설치되지 않았어요. 서버에 OCR 선택 의존성을 설치해 주세요.") from error
        try:
            # EasyOCR's download progress uses block glyphs; Windows cp949
            # consoles cannot print them. Keep the server log quiet instead.
            with open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink):
                _reader = easyocr.Reader(["ko", "en"], gpu=False, verbose=False)
        except Exception as error:
            raise RecognizerUnavailable("OCR 모델을 준비하지 못했어요. 네트워크와 모델 설치 상태를 확인해 주세요.") from error
    return _reader


def _rows(detections) -> list[str]:
    fragments = []
    for box, text, confidence in detections:
        if confidence < 0.35 or not str(text).strip():
            continue
        x = min(point[0] for point in box)
        y = sum(point[1] for point in box) / len(box)
        height = max(point[1] for point in box) - min(point[1] for point in box)
        fragments.append((y, x, max(height, 10), str(text).strip()))
    fragments.sort()
    groups: list[list[tuple]] = []
    for fragment in fragments:
        if groups and abs(fragment[0] - groups[-1][0][0]) <= max(fragment[2], groups[-1][0][2]) * .55:
            groups[-1].append(fragment)
        else:
            groups.append([fragment])
    return [" ".join(piece[3] for piece in sorted(group, key=lambda p: p[1])) for group in groups]


def _parse_date(text: str) -> date | None:
    match = _DATE.search(text)
    if not match:
        return None
    try:
        return date(*(int(part) for part in match.groups()))
    except ValueError:
        return None


class EasyOCRRecognizer(ReceiptRecognizer):
    name = "easyocr"

    def read_rows(self, image: bytes) -> list[str]:
        """사진에서 읽은 글자를 줄 단위로"""
        try:
            import numpy as np
            from PIL import Image

            picture = Image.open(BytesIO(image)).convert("RGB")
            detections = _reader_instance().readtext(np.array(picture), detail=1, paragraph=False)
        except ImportError as error:
            raise RecognizerUnavailable("OCR 이미지 처리 패키지가 설치되지 않았어요.") from error
        except RecognizerUnavailable:
            raise
        except Exception as error:
            raise RecognitionError("사진에서 글자를 읽지 못했어요. 선명한 사진으로 다시 시도하거나 직접 입력해 주세요.") from error
        rows = _rows(detections)
        if not rows:
            raise RecognitionError("읽을 수 있는 글자가 없어요. 직접 입력해 주세요.")
        return rows

    def recognize(self, image: bytes, content_type: str) -> RecognitionResult:
        return self.from_rows(self.read_rows(image))

    def from_rows(self, rows: list[str]) -> RecognitionResult:
        """구매처·날짜·총액은 규칙으로, 상품은 LLM으로 찾음. LLM을 쓸 수 없으면 모두 규칙으로"""
        try:
            products = llm_extractor.extract(rows)
        except LLMUnavailable:
            products = []
        if not products:
            return self.parse_rows(rows)
        result = self.parse_rows(rows)
        result.engine, result.lines = "easyocr+llm", []
        by_row = {p.row: p for p in products}
        for index in range(products[0].row, min(products[-1].row + 3, len(rows))):
            if product := by_row.get(index):
                name = llm_extractor.printed_name(rows[index])
                unit = _QTY.search(name)
                result.lines.append(RecognizedLine(
                    raw_name=name, quantity=product.quantity, line_amount=product.amount, ingredient=product.ingredient,
                    unit=unit.group(2) if unit and unit.group(2) not in ("kg", "g", "L", "ml") else None))
                continue
            # 상품 사이의 할인·배송비 줄
            try:
                extra = self.parse_rows([rows[index]]).lines[0]
            except RecognitionError:
                continue
            if extra.kind != "product" and extra.line_amount:
                result.lines.append(extra)
        return result

    def parse_rows(self, rows: list[str]) -> RecognitionResult:
        result = RecognitionResult(engine=self.name)
        for text in rows:
            compact = re.sub(r"\s+", "", text).lower()
            if result.purchased_on is None:
                result.purchased_on = _parse_date(text)
            if result.store_raw is None and any(re.sub(r"\s+", "", alias).lower() in compact for alias, _ in sites.aliases()):
                result.store_raw = text
            money = [int(match.replace(",", "")) for match in _MONEY.findall(text)]
            if _TOTAL.search(text):
                if money:
                    result.paid_total = money[-1]
                continue
            if _SKIP.search(text) or _DATE.search(text):
                continue
            if not re.search(r"[가-힣a-zA-Z]", text) or result.store_raw == text:
                continue
            if re.search(r"할인|쿠폰|적립", text):
                result.lines.append(RecognizedLine(raw_name=text, line_amount=-abs(money[-1]) if money else None, kind="discount"))
                continue
            if re.search(r"배송비|배달비|봉투", text):
                result.lines.append(RecognizedLine(raw_name=text, line_amount=money[-1] if money else None, kind="fee"))
                continue
            if len(result.lines) >= 100:
                break
            name = _MONEY.sub(" ", text)
            name = re.sub(r"\s+", " ", name).strip(" -:·")
            if len(name) < 2:
                continue
            qty = _QTY.search(name)
            result.lines.append(RecognizedLine(raw_name=name, quantity=float(qty.group(1)) if qty else None,
                                               unit=qty.group(2) if qty else None,
                                               line_amount=money[-1] if money else None))
        if not result.lines:
            raise RecognitionError("상품 줄을 찾지 못했어요. 직접 입력해 주세요.")
        return result


def header_and_extras(text: str) -> tuple[RecognitionResult, list[RecognizedLine]]:
    """메인 OCR 원문에서 구매처·날짜·결제 총액과 할인 줄만 규칙으로 찾음 (LLM 호출 없음).
    상품 줄은 메인 인식 결과를 그대로 쓰므로 여기서는 찾지 않음."""
    result = RecognitionResult(engine="easyocr")
    extras: list[RecognizedLine] = []
    for row in text.splitlines():
        row = row.strip()
        if not row:
            continue
        compact = re.sub(r"\s+", "", row).lower()
        if result.purchased_on is None:
            result.purchased_on = _parse_date(row)
        if result.store_raw is None and any(re.sub(r"\s+", "", alias).lower() in compact for alias, _ in sites.aliases()):
            result.store_raw = row[:60]
        money = [int(m.replace(",", "")) for m in _MONEY.findall(row)]
        if _TOTAL.search(row):
            if money and 0 <= money[-1] <= 100_000_000:
                result.paid_total = money[-1]
            continue
        if money and re.search(r"할인|쿠폰", row) and len(extras) < 20:
            extras.append(RecognizedLine(raw_name=row[:100], line_amount=-abs(money[-1]), kind="discount"))
    return result, extras
