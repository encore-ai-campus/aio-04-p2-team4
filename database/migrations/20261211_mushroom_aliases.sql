-- 사용자 지정 버섯 9종을 버섯(I1157)으로 통합한다.
-- 기존 동의어도 같은 ID로 연결하고 레시피 원문·수량·단위는 보존한다.
DO $merge$
DECLARE item record;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary
                   WHERE ingredient_id='I1157' AND name='버섯') THEN
        RAISE EXCEPTION '버섯 표준 ID가 예상과 다릅니다.';
    END IF;
    FOR item IN SELECT * FROM (VALUES
        ('I466','백목이버섯'), ('I576','새송이버섯'),
        ('I601','생표고버섯'), ('I62','건표고버섯'),
        ('I730','양송이버섯'), ('I731','양송이버섯밑동'),
        ('I1046','팽이버섯'), ('I1058','표고버섯'), ('I185','느타리버섯')
    ) AS plan(source_id, source_name)
    LOOP
        IF EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary
                   WHERE ingredient_id=item.source_id AND name<>item.source_name)
           OR EXISTS (SELECT 1 FROM public.recipe_ingredient_dictionary
                      WHERE name=item.source_name AND ingredient_id NOT IN (item.source_id,'I1157')) THEN
            RAISE EXCEPTION '버섯 동의어 통합 대상 ID가 예상과 다릅니다: %', item.source_name;
        END IF;
        UPDATE public.recipe_ingredient_mappings SET ingredient_id='I1157'
        WHERE ingredient_id=item.source_id;
        UPDATE public.recipe_ingredient_aliases SET ingredient_id='I1157'
        WHERE ingredient_id=item.source_id;
        INSERT INTO public.recipe_ingredient_aliases(alias,ingredient_id)
        VALUES (item.source_name,'I1157')
        ON CONFLICT (alias) DO UPDATE SET ingredient_id=EXCLUDED.ingredient_id;
        DELETE FROM public.recipe_ingredient_dictionary WHERE ingredient_id=item.source_id;
    END LOOP;
END;
$merge$;
