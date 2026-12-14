-- 사용자 지정: 멸치간장·멸치액젓·멸치액·액젓 → 멸치간장(I379).
-- 레시피 원문·수량·단위는 보존하고 표준 ID만 통합한다.
DO $merge$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary
                   WHERE ingredient_id='I379' AND name='멸치간장')
       OR EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary
                  WHERE (ingredient_id='I381' AND name<>'멸치액젓')
                     OR (ingredient_id='I722' AND name<>'액젓')
                     OR (name='멸치액' AND ingredient_id<>'I379'))
       OR EXISTS (SELECT 1 FROM public.recipe_ingredient_aliases
                  WHERE alias='멸치액' AND ingredient_id NOT IN ('I379','I381','I722')) THEN
        RAISE EXCEPTION '멸치간장 동의어 대상 ID가 예상과 다릅니다.';
    END IF;
    UPDATE public.recipe_ingredient_mappings SET ingredient_id='I379'
    WHERE ingredient_id IN ('I381','I722');
    UPDATE public.recipe_ingredient_aliases SET ingredient_id='I379'
    WHERE ingredient_id IN ('I381','I722');
    INSERT INTO public.recipe_ingredient_aliases(alias, ingredient_id)
    VALUES ('멸치간장','I379'),('멸치액젓','I379'),('멸치액','I379'),('액젓','I379')
    ON CONFLICT (alias) DO UPDATE SET ingredient_id=EXCLUDED.ingredient_id;
    DELETE FROM public.recipe_ingredient_dictionary WHERE ingredient_id IN ('I381','I722');
END;
$merge$;
