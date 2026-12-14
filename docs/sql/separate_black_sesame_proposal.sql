-- REVIEW ONLY: not executed. Requires approval to change dictionary data.
-- Separate 흑임자 and 검은깨. Existing 검정깨/흑임자 aliases are preserved.
-- Expected scope: one dictionary insert, two alias updates, 14 mapping updates.
-- No schema, fridge, raw_text, quantity, recipe or embedding changes.
BEGIN;
LOCK TABLE public.recipe_ingredient_dictionary,
           public.recipe_ingredient_aliases,
           public.recipe_ingredient_mappings IN SHARE ROW EXCLUSIVE MODE;

DO $$
DECLARE
    original_id text;
    new_id text;
    changed_count integer;
BEGIN
    SELECT ingredient_id INTO STRICT original_id
    FROM public.recipe_ingredient_dictionary WHERE name='흑임자';
    IF EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary WHERE name='검은깨') THEN
        RAISE EXCEPTION '검은깨 already exists; review before applying';
    END IF;
    IF (SELECT count(*) FROM public.recipe_ingredient_aliases
        WHERE alias IN ('검은깨','검은 깨') AND ingredient_id=original_id) <> 2 THEN
        RAISE EXCEPTION 'Alias data changed; review before applying';
    END IF;
    IF (SELECT count(*) FROM public.recipe_ingredient_mappings
        WHERE ingredient_id=original_id AND raw_text ~ '검은[[:space:]]*깨') <> 14 THEN
        RAISE EXCEPTION 'Mapping data changed; review before applying';
    END IF;

    -- Respect the current I<number> constraint without hardcoding an ID.
    SELECT 'I'||(coalesce(max(substring(ingredient_id FROM 2)::bigint),0)+1)::text
    INTO new_id FROM public.recipe_ingredient_dictionary;
    INSERT INTO public.recipe_ingredient_dictionary(ingredient_id,name)
    VALUES(new_id,'검은깨');

    UPDATE public.recipe_ingredient_aliases SET ingredient_id=new_id
    WHERE alias IN ('검은깨','검은 깨') AND ingredient_id=original_id;
    GET DIAGNOSTICS changed_count = ROW_COUNT;
    IF changed_count <> 2 THEN RAISE EXCEPTION 'Unexpected alias update count'; END IF;

    UPDATE public.recipe_ingredient_mappings SET ingredient_id=new_id
    WHERE ingredient_id=original_id AND raw_text ~ '검은[[:space:]]*깨';
    GET DIAGNOSTICS changed_count = ROW_COUNT;
    IF changed_count <> 14 THEN RAISE EXCEPTION 'Unexpected mapping update count'; END IF;
END $$;
COMMIT;
