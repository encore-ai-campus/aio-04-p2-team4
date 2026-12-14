-- 사용자 지정: 팥앙금을 팥(I1043)의 동의어로 통합한다.
DO $merge$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary
                   WHERE ingredient_id='I1043' AND name='팥')
       OR EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary
                  WHERE (ingredient_id='I1044' AND name<>'팥앙금')
                     OR (name='팥앙금' AND ingredient_id NOT IN ('I1043','I1044')))
       OR EXISTS (SELECT 1 FROM public.recipe_ingredient_aliases
                  WHERE alias='팥앙금' AND ingredient_id NOT IN ('I1043','I1044')) THEN
        RAISE EXCEPTION '팥앙금 동의어 통합 대상이 예상과 다릅니다.';
    END IF;
    UPDATE public.recipe_ingredient_mappings SET ingredient_id='I1043'
    WHERE ingredient_id='I1044';
    UPDATE public.recipe_ingredient_aliases SET ingredient_id='I1043'
    WHERE ingredient_id='I1044';
    INSERT INTO public.recipe_ingredient_aliases(alias,ingredient_id)
    VALUES ('팥앙금','I1043')
    ON CONFLICT (alias) DO UPDATE SET ingredient_id=EXCLUDED.ingredient_id;
    DELETE FROM public.recipe_ingredient_dictionary WHERE ingredient_id='I1044';
END;
$merge$;
