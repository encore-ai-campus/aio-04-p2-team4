"""Resolve names against the recipe dictionary; never guess by substring."""
from shared.database import pooled, enabled


def canonical_names(names: list[str]) -> dict[str, str]:
    names = sorted({name.strip() for name in names if name and name.strip()})
    if not names or not enabled():
        return {}
    # 공용 사전 조회는 aimeal 전용 역할이 아닌 기존 서버 조회 연결을 사용한다.
    with pooled() as conn:
        rows = conn.execute("""
            WITH lookup AS (
                SELECT name AS input_name, ingredient_id
                FROM public.recipe_ingredient_dictionary WHERE name = ANY(%s)
                UNION
                SELECT alias, ingredient_id
                FROM public.recipe_ingredient_aliases WHERE alias = ANY(%s)
            )
            SELECT l.input_name, min(d.name) AS name
            FROM lookup l JOIN public.recipe_ingredient_dictionary d USING (ingredient_id)
            GROUP BY l.input_name HAVING count(DISTINCT l.ingredient_id) = 1
        """, (names, names)).fetchall()
    return {row['input_name']: row['name'] for row in rows}
