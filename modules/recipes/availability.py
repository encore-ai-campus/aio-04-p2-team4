"""Read-only ingredient availability for a single recipe and authorized fridge."""

AVAILABILITY_SQL = r"""
WITH selected_fridge AS (
    SELECT f.id FROM public.fridges f
    WHERE f.id=%s AND f.use_yn AND EXISTS (
        SELECT 1 FROM public.fridge_members m
        WHERE m.fridge_id=f.id AND m.user_id=%s AND m.use_yn)
), ingredient_lookup AS MATERIALIZED (
    SELECT name AS input_name, ingredient_id FROM public.recipe_ingredient_dictionary
    UNION
    SELECT alias AS input_name, ingredient_id FROM public.recipe_ingredient_aliases
), user_ingredients AS (
    SELECT DISTINCT l.ingredient_id
    FROM public.fridge_ingredients_current c JOIN selected_fridge f ON f.id=c.fridge_id
    JOIN ingredient_lookup l ON l.input_name=btrim(c.ingredient_name, E' \t\n\r')
    WHERE c.is_available
), pantry AS (
    SELECT DISTINCT ingredient_id FROM ingredient_lookup WHERE input_name=ANY(%s::text[])
), mapped AS (
    SELECT DISTINCT m.ingredient_id FROM public.recipe_ingredient_mappings m
    WHERE m.recipe_id=%s
), compared AS (
    SELECT m.ingredient_id, d.name, u.ingredient_id IS NOT NULL AS owned
    FROM mapped m JOIN public.recipe_ingredient_dictionary d USING (ingredient_id)
    LEFT JOIN user_ingredients u USING (ingredient_id)
    WHERE NOT EXISTS (SELECT 1 FROM pantry p WHERE p.ingredient_id=m.ingredient_id)
)
SELECT r.id AS recipe_id, f.id AS fridge_id,
       (SELECT count(*) FROM mapped) AS mapped_count,
       ARRAY(SELECT name FROM compared WHERE owned ORDER BY name) AS owned_ingredients,
       ARRAY(SELECT name FROM compared WHERE NOT owned ORDER BY name) AS missing_ingredients
FROM public.recipes r CROSS JOIN selected_fridge f
WHERE r.id=%s AND r.use_yn
"""
