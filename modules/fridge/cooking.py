"""Exact dictionary-ID membership for cooking, independent of recipe coverage.

Quantities, unit conversion and FEFO stay in the existing consumption planner.
"""
from fastapi import HTTPException


MEMBERSHIP_SQL='''WITH input_names AS (
    SELECT unnest(%s::text[]) AS input_name
), lookup AS (
    SELECT name AS input_name,ingredient_id
    FROM public.recipe_ingredient_dictionary WHERE name=ANY(%s::text[])
    UNION
    SELECT alias AS input_name,ingredient_id
    FROM public.recipe_ingredient_aliases WHERE alias=ANY(%s::text[])
)
SELECT n.input_name,count(DISTINCT l.ingredient_id)::integer AS id_count,
       coalesce(bool_or(EXISTS (
           SELECT 1 FROM public.recipe_ingredient_mappings m
           WHERE m.recipe_id=%s AND m.ingredient_id=l.ingredient_id
       )),false) AS in_recipe
FROM input_names n LEFT JOIN lookup l USING(input_name)
GROUP BY n.input_name'''


def classify_stock(conn,recipe_id,rows):
    names=sorted({row['name'].strip() for row in rows if row.get('name') and row['name'].strip()})
    matches={row['input_name']:row for row in conn.execute(MEMBERSHIP_SQL,(names,names,names,recipe_id)).fetchall()} if names else {}
    result={}
    for row in rows:
        match=matches.get((row.get('name') or '').strip())
        if not match or match['id_count']==0:reason='unrecognized'
        elif match['id_count']!=1:reason='ambiguous'
        elif not match['in_recipe']:reason='not_in_recipe'
        else:reason='ok'
        result[row['id']]=reason
    return result


def verify_requested_rows(rows,requirements,classifications):
    """Never drop a requested material silently; compatible lots remain usable.

The request uses display name+unit as before. Membership uses the stored standard
name of each actual lot. A same-label unrelated lot cannot supply its quantity.
"""
    messages={
        'unrecognized':'표준 재료 사전에서 확인되지 않는 재료가 있어요. 냉장고의 표준 재료명을 확인해 주세요. 재고는 차감하지 않았어요.',
        'ambiguous':'여러 표준 재료 ID에 연결된 재료가 있어요. 재료명을 확인해 주세요. 재고는 차감하지 않았어요.',
        'not_in_recipe':'선택한 재료가 이 레시피의 표준 재료 목록에 포함되지 않아요. 재고는 차감하지 않았어요.',
    }
    for requirement in requirements:
        targets=[row for row in rows if ((row.get('display_name') or row['name']),row['unit'] or '-')==(requirement.name,requirement.unit)]
        if targets and not any(classifications[row['id']]=='ok' for row in targets):
            reasons={classifications[row['id']] for row in targets}
            reason=next(reason for reason in ('ambiguous','unrecognized','not_in_recipe') if reason in reasons)
            raise HTTPException(422,messages[reason])
