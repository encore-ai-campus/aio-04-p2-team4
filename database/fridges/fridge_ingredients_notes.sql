-- 기록 ID에 연결하되, 화면에서는 같은 냉장고·lot_id의 메모를 모두 조회한다.
CREATE TABLE IF NOT EXISTS public.fridge_ingredients_notes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    notes text NOT NULL CHECK (btrim(notes) <> '') CHECK (char_length(notes) <= 500),
    ingredient_id uuid NOT NULL,
    fridge_id uuid NOT NULL,
    created_by uuid NOT NULL REFERENCES public.profiles(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (ingredient_id, fridge_id)
        REFERENCES public.fridge_ingredients(id, fridge_id)
);
CREATE INDEX IF NOT EXISTS idx_fridge_ingredients_notes_record
    ON public.fridge_ingredients_notes (ingredient_id, fridge_id, created_at, id);
ALTER TABLE public.fridge_ingredients_notes ENABLE ROW LEVEL SECURITY;
COMMENT ON COLUMN public.fridge_ingredients_notes.ingredient_id IS
    '메모를 연결한 재료 이력 ID. 최신 이력 ID와 달라도 같은 냉장고·lot_id의 메모로 표시.';

-- 메모와 재료 이력을 연결해 lot_id를 얻는다. 메모에는 lot_id 중복 저장 불필요.
CREATE OR REPLACE VIEW public.fridge_ingredients_notes_by_lot
WITH (security_invoker = true) AS
SELECT n.id, n.notes, n.ingredient_id, n.fridge_id, i.lot_id,
       n.created_by, n.created_at, n.updated_at
FROM public.fridge_ingredients_notes n
JOIN public.fridge_ingredients i
    ON i.id = n.ingredient_id AND i.fridge_id = n.fridge_id;
REVOKE ALL ON public.fridge_ingredients_notes_by_lot FROM anon, authenticated;
