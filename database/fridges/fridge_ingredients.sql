-- 이 테이블은 현재 재고가 아니라 입력·수정 이력이다. 기존 행 UPDATE/DELETE 금지.
CREATE TABLE IF NOT EXISTS public.fridge_ingredients (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    record_no bigint GENERATED ALWAYS AS IDENTITY UNIQUE NOT NULL,
    fridge_id uuid NOT NULL REFERENCES public.fridges(id) ON DELETE CASCADE,
    lot_id uuid NOT NULL,
    ingredient_name text NOT NULL CHECK (btrim(ingredient_name) <> ''),
    display_name text,
    quantity numeric(12,3),
    total_quantity numeric(12,3) CHECK (total_quantity >= 0),
    unit text CHECK (unit IS NULL OR btrim(unit) <> ''),
    storage_method text NOT NULL CHECK (storage_method IN ('냉동보관','냉장보관','실온보관')),
    use_by_date date,
    is_available boolean NOT NULL DEFAULT true,
    created_by uuid NOT NULL REFERENCES public.profiles(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, fridge_id),
    CHECK (quantity IS NULL OR unit IS NOT NULL),
    CHECK (total_quantity IS NULL OR unit IS NOT NULL),
    CHECK (total_quantity IS NULL
        OR (total_quantity > 0 AND is_available)
        OR (total_quantity = 0 AND NOT is_available))
);
CREATE INDEX IF NOT EXISTS idx_fridge_ingredients_latest
    ON public.fridge_ingredients (fridge_id, lot_id, record_no DESC);
ALTER TABLE public.fridge_ingredients ENABLE ROW LEVEL SECURITY;
COMMENT ON COLUMN public.fridge_ingredients.quantity IS
    '이번 증감량: 구매는 양수, 사용은 음수, 보관방법·소비기한만 수정하면 0, 수량 미상은 NULL.';
COMMENT ON COLUMN public.fridge_ingredients.total_quantity IS
    '트리거가 계산한 묶음별 잔액. 최신 행만 현재 재고로 사용. 직접 지정한 값은 무시.';
COMMENT ON COLUMN public.fridge_ingredients.lot_id IS
    '한 종류 재료의 구매·보관 묶음 ID. 같이 등록한 서로 다른 재료에는 각각 다른 UUID 발급. 해당 묶음의 소비·수정은 기존 UUID 유지.';
COMMENT ON COLUMN public.fridge_ingredients.use_by_date IS
    '소비기한. NULL과 과거 날짜 허용. 같은 묶음의 수정 기록에 변경 날짜 저장.';

-- 반드시 최신 기록을 선택한 다음 is_available로 필터링한다.
CREATE OR REPLACE VIEW public.fridge_ingredients_current
WITH (security_invoker = true) AS
SELECT DISTINCT ON (fridge_id, lot_id) *
FROM public.fridge_ingredients
ORDER BY fridge_id, lot_id, record_no DESC;
REVOKE ALL ON public.fridge_ingredients_current FROM anon, authenticated;

COMMENT ON COLUMN public.fridge_ingredients.storage_method IS
    '냉동보관/냉장보관/실온보관 중 하나. 기본값 없음. 보관방법 수정은 같은 묶음의 새 기록으로 저장.';
