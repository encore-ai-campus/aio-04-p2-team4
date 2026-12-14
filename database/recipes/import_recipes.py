"""식약처 전체 레시피 수집 → 원본/재료/단계 upsert. 비밀값은 출력하지 않는다."""
import argparse
import csv
import json
import sys
import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

import requests
from psycopg.types.json import Jsonb

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _common import ROOT, connect, required_env
from parse_ingredients import parse_ingredients, parse_ingredients_detailed

TEXT_FIELDS = {
    'title':'RCP_NM', 'source_recipe_id':'RCP_SEQ', 'cooking_method':'RCP_WAY2',
    'dish_type':'RCP_PAT2', 'source_hashtag':'HASH_TAG',
    'cover_small_source_url':'ATT_FILE_NO_MAIN', 'cover_large_source_url':'ATT_FILE_NO_MK',
    'ingredients_raw':'RCP_PARTS_DTLS', 'sodium_reduction_tip':'RCP_NA_TIP',
}
NUMBER_FIELDS = {'serving_weight_g':'INFO_WGT', 'energy_kcal':'INFO_ENG',
                 'carbohydrate_g':'INFO_CAR','protein_g':'INFO_PRO','fat_g':'INFO_FAT','sodium_mg':'INFO_NA'}
NAMESPACE = uuid.UUID('93a208e0-dba7-4c94-83a0-a431a2136020')


def fetch_all():
    key = required_env('FoodandDrugSafety_API_KEY')
    session = requests.Session()
    rows, total = [], None
    for start in range(1, 10000000, 1000):
        url = f'https://openapi.foodsafetykorea.go.kr/api/{key}/COOKRCP01/json/{start}/{start+999}'
        try:
            response = session.get(url, timeout=(15,90))
            response.raise_for_status()
            data = response.json()
        except Exception:
            raise RuntimeError(f'식약처 API {start}번째 페이지 요청 실패. 키·네트워크를 확인하세요.') from None
        body = data.get('COOKRCP01', {})
        result = body.get('RESULT', data.get('RESULT', {}))
        if result.get('CODE') != 'INFO-000':
            raise RuntimeError(f"식약처 응답 코드: {result.get('CODE', 'unknown')}")
        if total is None: total = int(body['total_count'])
        if int(body['total_count']) != total:
            raise RuntimeError('수집 중 total_count 변경. 일관된 스냅샷을 위해 다시 실행하세요.')
        page = body.get('row', [])
        rows.extend(page)
        print(f'API 수집: {len(rows)}/{total}', flush=True)
        if len(rows) >= total: break
        if not page: raise RuntimeError('전체 건수 이전에 빈 페이지를 수신했습니다.')
    if len(rows) != total or len({r.get('RCP_SEQ') for r in rows}) != total:
        raise RuntimeError('API 전체 수/수집 수/고유 레시피 수 불일치. 저장을 중단합니다.')
    return rows, total


def number(raw, field, issues, source_id):
    text = str(raw or '').strip()
    if not text: return None
    try:
        value = Decimal(text)
        if not value.is_finite() or value < 0 or value >= Decimal('10000000'):
            raise ValueError()
        if field == 'serving_weight_g' and value == 0: raise ValueError()
        return value.quantize(Decimal('.001'))
    except (InvalidOperation, ValueError):
        issues.append(dict(source_recipe_id=source_id, field=field, reason='숫자/허용 범위 확인 필요; NULL 보존', raw_value=text))
        return None


def valid_url(value, field, issues, source_id):
    if not value: return None
    u = urlsplit(value)
    if u.scheme in ('http','https') and u.netloc: return value
    issues.append(dict(source_recipe_id=source_id, field=field, reason='URL 형식 확인 필요; 원본 JSON 보존',raw_value=value))
    return None


def transform(rows, existing_ids=None):
    recipes, ingredients, steps, issues = [], [], [], []
    existing_ids = existing_ids or {}
    skipped = []
    for source in rows:
        sid = str(source.get('RCP_SEQ') or '').strip()
        title = str(source.get('RCP_NM') or '').strip()
        if not sid or not title:
            skipped.append({'source_recipe_id':sid,'reason':'필수 일련번호/메뉴명 없음'})
            continue
        rid = existing_ids.get(sid, uuid.uuid5(NAMESPACE, f'MFDS_COOKRCP01:{sid}'))
        recipe = {'id':rid}
        for col, source_col in TEXT_FIELDS.items():
            value = str(source.get(source_col) or '').strip() or None
            if col.endswith('_url'): value = valid_url(value, col, issues, sid)
            recipe[col] = value
        for col, source_col in NUMBER_FIELDS.items():
            recipe[col] = number(source.get(source_col),col,issues,sid)
        recipe['raw_payload'] = source
        recipes.append(recipe)
        parsed, warnings = parse_ingredients(recipe['ingredients_raw'], title)
        for index, item in enumerate(parsed):
            item['id'] = uuid.uuid5(rid, f'ingredient:{index}:{item["raw_ingredient"]}')
            item['recipe_id'] = rid
            ingredients.append(item)
        for warning in warnings:
            issues.append(dict(source_recipe_id=sid,field='recipe_ingredients',
                               reason=warning['reason'],raw_value=warning['raw_ingredient']))
        for n in range(1,21):
            instruction = str(source.get(f'MANUAL{n:02}') or '').strip() or None
            image = str(source.get(f'MANUAL_IMG{n:02}') or '').strip() or None
            image = valid_url(image, f'MANUAL_IMG{n:02}',issues,sid)
            if instruction or image:
                steps.append(dict(id=uuid.uuid5(rid,f'step:{n}'),recipe_id=rid,
                                  source_step_no=n,instruction=instruction,source_image_url=image))
    return recipes, ingredients, steps, issues, skipped


def upsert_sql(table, columns, conflict, immutable=()):
    update = [c for c in columns if c not in {'id',*conflict,*immutable}]
    assignments = ', '.join(f'{c}=EXCLUDED.{c}' for c in update)
    old = ','.join(f'{table}.{c}' for c in update)
    new = ','.join(f'EXCLUDED.{c}' for c in update)
    return (f"INSERT INTO public.{table} ({','.join(columns)}) VALUES ({','.join(['%s']*len(columns))}) "
            f"ON CONFLICT ({','.join(conflict)}) DO UPDATE SET {assignments} "
            f"WHERE ROW({old}) IS DISTINCT FROM ROW({new})")


def save(rows):
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('aimeal_mfds_import'))")
        existing = dict(conn.execute('SELECT source_recipe_id,id FROM public.recipes').fetchall())
        recipes, ingredients, steps, issues, skipped = transform(rows, existing)
        if skipped: raise RuntimeError(f'필수값 누락 레시피 {len(skipped)}개. 원본 확인 후 다시 실행하세요.')
        with conn.cursor() as cur:
            columns = ['id',*TEXT_FIELDS,*NUMBER_FIELDS,'raw_payload']
            cur.executemany(upsert_sql('recipes',columns,['source_recipe_id']),
                [tuple(Jsonb(r[c]) if c=='raw_payload' else r[c] for c in columns) for r in recipes])
            cur.executemany('INSERT INTO public.recipe_embeddings(recipe_id) VALUES (%s) ON CONFLICT DO NOTHING',
                            [(r['id'],) for r in recipes])
            if ingredients:
                columns = list(ingredients[0])
                cur.executemany(upsert_sql('recipe_ingredients',columns,['id']),
                                [tuple(r[c] for c in columns) for r in ingredients])
            if steps:
                columns = list(steps[0])
                cur.executemany(upsert_sql('recipe_steps',columns,['recipe_id','source_step_no']),
                                [tuple(r[c] for c in columns) for r in steps])
            # 재실행 시 현재 원본에서 사라진 파생 행만 정리한다. 전체 테이블을 삭제하지 않는다.
            by_recipe = {r['id']: {'ingredients':[], 'steps':[]} for r in recipes}
            for r in ingredients: by_recipe[r['recipe_id']]['ingredients'].append(r['id'])
            for r in steps: by_recipe[r['recipe_id']]['steps'].append(r['source_step_no'])
            cur.executemany('DELETE FROM public.recipe_ingredients WHERE recipe_id=%s AND NOT (id=ANY(%s::uuid[]))',
                            [(rid,v['ingredients']) for rid,v in by_recipe.items()])
            cur.executemany('DELETE FROM public.recipe_steps WHERE recipe_id=%s AND NOT (source_step_no=ANY(%s::smallint[]))',
                            [(rid,v['steps']) for rid,v in by_recipe.items()])
            # 레시피 벡터는 재료 분리 결과가 아닌 ingredients_raw 원문을 기준으로 관리한다.
            cur.execute("UPDATE public.recipe_embeddings e SET embedding_status='pending' "
                        "FROM public.recipes r WHERE r.id=e.recipe_id AND e.embedding_status='ready' "
                        "AND e.embedding_text IS DISTINCT FROM r.ingredients_raw")
            cur.execute("UPDATE public.recipe_embeddings e SET embedding_status='failed', "
                        "embedding=NULL,embedding_text=NULL,embedding_model=NULL,embedding_version=NULL,embedded_at=NULL "
                        "FROM public.recipes r WHERE r.id=e.recipe_id "
                        "AND (r.ingredients_raw IS NULL OR r.ingredients_raw !~ '[[:alpha:]]')")
    return recipes, ingredients, steps, issues


def save_ingredients():
    """현재 Supabase 원문으로 재료만 재적재. 원본·단계·임베딩을 수정하지 않는다."""
    from psycopg.rows import dict_row
    ingredients=[];issues=[]
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('aimeal_mfds_import'))")
        conn.execute((ROOT/'recipes/migrate_ingredient_units.sql').read_text(),prepare=False)
        with conn.cursor(row_factory=dict_row) as cur:
            recipes=cur.execute('SELECT id,source_recipe_id,title,ingredients_raw FROM public.recipes '
                                'ORDER BY source_recipe_id FOR SHARE').fetchall()
        by_recipe={r['id']:[] for r in recipes}
        for recipe in recipes:
            parsed,warnings=parse_ingredients(recipe['ingredients_raw'],recipe['title'])
            for index,item in enumerate(parsed):
                item['id']=uuid.uuid5(recipe['id'],f'ingredient:{index}:{item["raw_ingredient"]}')
                item['recipe_id']=recipe['id'];ingredients.append(item);by_recipe[recipe['id']].append(item['id'])
            for warning in warnings:
                issues.append(dict(source_recipe_id=recipe['source_recipe_id'],field='recipe_ingredients',
                    reason=warning['reason'],raw_value=warning['raw_ingredient']))
        with conn.cursor() as cur:
            if ingredients:
                columns=list(ingredients[0])
                cur.executemany(upsert_sql('recipe_ingredients',columns,['id']),
                                [tuple(r[c] for c in columns) for r in ingredients])
            cur.executemany('DELETE FROM public.recipe_ingredients WHERE recipe_id=%s AND NOT (id=ANY(%s::uuid[]))',
                            list(by_recipe.items()))
    return recipes,ingredients,issues


def write_review_csv(recipes):
    """경고만이 아니라 정상 처리된 재료까지 모두 내보내 수정 결과를 확인할 수 있게 한다."""
    columns=['source_recipe_id','recipe_title','field','reason','raw_value','review_required','applied_rules',
             'ingredient_name','raw_ingredient','quantity_ver1','unit_code_ver1','quantity_ver2','unit_code_ver2',
             'use_yn','ingredient_id']
    output=[]
    for recipe in recipes:
        _,details=parse_ingredients_detailed(recipe['ingredients_raw'],recipe['title'])
        for item in details:
            row={k:item.get(k) for k in columns}
            row.update(source_recipe_id=recipe['source_recipe_id'],recipe_title=recipe['title'],
                       field='recipe_ingredients',raw_value=item['raw_ingredient'])
            if item['row_index'] is not None:
                row['ingredient_id']=str(uuid.uuid5(recipe['id'],f'ingredient:{item["row_index"]}:{item["raw_ingredient"]}'))
            output.append(row)
    with (ROOT/'results/ingredient_review.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=columns);writer.writeheader();writer.writerows(output)
    summary=dict(created_at=datetime.now().astimezone().isoformat(),csv_rows=len(output),
                 review_rows=sum(bool(r['review_required']) for r in output),
                 review_recipes=len({r['source_recipe_id'] for r in output if r['review_required']}))
    (ROOT/'results/ingredient_review_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-json', type=Path, help='이미 수집한 COOKRCP01 row 배열; 없으면 API 전체 호출')
    parser.add_argument('--ingredients-only',action='store_true',help='현재 DB 원문으로 재료만 재적재; API/임베딩 호출 없음')
    args = parser.parse_args()
    ROOT.joinpath('results').mkdir(exist_ok=True)
    if args.ingredients_only:
        recipes,ingredients,issues=save_ingredients()
        csv_summary=write_review_csv(recipes)
        summary=dict(finished_at=datetime.now().astimezone().isoformat(),mode='ingredients_only',
            source='Supabase recipes.ingredients_raw',source_recipes=len(recipes),
            saved_ingredient_rows=len(ingredients),storage_failures=0,
            review_items=len(issues),recipes_requiring_review=len({r['source_recipe_id'] for r in issues}),
            inactive_ingredient_rows=sum(not r['use_yn'] for r in ingredients),api_calls=0,embedding_calls=0,
            csv=csv_summary)
        (ROOT/'results/ingredient_reprocess_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
        print(json.dumps(summary,ensure_ascii=False,indent=2));return
    if args.source_json:
        rows = json.loads(args.source_json.read_text()); total = len(rows)
    else:
        rows,total = fetch_all()
    (ROOT/'results/mfds_source.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
    recipes,ingredients,steps,issues = save(rows)
    write_review_csv(recipes)
    summary=dict(collected_at=datetime.now().astimezone().isoformat(),api_total=total,
        api_received=len(rows),saved_recipes=len(recipes),saved_ingredient_rows=len(ingredients),
        saved_step_rows=len(steps),inactive_ingredient_rows=sum(not r['use_yn'] for r in ingredients),
        review_items=len(issues),recipes_requiring_review=len({r['source_recipe_id'] for r in issues}),
        storage_failures=0)
    (ROOT/'results/import_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__ == '__main__':
    try: main()
    except Exception as exc:
        # 외부 오류 메시지의 인증키 포함 URL을 출력하지 않는다.
        print(f'Import failed: {type(exc).__name__}. 원문·접속 설정을 확인하세요.',file=sys.stderr)
        raise SystemExit(1) from None
