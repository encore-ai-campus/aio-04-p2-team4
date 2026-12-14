-- 사용자 지정 8개 동의어 묶음. 각 첫 이름의 표준 ID를 유지한다.
-- 레몬(I311)과 레몬주스(I316)는 서로 다른 묶음이다.
-- 대두유 → 대두 등 가공 형태의 동일 취급도 사용자가 지정한 추천 정책이다.
DO $merge$
DECLARE item record;
BEGIN
    FOR item IN SELECT * FROM (VALUES
        ('I223', '대구살', 'I222', '대구'),
        ('I225', '대두유', 'I224', '대두'),
        ('I219', '당근주스', 'I218', '당근'),
        ('I228', '대추고', 'I227', '대추'),
        ('I229', '대추슬라이스', 'I227', '대추'),
        ('I230', '대추채', 'I227', '대추'),
        ('I313', '레몬껍질', 'I311', '레몬'),
        ('I318', '레몬청과육', 'I311', '레몬'),
        ('I317', '레몬즙', 'I316', '레몬주스'),
        ('I250', '동치미국물', 'I249', '동치미'),
        ('I353', '매실엑기스', 'I352', '매실액'),
        ('I354', '매실원액', 'I352', '매실액'),
        ('I356', '매실청', 'I352', '매실액')
    ) AS plan(source_id, source_name, target_id, target_name)
    LOOP
        IF NOT EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary
                       WHERE ingredient_id=item.target_id AND name=item.target_name)
           OR EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary
                      WHERE ingredient_id=item.source_id AND name<>item.source_name) THEN
            RAISE EXCEPTION '동의어 통합 대상 표준 ID가 예상과 다릅니다: %', item.source_name;
        END IF;
        UPDATE public.recipe_ingredient_mappings SET ingredient_id=item.target_id
        WHERE ingredient_id=item.source_id;
        UPDATE public.recipe_ingredient_aliases SET ingredient_id=item.target_id
        WHERE ingredient_id=item.source_id;
        INSERT INTO public.recipe_ingredient_aliases(alias, ingredient_id)
        VALUES (item.source_name, item.target_id)
        ON CONFLICT (alias) DO UPDATE SET ingredient_id=EXCLUDED.ingredient_id;
        DELETE FROM public.recipe_ingredient_dictionary WHERE ingredient_id=item.source_id;
    END LOOP;
END;
$merge$;
