"""Read-only standard-ingredient matching. No model or embedding dependencies."""

NOTICE = "기본 양념 제외 기준의 재료 종류 보유율입니다. 현재 냉장고에 보유한 재료의 표준 ID로 계산해 최대 20개 표시하며, 수량이나 조리 가능 여부는 판단하지 않습니다."
FALLBACK_NOTICE = "추천 후보가 적어 재료 보유율 40% 이상인 요리까지 함께 보여드려요"
EMPTY_MESSAGE = "보유하고 계신 재료로 만들 수 있는 레시피가 없어요. 냉장고를 채워보세요😊🍆🥕🥔🫑🫛"
REQUESTED_FALLBACK_NOTICE = "보유 재료 기준에 맞는 요리가 없어, 요청하신 재료가 들어간 레시피를 추천해드려요."
REQUESTED_EMPTY_MESSAGE = "요청하신 재료가 들어간 레시피를 찾지 못했어요. 다른 재료로 검색해 주세요."
REQUESTED_NOTICE = "기본 양념 제외 기준의 재료 종류 보유율입니다. 지정한 재료는 이번 검색에서만 보유한 것으로 가정하며, 실제 냉장고에는 추가하지 않습니다. 수량은 비교하지 않습니다."
INGREDIENT_ONLY_NOTICE = "요청한 재료의 포함 여부만 확인한 대체 추천입니다. 냉장고 보유율과 수량은 적용하지 않았으므로 필요한 재료를 상세 화면에서 확인해 주세요."

# Shared protection for the normal path and the requested-ingredient fallback.
# Profile exclusions remove whole recipes, including ingredients ignored for pantry coverage.
_PROFILE_RULES = r"""
profile_rules AS (SELECT %s::jsonb AS rules),
profile_names AS (
    SELECT regexp_replace(lower(name), '[[:space:]]+', '', 'g') AS name
    FROM profile_rules CROSS JOIN LATERAL jsonb_array_elements_text(rules->'exclusions') AS n(name)
), profile_ids AS (
    SELECT DISTINCT l.ingredient_id FROM ingredient_lookup l JOIN profile_names n
      ON regexp_replace(lower(l.input_name), '[[:space:]]+', '', 'g') = n.name
), profile_excluded_recipes AS (
    SELECT m.recipe_id FROM public.recipe_ingredient_mappings m JOIN profile_ids x USING (ingredient_id)
    UNION
    SELECT r.id FROM public.recipes r CROSS JOIN profile_rules p
    WHERE EXISTS (SELECT 1 FROM profile_names n
        WHERE CASE WHEN n.name IN ('고기','육류','생선','해산물','게','굴','꿀','밀','잣','닭','오리','돼지','소','양') THEN
            lower(concat_ws(' ', r.title, r.ingredients_raw)) ~ ('(^|[^가-힣a-z])' || n.name || '([^가-힣a-z]|$)')
        ELSE position(n.name in regexp_replace(lower(concat_ws(' ', r.title, r.ingredients_raw)),
                                                '[[:space:]]+', '', 'g')) > 0 END)
       OR (coalesce((p.rules->>'strict')::boolean,false) AND btrim(coalesce(r.ingredients_raw,''))='')
       OR (p.rules->>'unknown_source_pattern' IS NOT NULL
           AND lower(coalesce(r.ingredients_raw,'')) ~ (p.rules->>'unknown_source_pattern'))
)
"""

_DIET_ORDER = r"""
    CASE
      WHEN rules->>'metric' IS NOT NULL THEN
        coalesce((to_jsonb(r)->>(rules->>'metric'))::numeric * (rules->>'direction')::int, 'Infinity'::numeric)
      WHEN rules->>'prefer' IS NOT NULL THEN
        (concat_ws(' ', r.title, r.ingredients_raw, r.dish_type, r.source_hashtag) !~ (rules->>'prefer'))::int
      WHEN rules->>'avoid' IS NOT NULL THEN
        (concat_ws(' ', r.title, r.ingredients_raw) ~ (rules->>'avoid'))::int
      ELSE 0
    END AS diet_rank
"""

# Bound parameters: fridge ID, authenticated user ID, pantry names, profile rules, result limit.
# An unauthorized fridge produces no row, including no input/version metadata.
RECOMMENDATION_SQL = r"""
WITH selected_fridge AS MATERIALIZED (
    SELECT f.id, f.ingredients_version, f.embedded_ingredients_version
    FROM public.fridges f
    WHERE f.id = %s AND f.use_yn
      AND EXISTS (SELECT 1 FROM public.fridge_members m
                  WHERE m.fridge_id=f.id AND m.user_id=%s AND m.use_yn)
), input_names AS (
    SELECT DISTINCT btrim(c.ingredient_name, E' \t\n\r') AS name
    FROM public.fridge_ingredients_current c JOIN selected_fridge f ON f.id=c.fridge_id
    WHERE c.is_available AND btrim(c.ingredient_name, E' \t\n\r') <> ''
), ingredient_lookup AS (
    SELECT name AS input_name, ingredient_id FROM public.recipe_ingredient_dictionary
    UNION
    SELECT alias AS input_name, ingredient_id FROM public.recipe_ingredient_aliases
), excluded_ingredients AS (
    SELECT DISTINCT ingredient_id FROM ingredient_lookup
    WHERE input_name = ANY(%s::text[])
),
""" + _PROFILE_RULES + r""", user_ingredients AS (
    SELECT DISTINCT l.ingredient_id
    FROM input_names i JOIN ingredient_lookup l ON l.input_name=i.name
    WHERE NOT EXISTS (SELECT 1 FROM excluded_ingredients x WHERE x.ingredient_id=l.ingredient_id)
), recipe_ingredients AS (
    SELECT DISTINCT m.recipe_id, m.ingredient_id FROM public.recipe_ingredient_mappings m
    WHERE NOT EXISTS (SELECT 1 FROM excluded_ingredients x WHERE x.ingredient_id=m.ingredient_id)
), recipe_counts AS (
    SELECT ri.recipe_id, count(*) AS total_count, count(ui.ingredient_id) AS owned_count,
           coalesce(array_agg(d.name ORDER BY d.name) FILTER (WHERE ui.ingredient_id IS NULL),
                    ARRAY[]::text[]) AS missing_ingredients
    FROM recipe_ingredients ri
    JOIN public.recipe_ingredient_dictionary d USING (ingredient_id)
    LEFT JOIN user_ingredients ui USING (ingredient_id)
    WHERE EXISTS (SELECT 1 FROM selected_fridge)
    GROUP BY ri.recipe_id
    HAVING count(*) > 0
), eligible_recipes AS MATERIALIZED (
    SELECT r.id, r.id AS recipe_id, r.title, r.cooking_method, r.dish_type, r.energy_kcal,
           r.cover_small_source_url, r.ingredients_raw, r.source_hashtag,
           rc.owned_count, rc.total_count,
           round(100.0*rc.owned_count/rc.total_count,2) AS coverage_percent,
           rc.missing_ingredients,
""" + _DIET_ORDER + r"""
    FROM recipe_counts rc JOIN public.recipes r ON r.id=rc.recipe_id CROSS JOIN profile_rules
    WHERE r.use_yn AND rc.owned_count*5 >= rc.total_count*2
      AND NOT EXISTS (SELECT 1 FROM profile_excluded_recipes x WHERE x.recipe_id=r.id)
), threshold AS (
    SELECT count(*) FILTER (WHERE owned_count*4 >= total_count*3) AS primary_match_count
    FROM eligible_recipes
), recommendations AS (
    SELECT r.* FROM eligible_recipes r CROSS JOIN threshold t
    WHERE t.primary_match_count <= 3 OR r.owned_count*4 >= r.total_count*3
    ORDER BY r.owned_count::numeric/r.total_count DESC,
             r.total_count-r.owned_count, r.diet_rank, r.title, r.id
    LIMIT %s
)
SELECT f.id::text AS fridge_id, f.ingredients_version, f.embedded_ingredients_version,
       false AS source_stale,
       t.primary_match_count, t.primary_match_count <= 3 AS fallback_used,
       CASE WHEN t.primary_match_count <= 3 THEN 40 ELSE 75 END AS minimum_coverage_percent,
       ARRAY(SELECT name FROM input_names ORDER BY name) AS input_names,
       ARRAY(SELECT i.name FROM input_names i WHERE NOT EXISTS (
           SELECT 1 FROM ingredient_lookup l WHERE l.input_name=i.name) ORDER BY i.name) AS unrecognized_inputs,
       coalesce((SELECT jsonb_agg(to_jsonb(r)-'diet_rank' ORDER BY r.owned_count::numeric/r.total_count DESC,
                        r.total_count-r.owned_count, r.diet_rank, r.title, r.id) FROM recommendations r), '[]'::jsonb) AS recipes
FROM selected_fridge f CROSS JOIN threshold t
"""

# Both paths read current available stock. All names/IDs/limits are bound
# parameters, including AND search. Cached embedding text/vectors are not used.
REQUESTED_RECOMMENDATION_SQL = r"""
WITH selected_fridge AS MATERIALIZED (
    SELECT f.id, f.ingredients_version, f.embedded_ingredients_version
    FROM public.fridges f
    WHERE f.id=%s AND f.use_yn
      AND EXISTS (SELECT 1 FROM public.fridge_members m
                  WHERE m.fridge_id=f.id AND m.user_id=%s AND m.use_yn)
), ingredient_lookup AS MATERIALIZED (
    SELECT name AS input_name, ingredient_id FROM public.recipe_ingredient_dictionary
    UNION
    SELECT alias AS input_name, ingredient_id FROM public.recipe_ingredient_aliases
), requested_inputs AS (
    SELECT DISTINCT btrim(name, E' \t\n\r') AS name FROM unnest(%s::text[]) AS t(name)
    WHERE btrim(name, E' \t\n\r') <> '' AND EXISTS (SELECT 1 FROM selected_fridge)
), request_resolution AS (
    SELECT i.name, count(DISTINCT l.ingredient_id) AS matches
    FROM requested_inputs i LEFT JOIN ingredient_lookup l ON l.input_name=i.name
    GROUP BY i.name
), requested_ids AS MATERIALIZED (
    SELECT DISTINCT l.ingredient_id FROM requested_inputs i
    JOIN ingredient_lookup l ON l.input_name=i.name
), input_names AS (
    SELECT DISTINCT btrim(c.ingredient_name, E' \t\n\r') AS name
    FROM public.fridge_ingredients_current c JOIN selected_fridge f ON f.id=c.fridge_id
    WHERE c.is_available AND btrim(c.ingredient_name, E' \t\n\r') <> ''
), excluded_ingredients AS (
    SELECT DISTINCT ingredient_id FROM ingredient_lookup WHERE input_name=ANY(%s::text[])
),
""" + _PROFILE_RULES + r""", user_ingredients AS (
    SELECT l.ingredient_id FROM input_names i JOIN ingredient_lookup l ON l.input_name=i.name
    UNION
    SELECT ingredient_id FROM requested_ids
), all_recipe_ingredients AS MATERIALIZED (
    SELECT DISTINCT recipe_id, ingredient_id FROM public.recipe_ingredient_mappings
), candidate_recipes AS (
    SELECT r.* FROM public.recipes r
    WHERE r.use_yn AND EXISTS (SELECT 1 FROM selected_fridge)
      AND NOT EXISTS (SELECT 1 FROM profile_excluded_recipes x WHERE x.recipe_id=r.id)
      AND EXISTS (SELECT 1 FROM requested_ids)
      AND NOT EXISTS (SELECT 1 FROM request_resolution WHERE matches <> 1)
      AND NOT EXISTS (SELECT 1 FROM requested_ids q WHERE NOT EXISTS (
          SELECT 1 FROM all_recipe_ingredients m WHERE m.recipe_id=r.id AND m.ingredient_id=q.ingredient_id))
), recipe_counts AS (
    SELECT m.recipe_id, count(*) AS total_count, count(ui.ingredient_id) AS owned_count,
           coalesce(array_agg(d.name ORDER BY d.name) FILTER (WHERE ui.ingredient_id IS NULL),
                    ARRAY[]::text[]) AS missing_ingredients
    FROM all_recipe_ingredients m JOIN candidate_recipes r ON r.id=m.recipe_id
    JOIN public.recipe_ingredient_dictionary d USING (ingredient_id)
    LEFT JOIN user_ingredients ui USING (ingredient_id)
    WHERE NOT EXISTS (SELECT 1 FROM excluded_ingredients x WHERE x.ingredient_id=m.ingredient_id)
    GROUP BY m.recipe_id HAVING count(*) > 0
), eligible_recipes AS MATERIALIZED (
    SELECT r.id, r.id AS recipe_id, r.title, r.cooking_method, r.dish_type, r.energy_kcal,
           r.cover_small_source_url, r.ingredients_raw, r.source_hashtag,
           rc.owned_count, rc.total_count,
           round(100.0*rc.owned_count/rc.total_count,2) AS coverage_percent, rc.missing_ingredients,
""" + _DIET_ORDER + r"""
    FROM recipe_counts rc JOIN candidate_recipes r ON r.id=rc.recipe_id CROSS JOIN profile_rules
    WHERE rc.owned_count*5 >= rc.total_count*2
), threshold AS (
    SELECT count(*) FILTER (WHERE owned_count*4 >= total_count*3) AS primary_match_count,
           count(*) AS coverage_match_count FROM eligible_recipes
), coverage_recommendations AS (
    SELECT r.* FROM eligible_recipes r CROSS JOIN threshold t
    WHERE t.primary_match_count <= 3 OR r.owned_count*4 >= r.total_count*3
    ORDER BY r.owned_count::numeric/r.total_count DESC,
             r.total_count-r.owned_count, r.diet_rank, r.title, r.id LIMIT %s
), ingredient_only_recommendations AS (
    SELECT r.id, r.id AS recipe_id, r.title, r.cooking_method, r.dish_type, r.energy_kcal,
           r.cover_small_source_url, r.ingredients_raw, r.source_hashtag,
           NULL::bigint AS owned_count, NULL::bigint AS total_count,
           NULL::numeric AS coverage_percent, NULL::text[] AS missing_ingredients,
""" + _DIET_ORDER + r"""
    FROM candidate_recipes r CROSS JOIN threshold t CROSS JOIN profile_rules
    WHERE t.coverage_match_count=0
    ORDER BY diet_rank, r.title, r.id LIMIT %s
)
SELECT f.id::text AS fridge_id, f.ingredients_version, f.embedded_ingredients_version,
       false AS source_stale,
       t.primary_match_count, t.coverage_match_count,
       t.coverage_match_count=0 AS ingredient_only_used,
       t.primary_match_count <= 3 AS fallback_used,
       CASE WHEN t.coverage_match_count=0 THEN NULL WHEN t.primary_match_count <= 3 THEN 40 ELSE 75 END AS minimum_coverage_percent,
       ARRAY(SELECT name FROM input_names ORDER BY name) AS input_names,
       ARRAY(SELECT i.name FROM input_names i WHERE NOT EXISTS (
           SELECT 1 FROM ingredient_lookup l WHERE l.input_name=i.name) ORDER BY i.name) AS unrecognized_inputs,
       ARRAY(SELECT name FROM request_resolution WHERE matches=0 ORDER BY name) AS unrecognized_requested_inputs,
       ARRAY(SELECT name FROM request_resolution WHERE matches>1 ORDER BY name) AS ambiguous_requested_inputs,
       ARRAY(SELECT DISTINCT i.name FROM requested_inputs i JOIN ingredient_lookup l ON l.input_name=i.name
             JOIN profile_ids p ON p.ingredient_id=l.ingredient_id ORDER BY i.name) AS conflicting_requested_inputs,
       ARRAY(SELECT ingredient_id FROM requested_ids ORDER BY ingredient_id) AS requested_ingredient_ids,
       ARRAY(SELECT DISTINCT d.name FROM requested_ids q JOIN public.recipe_ingredient_dictionary d USING (ingredient_id)
             ORDER BY d.name) AS requested_ingredients,
       CASE WHEN t.coverage_match_count>0 THEN
         coalesce((SELECT jsonb_agg(to_jsonb(r)-'diet_rank' ORDER BY r.owned_count::numeric/r.total_count DESC,
                   r.total_count-r.owned_count, r.diet_rank, r.title, r.id) FROM coverage_recommendations r),'[]'::jsonb)
       ELSE coalesce((SELECT jsonb_agg(to_jsonb(r)-'diet_rank' ORDER BY r.diet_rank,r.title,r.id)
                       FROM ingredient_only_recommendations r),'[]'::jsonb) END AS recipes
FROM selected_fridge f CROSS JOIN threshold t
"""
