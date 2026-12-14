"""One photo classification call, then the appropriate existing recognizer."""
from shared.home_activity.common import Problem
from modules.home.vision import recognize_ingredients
from modules.home.ocr import ocr_image, receipt_lines_to_items


def analyze_photo(path):
    result=recognize_ingredients(path,classify=True)
    kind=result['type']
    result['automatic']=True
    if kind in ('receipt','label'):
        label='영수증' if kind=='receipt' else '제품 라벨'
        try:
            raw,language=ocr_image(path)
            result.update(text=raw,language=language,engine='easyocr',items=receipt_lines_to_items(raw),
                message=label+' 사진으로 구분했어요. 원문·품목·수량·금액을 확인하고 수정해 주세요.')
        except Problem as error:
            result.update(text='',engine='easyocr',items=[],recognitionFailed=True,
                message=label+' 사진으로 구분했지만 글자를 읽지 못했어요. '+error.message)
    elif kind=='ingredients':
        result['message']='식재료 사진으로 구분했어요. 품목·수량을 확인하고 수정해 주세요.' if result['items'] else '식재료 사진으로 보이지만 품목을 구분하지 못했어요. 사진을 바꾸거나 직접 입력해 주세요.'
    else:
        result['message']='사진 종류를 확실히 구분하지 못했어요. 사진을 바꾸거나 품목을 직접 입력해 주세요.'
    if result['classificationUncertain'] and kind!='unknown':
        result['message']+=' 자동 구분이 불확실하므로 결과를 확인해 주세요.'
    return result
