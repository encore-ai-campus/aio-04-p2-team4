-- 일반 재료명 버섯을 추가한다. 개별 버섯 종류와 레시피 매핑은 변경하지 않는다.
DO $ingredient$
DECLARE target_id text;
BEGIN
    SELECT ingredient_id INTO target_id FROM public.recipe_ingredient_dictionary
    WHERE name='버섯';
    IF target_id IS NULL THEN
        IF EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary WHERE ingredient_id='I1157') THEN
            RAISE EXCEPTION 'I1157이 이미 다른 재료에 사용되고 있습니다.';
        END IF;
        target_id := 'I1157';
        INSERT INTO public.recipe_ingredient_dictionary(ingredient_id,name)
        VALUES (target_id,'버섯');
    END IF;
    IF EXISTS (SELECT 1 FROM public.recipe_ingredient_aliases
               WHERE alias='버섯' AND ingredient_id<>target_id) THEN
        RAISE EXCEPTION '버섯 동의어가 다른 표준 ID에 연결되어 있습니다.';
    END IF;
    INSERT INTO public.recipe_ingredient_aliases(alias,ingredient_id)
    VALUES ('버섯',target_id) ON CONFLICT (alias) DO NOTHING;
END;
$ingredient$;
