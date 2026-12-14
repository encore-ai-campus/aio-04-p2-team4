"""식약처 재료 분리 규칙. 원문은 보존하고 사용자 지정 수량/단위 규칙을 적용한다."""
import re
import unicodedata
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from fractions import Fraction

FRACTIONS = {'¼':'1/4','½':'1/2','¾':'3/4','⅓':'1/3','⅔':'2/3','⅛':'1/8','⅜':'3/8','⅝':'5/8','⅞':'7/8','⅕':'1/5','⅖':'2/5','⅗':'3/5','⅘':'4/5','⅙':'1/6','⅚':'5/6'}
FRACTION_CHARS = ''.join(FRACTIONS)
NUMBER = rf'(?:\d+\s+\d+/\d+|\d+/\d+|\d*\s*[{FRACTION_CHARS}]|\d{{1,3}}(?:,\d{{3}})+|\d+(?:\.\d+)?|\.\d+)'
UNITS = ['작은술','큰술','작은스푼','큰스푼','티스푼','테이블스푼','스푼','마리','봉지','공기',
         '조각','꼬집','덩어리','줄기','뿌리','송이','포기','가닥','그램','밀리리터','리터',
         '개','알','장','모','쪽','컵','팩','병','대','톨','줌','봉','단','캔','통','줄','잎','방울',
         'kg','mg','ml','mL','cc','cm','mm','g','l','L','Ts','ts','T','t','tsp','tbsp','Tsp','Tbsp']
UNIT_PATTERN = '(?:' + '|'.join(re.escape(u) for u in sorted(UNITS,key=len,reverse=True)) + ')'
AMOUNT = re.compile(rf'(?P<number>{NUMBER})(?:\s*[~～∼–-]\s*(?P<upper>{NUMBER}))?\s*(?P<unit>{UNIT_PATTERN})?')
QUALITATIVE = ('적당량','약간','적당히','조금')
QUAL_RE = re.compile('|'.join(QUALITATIVE))
HEADER = re.compile(r'^(?:필수\s*재료|주재료|부재료|재료|속재료|양념장|양념|고기\s*밑간|밑간|곁들임|고명|반죽|드레싱)(?:\s*[:：>]\s*|\s+)')
BARE_HEADERS = {'재료','필수재료','주재료','부재료','속재료','양념장','양념','소스','소스1','소스2','소스3','고명','장식','곁들임','반죽'}
VINEGAR_NAME = re.compile(r'^\s*\d+\s*배\s*(?:양조\s*)?식초')


def clean_text(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip()


def ingredient_name(value):
    value=clean_text(value)
    value=re.sub(r'^(?:잘게\s*썬|잘게\s*다진|다진|채\s*썬)\s*','',value)
    return {'계란':'달걀'}.get(value,value)


def decimal_number(value):
    value=value.replace(',','').replace('⁄','/').strip()
    for ch,fraction in FRACTIONS.items():value=value.replace(ch,' '+fraction)
    try:
        total=sum((Fraction(p) for p in value.split()),Fraction(0))
        q=(Decimal(total.numerator)/Decimal(total.denominator)).quantize(Decimal('.001'),rounding=ROUND_HALF_UP)
        return q if Decimal(0)<q<Decimal('1000000000') else None
    except (ValueError,InvalidOperation,ZeroDivisionError):return None


def _coarse_parts(raw):
    """괄호 속 쉼표·소수점은 유지하고, [그룹] 앞과 구분 기호에서 나눈다."""
    start=0
    containers=_containers(raw)
    for i,ch in enumerate(raw):
        if ch=='[' and i>start:
            piece=raw[start:i].strip()
            if piece:yield piece
            start=i
        protected=any(a<i<b for a,b,_ in containers)
        separator=ch in '\n\r' or (not protected and ch in ',，;；。')
        if ch==',' and i and i+1<len(raw) and raw[i-1].isdigit() and re.match(r'\d{3}(?!\d)',raw[i+1:]):separator=False
        if ch=='.' and not protected:
            separator=not (i and i+1<len(raw) and raw[i-1].isdigit() and raw[i+1].isdigit())
        if separator:
            piece=raw[start:i].strip()
            if piece:yield piece
            start=i+1
    piece=raw[start:].strip()
    if piece:yield piece


def _containers(text):
    stack=[];result=[]
    for i,ch in enumerate(text):
        if ch in '(（[':stack.append((i,ch))
        elif ch in ')）]' and stack:
            start,kind=stack.pop();result.append((start,i+1,kind))
    return result


def _split_missing_delimiters(text):
    """물 17g 황설탕 7g / 0.1g레몬즙 / 1g.마늘 등을 분리한다."""
    containers=_containers(text);boundaries=set()
    protected=VINEGAR_NAME.match(text)
    events=list(AMOUNT.finditer(text))+list(QUAL_RE.finditer(text))
    for match in sorted(events,key=lambda m:m.start()):
        if protected and match.start()<protected.end():continue
        if any(a<=match.start()<b and k=='[' for a,b,k in containers):continue
        if re.match(r'\s*인분',text[match.end():]):continue
        if re.match(r'\s*가지\s*색',text[match.end():]):continue
        if re.search(r'소스\s*$',text[:match.start()]) and match.group() in ('1','2','3'):continue
        end=match.end()
        containing=[(a,b) for a,b,k in containers if k!='[' and a<match.start()<b]
        if containing:end=max(b for _,b in containing)
        # 주수량 뒤 괄호의 대체 수량/규격은 같은 재료에 보존한다.
        while True:
            pos=end
            while pos<len(text) and text[pos].isspace():pos+=1
            following=[b for a,b,k in containers if a==pos and k!='[']
            if not following:break
            end=max(following)
        suffix=re.match(r'\s*(?:씩|분량|정도|가량|내외)',text[end:])
        if suffix:end+=suffix.end()
        tail=text[end:].lstrip()
        if not tail:continue
        if tail.startswith(('정사각형','각각','각 ','적당량','약간','적당히','조금')):continue
        if re.match(r'[가-힣A-Za-z]',tail):boundaries.add(end)
    start=0
    for end in sorted(boundaries):
        if end<=start:continue
        piece=text[start:end].strip()
        if piece:yield piece
        start=end
    piece=text[start:].strip()
    if piece:yield piece


def split_items(raw):
    pending=[];cursor=0
    for coarse in _coarse_parts(raw):
        for piece in _split_missing_delimiters(coarse):
            start=raw.find(piece,cursor)
            if start<0:start=raw.find(piece)
            end=start+len(piece);cursor=end
            # 포도씨유, 12g / 표고버섯, 8g처럼 이름과 수량 사이 잘못 삽입된 쉼표 복구.
            numeric_only=bool(AMOUNT.fullmatch(piece.strip()) or QUAL_RE.fullmatch(piece.strip()))
            if numeric_only and pending and not AMOUNT.search(pending[-1][0]) and not QUAL_RE.search(pending[-1][0]):
                previous,begin,_=pending.pop();pending.append((raw[begin:end].strip(),begin,end))
            else:pending.append((piece,start,end))
    for piece,_,_ in pending:
            # 사용자 지정: 주먹밥 자체도 수량 없는 재료로 보존한다.
            match=re.match(r'^(주먹밥)\s+(?=[가-힣])',piece)
            if match:
                yield match.group(1)
                yield piece[match.end():].strip()
            else:yield piece


def _clean_prefix(original):
    text=unicodedata.normalize('NFKC',re.sub(r'[①-⑳]','',original)).replace('⁄','/')
    # NFKC의 1⅓→11/3 변환을 피하기 위해 분수는 원문에서 먼저 확장한다.
    for ch,fraction in FRACTIONS.items():
        if ch in original:
            expanded=re.sub(r'[①-⑳]','',original)
            for c,f in FRACTIONS.items():expanded=expanded.replace(c,' '+f)
            text=unicodedata.normalize('NFKC',expanded).replace('⁄','/');break
    text=re.sub(r'^\s*(?:\[[^\]]*\]\s*)+','',text)
    text=text.lstrip('[').strip()
    text=re.sub(r'^\s*\((?:속재료|주재료|부재료|양념|양념장|고명|소스\d*)\)\s*','',text)
    text=re.sub(r'^[\s●•·▶▷*※-]+','',text).strip()
    if re.search(r'[:：>]',text):text=re.split(r'[:：>]',text)[-1].strip()
    text=re.sub(r'^소스\s*[123]\s*','',text)
    for _ in range(2):
        text=HEADER.sub('',text).strip()
        text=re.sub(r'^\d+\s*인분\s*','',text).strip()
    text=re.sub(r'^.{1,12}?삶는\s*재료\s+','',text)
    return text


def parse_ingredients_detailed(raw,title=''):
    rows=[];details=[]
    if not raw or not raw.strip() or not any(c.isalpha() for c in raw):
        return [],[dict(row_index=None,review_required=True,reason='재료 원문 없음 또는 기호뿐임',
                        raw_ingredient=raw or '',ingredient_name='',applied_rules='')]
    for original in split_items(raw):
        text=_clean_prefix(original);rules=[];reasons=[]
        compact=text.replace(' ','')
        if not text or compact in BARE_HEADERS:continue
        if not re.search(r'\d|약간|적당량|조금|적당히',text) and compact!='주먹밥':
            if clean_text(title).replace(' ','').endswith(compact):continue
        noodles=bool(re.search(r'3\s*가지\s*색\s*소면',text))
        colored=bool(re.search(r'(?:\d+|두|세)\s*가지\s*색\s*(?:미니\s*)?파프리카',text))
        if noodles:
            text=re.sub(r'3\s*가지\s*색\s*소면','소면',text);rules.append('사용자 지정: 3가지색 소면 총 75g')
        if colored:
            text=re.sub(r'(?:\d+|두|세)\s*가지\s*색\s*(?:미니\s*)?파프리카','파프리카',text)
            rules.append('가지색 파프리카 → 파프리카')
        if '정사각형' in text:
            before,after=text.split('정사각형',1)
            first=AMOUNT.search(before)
            namepart=before[:first.start()] if first else before
            text=namepart.strip()+' '+after.strip();rules.append('정사각형 및 앞 규격 제거; 뒤 수량 사용')
        protected=VINEGAR_NAME.match(text)
        amounts=[m for m in AMOUNT.finditer(text) if not protected or m.start()>=protected.end()]
        qualifiers=list(QUAL_RE.finditer(text))
        cuts=[m.start() for m in amounts+qualifiers]
        namepart=text[:min(cuts)] if cuts else text
        namepart=re.sub(r'\([^)]*\)','',namepart)
        namepart=namepart.split('(',1)[0]
        namepart=re.sub(r'\s*(?:각각|각)\s*$','',namepart)
        name=ingredient_name(namepart.strip(' \t():：>.,=-'))
        if noodles:name='소면'
        if colored:name='파프리카'
        if not name:
            details.append(dict(row_index=None,review_required=True,reason='재료명 분리 확인 필요',
                raw_ingredient=original,ingredient_name='',applied_rules='; '.join(rules)));continue
        valid_vinegar=bool(re.fullmatch(r'\d+\s*배\s*(?:양조\s*)?식초',name))
        if len(name)>40 or (re.search(r'[\d=+~()\[\]]',name) and not valid_vinegar):reasons.append('재료명 분리 확인 필요')
        # 가로×세로는 대체 수량으로 해석하지 않는다. 원문에만 남긴다.
        dimension_spans=[m.span() for m in re.finditer(r'\([^)]*\d\s*[×xX*]\s*\d[^)]*\)',text)]
        composition_spans=[]
        for parent in re.finditer(r'\([^()]*\)',text):
            inner=parent.group()[1:-1];inside=list(AMOUNT.finditer(inner))
            if len(inside)>=2 and ('+' in inner or re.search(r'[가-힣]',inner[:inside[0].start()])):
                composition_spans.append(parent.span())
        amounts=[m for m in amounts if not any(a<=m.start()<b for a,b in dimension_spans+composition_spans)]
        if dimension_spans:rules.append('가로×세로 규격은 대체 수량에서 제외')
        if composition_spans:rules.append('괄호 속 배합/세부 배분은 원문에 보존; 대체 수량에서 제외')
        if original.count('(')!=original.count(')') or original.count('[')!=original.count(']'):
            rules.append('원문 미완결 괄호 복구')
        pairs=[]
        for match in amounts:
            q=decimal_number(match['number']);unit=match['unit']
            if q is None:
                reasons.append('수량 범위/정밀도 확인 필요');continue
            if match['upper']:rules.append(f"범위 하한 적용: {match['number']}~{match['upper']}")
            if unit is None:rules.append('단위 없는 수량 보존')
            pairs.append((q,unit))
        if len(pairs)>2:reasons.append('수량 표기 3개 이상; 앞 2개만 보존')
        if not pairs and qualifiers:
            pairs=[(None,qualifiers[0].group())];rules.append('정성 수량을 단위로 보존')
        if noodles:pairs=[(Decimal('75.000'),'g')]
        if not pairs:rules.append('수량·단위 없는 재료 보존')
        a=pairs[0] if pairs else (None,None);b=pairs[1] if len(pairs)>1 else (None,None)
        row=dict(ingredient_name=name,raw_ingredient=original,raw_text=raw,
                 quantity_ver1=a[0],unit_code_ver1=a[1],quantity_ver2=b[0],unit_code_ver2=b[1],use_yn=not reasons)
        rows.append(row)
        detail=dict(row_index=len(rows)-1,review_required=bool(reasons),reason='; '.join(dict.fromkeys(reasons)),
                    applied_rules='; '.join(dict.fromkeys(rules)),**{k:v for k,v in row.items() if k!='raw_text'})
        details.append(detail)
    if not rows and not details:
        details.append(dict(row_index=None,review_required=True,reason='분리된 재료 행 없음',
                            raw_ingredient=raw,ingredient_name='',applied_rules=''))
    return rows,details


def parse_ingredients(raw,title=''):
    rows,details=parse_ingredients_detailed(raw,title)
    return rows,[item for item in details if item['review_required']]
