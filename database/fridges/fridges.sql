-- 재료명 목록 캐시. 버전은 재고 기록 수가 아니라 현재 보유 재료명 집합이 바뀔 때만 증가.
CREATE TABLE IF NOT EXISTS public.fridges (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL CHECK (btrim(name) <> ''),
    created_by uuid NOT NULL REFERENCES public.profiles(id),
    use_yn boolean NOT NULL DEFAULT true,
    ingredients_version bigint NOT NULL DEFAULT 0 CHECK (ingredients_version >= 0),
    embedding_text text,
    embedding extensions.vector(384),
    embedding_model text,
    embedding_version text,
    embedded_ingredients_version bigint CHECK (
        embedded_ingredients_version >= 0 AND embedded_ingredients_version <= ingredients_version),
    embedding_status text NOT NULL DEFAULT 'empty'
        CHECK (embedding_status IN ('empty','pending','processing','ready','failed')),
    embedded_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (embedding_status <> 'ready' OR (
        embedding IS NOT NULL
        AND NULLIF(btrim(embedding_text), '') IS NOT NULL
        AND NULLIF(btrim(embedding_model), '') IS NOT NULL
        AND NULLIF(btrim(embedding_version), '') IS NOT NULL
        AND embedded_ingredients_version IS NOT NULL
        AND embedded_ingredients_version = ingredients_version
        AND embedded_at IS NOT NULL))
);
ALTER TABLE public.fridges ENABLE ROW LEVEL SECURITY;
