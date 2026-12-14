"""기존 테이블을 삭제하지 않고 정해진 순서로 SQL을 적용한다."""
from _common import ROOT, connect

FILES = [
    'bootstrap.sql',
    'profiles/profiles.sql',
    'profiles/user_ingredient_preferences.sql',
    'profiles/user_ingredient_preferences_embeddings.sql',
    'fridges/fridges.sql',
    'fridges/fridge_members.sql',
    'fridges/fridge_ingredients.sql',
    'fridges/fridge_ingredients_notes.sql',
    'fridges/home_inventory_compat.sql',
    'recipes/recipes.sql',
    'recipes/recipe_ingredients.sql',
    'recipes/migrate_ingredient_units.sql',
    'recipes/recipe_steps.sql',
    'recipes/recipe_embeddings.sql',
    'triggers.sql',
]


def main():
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('aimeal_schema'))")
        for file in FILES:
            conn.execute((ROOT / file).read_text(), prepare=False)
            print(f'Applied: {file}')
    print('Schema committed. profiles는 Auth 미연결 데모 테이블입니다.')


if __name__ == '__main__':
    main()
