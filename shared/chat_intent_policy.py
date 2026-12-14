"""Conservative checks for explicit user intent; no LLM, SQL or writes."""
import re
import logging
from contextvars import ContextVar

_decision=ContextVar('aimeal_chat_interpretation',default=None)


def clear_interpretation():
    _decision.set(None)


def record_interpretation(source,selected,effective,*,selected_focus=None,effective_focus=None,policy=None):
    selected_focus=selected_focus if selected_focus in (None,'total','store','forecast','balance') else 'invalid'
    effective_focus=effective_focus if effective_focus in (None,'total','store','forecast','balance') else 'invalid'
    data={'source':source,'selectedIntent':selected,'effectiveIntent':effective,
          'selectedFocus':selected_focus,'effectiveFocus':effective_focus,'policy':policy}
    _decision.set(data)
    logging.getLogger('aimeal.intent').info('parser=%s selected=%s effective=%s focus=%s effective_focus=%s policy=%s',
        source,selected,effective,selected_focus,effective_focus,policy)


def interpretation():
    value=_decision.get()
    return dict(value) if value else None


def explicit_shopping_add(text: str) -> bool:
    if re.search(r'추가\s*하지|추가\s*말|추가.*(?:방법|예시|뜻)|만약|없으면|부족하면|있으면|필요하면|["“”「」]', text):
        return False
    return bool(re.search(r'추가\s*(?:해\s*줘|해\s*주세요|해줘요|해주세요|해줄래|해줄래요)\s*[.!?~]*\s*$', text))


def forecast_requested(text: str) -> bool:
    compact=re.sub(r'\s+','',text)
    compact=re.sub(r'(?:예상|예측|전망|추정)(?:은|는|을|를)?(?:하지말고|말고|빼고|아니고)','',compact)
    return bool(re.search(r'예상|예측|전망|추정|이대로|이추세|같은속도|지금속도|'
        r'월말.*(?:남을|남겠|쓸|지출|얼마)|(?:예산|식비).*(?:넘을|초과할)|'
        r'앞으로.*(?:쓸|지출|남을)|얼마.*(?:남을까|쓸까)',compact))


def current_balance_requested(text: str) -> bool:
    if forecast_requested(text) or re.search(r'설정|수정|변경|등록|기록해',text):
        return False
    compact=re.sub(r'\s+','',text)
    return bool(re.search(r'잔액|얼마.*(?:남았|남아|남은)|(?:남았|남아|남은).*(?:얼마|금액|예산|식비)',compact))
