-- 참치액을 기존 액젓 묶음(멸치간장 I379)에 연결한다.
DO $alias$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary
                   WHERE ingredient_id='I379' AND name='멸치간장')
       OR NOT EXISTS (SELECT 1 FROM public.recipe_ingredient_aliases
                      WHERE alias='액젓' AND ingredient_id='I379')
       OR EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary
                  WHERE name='참치액' AND ingredient_id<>'I379')
       OR EXISTS (SELECT 1 FROM public.recipe_ingredient_aliases
                  WHERE alias='참치액' AND ingredient_id<>'I379') THEN
        RAISE EXCEPTION '참치액 동의어 연결이 기존 표준 재료와 충돌합니다.';
    END IF;
    INSERT INTO public.recipe_ingredient_aliases(alias,ingredient_id)
    VALUES ('참치액','I379') ON CONFLICT (alias) DO NOTHING;
END;
$alias$;
