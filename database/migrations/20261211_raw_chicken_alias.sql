-- 생닭을 기존 닭고기(I205)의 동의어로 추가한다.
DO $alias$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary
                   WHERE ingredient_id='I205' AND name='닭고기')
       OR EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary
                  WHERE name='생닭' AND ingredient_id<>'I205')
       OR EXISTS (SELECT 1 FROM public.recipe_ingredient_aliases
                  WHERE alias='생닭' AND ingredient_id<>'I205') THEN
        RAISE EXCEPTION '생닭 동의어 연결이 기존 표준 재료와 충돌합니다.';
    END IF;
    INSERT INTO public.recipe_ingredient_aliases(alias,ingredient_id)
    VALUES ('생닭','I205') ON CONFLICT (alias) DO NOTHING;
END;
$alias$;
