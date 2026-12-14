-- 서버 조회 예시. :fridge_id, :lot_id는 사용하는 DB 드라이버의 바인딩 방식으로 치환.
-- 현재 보유 중인 각 묶음의 최신 상태 + 과거/최신 모든 기록에 작성된 메모.
SELECT c.*, coalesce(m.notes, '[]'::jsonb) AS notes
FROM public.fridge_ingredients_current c
LEFT JOIN LATERAL (
    SELECT jsonb_agg(jsonb_build_object(
        'id', n.id, 'notes', n.notes, 'ingredient_id', n.ingredient_id,
        'created_by', n.created_by, 'created_at', n.created_at,
        'updated_at', n.updated_at
    ) ORDER BY n.created_at, n.id) AS notes
    FROM public.fridge_ingredients_notes_by_lot n
    WHERE n.fridge_id = c.fridge_id AND n.lot_id = c.lot_id
) m ON true
WHERE c.fridge_id = :fridge_id AND c.is_available;

-- 한 묶음의 메모 목록만 조회할 때도 최신 기록 ID로 필터링하지 않는다.
SELECT * FROM public.fridge_ingredients_notes_by_lot
WHERE fridge_id = :fridge_id AND lot_id = :lot_id
ORDER BY created_at, id;
