"""EasyOCR Korean/English reading and conservative receipt/label candidates."""
import os
import re
import threading
from pathlib import Path
from shared.home_activity.common import Problem, require

_reader = None
_reading = threading.Lock()

def load_reader():
    global _reader
    if _reader is None:
        try:
            import easyocr
            import torch
            torch.set_num_threads(4)
            cache = Path(os.environ.get('AIMEAL_DATA_DIR', Path(__file__).resolve().parents[2]/'var'/'home_activity'))/'models'/'easyocr'
            cache = Path(os.environ.get('AIMEAL_OCR_MODEL_DIR', str(cache)))
            _reader = easyocr.Reader(['ko','en'], gpu=False, model_storage_directory=str(cache), verbose=False)
        except Exception as exc:
            raise Problem(503, '사진의 글자를 읽지 못했어요. 잠시 후 다시 시도하거나 품목을 직접 입력해 주세요.', 'OCR_UNAVAILABLE') from exc
    return _reader


def read_image(path):
    try:
        from PIL import Image, ImageOps
        import numpy as np
        with Image.open(path) as image:
            require(image.format in {'PNG','JPEG','WEBP'}, 'PNG·JPEG·WebP 이미지를 선택해 주세요.', 415)
            require(0 < image.width * image.height <= 25_000_000, '사진 해상도가 너무 커요. 2,500만 화소 이하로 줄여 주세요.', 413)
            image = ImageOps.exif_transpose(image).convert('RGB')
            image.thumbnail((2400,2400))
            return np.asarray(image)
    except Problem:
        raise
    except ImportError as exc:
        raise Problem(503, '이미지 인식 패키지를 설치해 주세요.', 'OCR_UNAVAILABLE') from exc
    except Exception as exc:
        raise Problem(422, '이미지 파일을 읽을 수 없어요. 다른 사진을 선택해 주세요.', 'INVALID_IMAGE') from exc


def ocr_image(path):
    require(_reading.acquire(blocking=False), '다른 이미지를 인식하고 있어요. 잠시 후 다시 시도해 주세요.', 429, 'OCR_BUSY')
    try:
        image = read_image(path)
        reader = load_reader()
        try:
            words = reader.readtext(image, detail=1, paragraph=False)
        except Exception as exc:
            raise Problem(503, '사진을 인식하지 못했어요. 선명한 사진으로 재시도하거나 품목을 직접 입력해 주세요.', 'OCR_FAILED') from exc
        rows = []
        for box, text, confidence in sorted(words, key=lambda word: sum(p[1] for p in word[0])/4):
            ys = [float(p[1]) for p in box]; xs = [float(p[0]) for p in box]
            center, height = (min(ys)+max(ys))/2, max(ys)-min(ys)
            row = next((row for row in rows if abs(row['y']-center) <= max(7, min(height,row['height'])*.5)), None)
            if row is None:
                row = {'y':center,'height':height,'words':[]}; rows.append(row)
            row['words'].append((min(xs),str(text)))
        text = '\n'.join(' '.join(word[1] for word in sorted(row['words'])) for row in rows)[:20000]
        require(bool(text.strip()), '글자를 찾지 못했어요. 글자가 선명하게 보이는 사진을 선택하거나 품목을 직접 입력해 주세요.', 422, 'NO_TEXT')
        return text, 'ko,en'
    finally:
        _reading.release()


def receipt_lines_to_items(raw):
    items = []
    excluded = re.compile('합계|총액|결제|카드|현금|부가세|과세|면세|사업자|전화|주소|할인|거스름|승인|포인트|제품명|상품명|품목명|수량|가격|판매가|내용량|제조|유통|소비|보관|영양|원재료|알레르기|영수증|마트')
    for line in raw.splitlines():
        line = line.strip()
        if excluded.search(line):
            continue
        match = re.fullmatch(r'([가-힣A-Za-z][가-힣A-Za-z0-9 ()·_-]{0,38}?)\s+(\d[\d,]*)\s+(\d+(?:\.\d+)?)\s+(\d[\d,]*)\s*원?', line)
        if match:
            name, price, amount, total = match.groups()
            if 0 < float(amount) <= 999999 and int(total.replace(',','')) <= 100000000:
                items.append(dict(name=name.strip(),amount=float(amount),unit='개',unitPrice=int(price.replace(',','')),total=int(total.replace(',','')),needsReview=True))
            continue
        # OCR may omit a small quantity column. Keep the final amount; quantity needs review.
        match = re.fullmatch(r'([가-힣A-Za-z][가-힣A-Za-z0-9 ()·_-]{0,38}?)\s+(\d[\d,]*)\s+(\d[\d,]*)\s*원?',line)
        if match and int(match[3].replace(',','')) <= 100000000:
            items.append(dict(name=match[1].strip(),amount=1,unit='개',total=int(match[3].replace(',','')),needsReview=True))
            continue
        # A line with a name and explicit won amount is a candidate; quantity is unverified.
        match = re.fullmatch(r'([가-힣A-Za-z][가-힣A-Za-z0-9 ()·_-]{0,38}?)\s+(\d[\d,]*)\s*원',line)
        if match and int(match[2].replace(',','')) <= 100000000:
            items.append(dict(name=match[1].strip(),amount=1,unit='개',total=int(match[2].replace(',','')),needsReview=True))
    if not items:
        # Explicit product-name labels only; net weight/nutrition/expiry are not purchase quantity.
        name = re.search(r'(?:제품명|상품명|품목명)\s*[:：]?\s*([^\n]{1,40})', raw)
        if name:
            qty = re.search(r'(?:구매\s*수량|수량)\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(개|모|팩|단|병|통|봉지|상자|캔|g|mL)?',raw)
            price = re.search(r'(?:판매가|판매가격|구매금액|금액|가격)\s*[:：]?\s*(\d[\d,]*)\s*원',raw)
            amount = float(qty[1]) if qty else 1
            total = int(price[1].replace(',','')) if price else None
            if 0 < amount <= 999999 and (total is None or total <= 100000000):
                items.append(dict(name=name[1].strip(),amount=amount,unit=(qty[2] if qty and qty[2] else '개'),total=total,needsReview=True))
    return items[:100]


if __name__ == '__main__':
    load_reader()
    print('EasyOCR Korean/English models ready.')
