-- Bring existing Supabase projects in sync with the profile form diet options.
BEGIN;

CREATE OR REPLACE FUNCTION public.aimeal_save_profile(p_changes jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    current_id uuid := auth.uid();
    next_status text;
    next_allergy text;
    next_diet text := p_changes->>'diet';
    next_allergen_codes text[] := '{}';
BEGIN
    IF current_id IS NULL THEN RAISE no_data_found; END IF;
    SELECT CASE WHEN p_changes ? 'allergy_status' THEN p_changes->>'allergy_status' ELSE allergy_status END,
           CASE WHEN p_changes ? 'allergy' THEN nullif(btrim(p_changes->>'allergy'), '') ELSE allergy END
    INTO next_status, next_allergy
    FROM aimeal_private.account_settings WHERE user_id = current_id FOR UPDATE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;

    IF next_status = 'yes' AND next_allergy IS NULL THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'Allergy details are required';
    END IF;
    IF length(p_changes->>'name') > 40 OR btrim(p_changes->>'name') IS NULL
       OR btrim(p_changes->>'name') = ''
       OR length(next_allergy) > 80 OR length(p_changes->>'constitution') > 40
       OR length(p_changes->>'excluded_ingredients') > 80
       OR (p_changes->>'birth')::date > current_date
       OR (p_changes->>'height')::numeric NOT BETWEEN 50 AND 250
       OR (p_changes->>'weight')::numeric NOT BETWEEN 10 AND 300
       OR next_diet NOT IN (
           '일반 식단','한식','일식','중식','고단백 식단','저탄수 식단','저염 식단',
           '간편 식단','비건 식단','유제품·달걀 허용 채식','채소 중심 식단'
       ) THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'Invalid profile fields';
    END IF;

    IF next_status = 'yes' AND (p_changes ? 'allergy_status' OR p_changes ? 'allergy') THEN
        SELECT coalesce(array_agg(DISTINCT code ORDER BY code), '{}') INTO next_allergen_codes
        FROM (
            SELECT CASE btrim(lower(entry))
                WHEN '우유' THEN 'milk'
                WHEN '땅콩' THEN 'peanut'
                WHEN '계란' THEN 'egg'
                WHEN '달걀' THEN 'egg'
                WHEN '난류' THEN 'egg'
                WHEN '밀' THEN 'wheat'
                WHEN '대두' THEN 'soy'
                WHEN '새우' THEN 'shrimp'
                WHEN '게' THEN 'crab'
                WHEN '호두' THEN 'walnut'
                WHEN '잣' THEN 'pine_nut'
                ELSE nullif(btrim(lower(entry)), '')
            END AS code
            FROM regexp_split_to_table(next_allergy, '[,;·\n\r]+') AS entries(entry)
        ) normalized
        WHERE code IS NOT NULL;
        IF cardinality(next_allergen_codes) = 0 THEN
            RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'Allergy details are required';
        END IF;
    END IF;

    UPDATE public.profiles SET
        display_name = btrim(p_changes->>'name'),
        birth_date = CASE WHEN p_changes ? 'birth' THEN (p_changes->>'birth')::date ELSE birth_date END,
        height_cm = CASE WHEN p_changes ? 'height' THEN (p_changes->>'height')::numeric ELSE height_cm END,
        weight_kg = CASE WHEN p_changes ? 'weight' THEN (p_changes->>'weight')::numeric ELSE weight_kg END,
        diet_code = CASE WHEN next_diet IS NULL THEN diet_code
                         WHEN next_diet = '비건 식단' THEN 'vegan'
                         WHEN next_diet = '유제품·달걀 허용 채식' THEN 'lacto_ovo'
                         ELSE 'unrestricted' END,
        goal_codes = CASE WHEN next_diet IS NULL THEN goal_codes ELSE
            ARRAY(SELECT goal FROM unnest(goal_codes) AS goals(goal)
                  WHERE goal NOT IN ('high_protein','plant_forward','low_carb','low_sodium','quick')) ||
            CASE next_diet WHEN '고단백 식단' THEN ARRAY['high_protein']
                           WHEN '채소 중심 식단' THEN ARRAY['plant_forward']
                           WHEN '저탄수 식단' THEN ARRAY['low_carb']
                           WHEN '저염 식단' THEN ARRAY['low_sodium']
                           WHEN '간편 식단' THEN ARRAY['quick']
                           ELSE '{}'::text[] END END,
        allergen_codes = CASE WHEN p_changes ? 'allergy_status' OR p_changes ? 'allergy'
                             THEN next_allergen_codes ELSE allergen_codes END,
        updated_at = now()
    WHERE id = current_id;

    UPDATE aimeal_private.account_settings SET
        constitution = CASE WHEN p_changes ? 'constitution' THEN nullif(btrim(p_changes->>'constitution'), '') ELSE constitution END,
        diet = COALESCE(next_diet, diet),
        allergy_status = next_status,
        allergy = CASE WHEN next_status = 'no' THEN NULL ELSE next_allergy END,
        excluded_ingredients = CASE WHEN p_changes ? 'excluded_ingredients'
            THEN nullif(btrim(p_changes->>'excluded_ingredients'), '') ELSE excluded_ingredients END,
        shared = COALESCE((p_changes->>'shared')::boolean, shared)
    WHERE user_id = current_id;
    RETURN public.aimeal_profile();
END;
$$;

COMMIT;
