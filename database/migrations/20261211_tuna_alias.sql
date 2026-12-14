-- 참치살을 참치(I907)의 동의어로 통합한다. 레시피 원문·수량은 보존한다.
DO $merge$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary
                   WHERE ingredient_id='I907' AND name='참치')
       OR EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary
                  WHERE (ingredient_id='I908' AND name<>'참치살')
                     OR (name='참치살' AND ingredient_id NOT IN ('I907','I908')))
       OR EXISTS (SELECT 1 FROM public.recipe_ingredient_aliases
                  WHERE alias='참치살' AND ingredient_id NOT IN ('I907','I908')) THEN
        RAISE EXCEPTION '참치살 동의어 통합 대상이 예상과 다릅니다.';
    END IF;
    UPDATE public.recipe_ingredient_mappings SET ingredient_id='I907'
    WHERE ingredient_id='I908';
    UPDATE public.recipe_ingredient_aliases SET ingredient_id='I907'
    WHERE ingredient_id='I908';
    INSERT INTO public.recipe_ingredient_aliases(alias,ingredient_id)
    VALUES ('참치살','I907')
    ON CONFLICT (alias) DO UPDATE SET ingredient_id=EXCLUDED.ingredient_id;
    DELETE FROM public.recipe_ingredient_dictionary WHERE ingredient_id='I908';
END;
$merge$;
