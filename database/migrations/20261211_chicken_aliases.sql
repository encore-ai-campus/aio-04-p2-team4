-- 닭·닭고기·닭안심살만 닭고기(I205)로 통합한다.
-- 다른 닭 부위의 표준 ID와 기존 동의어는 변경하지 않는다.
DO $merge$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM public.recipe_ingredient_dictionary
        WHERE ingredient_id = 'I205' AND name = '닭고기'
    ) OR EXISTS (
        SELECT 1 FROM public.recipe_ingredient_dictionary
        WHERE (ingredient_id = 'I203' AND name <> '닭')
           OR (ingredient_id = 'I213' AND name <> '닭안심살')
    ) THEN
        RAISE EXCEPTION '닭고기 통합 대상 ID가 예상과 다릅니다.';
    END IF;
    UPDATE public.recipe_ingredient_mappings SET ingredient_id = 'I205'
    WHERE ingredient_id IN ('I203', 'I213');
    UPDATE public.recipe_ingredient_aliases SET ingredient_id = 'I205'
    WHERE ingredient_id IN ('I203', 'I213');
    INSERT INTO public.recipe_ingredient_aliases(alias, ingredient_id)
    VALUES ('닭', 'I205'), ('닭고기', 'I205'), ('닭안심살', 'I205')
    ON CONFLICT (alias) DO UPDATE SET ingredient_id = EXCLUDED.ingredient_id;
    -- 이름 사전도 lookup에 참여하므로 이전 행을 남겨 중복 매칭되지 않게 한다.
    DELETE FROM public.recipe_ingredient_dictionary WHERE ingredient_id IN ('I203', 'I213');
END;
$merge$;
