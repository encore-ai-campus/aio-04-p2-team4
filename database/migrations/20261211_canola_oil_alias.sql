-- 카놀라유를 식용유의 동의어로 통합한다.
-- 사전 이름도 추천 lookup에 참여하므로 I945를 남기면 두 ID로 매칭된다.
-- 원문/수량/단위/전처리/매핑 UUID는 그대로 보존하고 표준 ID만 통합한다.
DO $merge$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM public.recipe_ingredient_dictionary
        WHERE ingredient_id = 'I672' AND name = '식용유'
    ) THEN
        RAISE EXCEPTION '식용유 표준 ID가 예상과 다릅니다.';
    END IF;
    IF EXISTS (
        SELECT 1 FROM public.recipe_ingredient_dictionary
        WHERE ingredient_id = 'I945' AND name <> '카놀라유'
    ) THEN
        RAISE EXCEPTION '카놀라유 표준 ID가 예상과 다릅니다.';
    END IF;
    UPDATE public.recipe_ingredient_mappings SET ingredient_id = 'I672'
    WHERE ingredient_id = 'I945';
    UPDATE public.recipe_ingredient_aliases SET ingredient_id = 'I672'
    WHERE ingredient_id = 'I945';
    INSERT INTO public.recipe_ingredient_aliases(alias, ingredient_id)
    VALUES ('카놀라유', 'I672')
    ON CONFLICT (alias) DO UPDATE SET ingredient_id = EXCLUDED.ingredient_id;
    DELETE FROM public.recipe_ingredient_dictionary WHERE ingredient_id = 'I945';
END;
$merge$;
