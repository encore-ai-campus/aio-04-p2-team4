-- 레시피당 ingredients_raw 원문 하나를 그대로 임베딩한다.
-- embedding_text는 실제 입력문 복사본. 관계는 recipe_id FK로만 연결한다.
CREATE TABLE IF NOT EXISTS public.recipe_embeddings (
    recipe_id uuid PRIMARY KEY REFERENCES public.recipes(id) ON DELETE CASCADE,
    embedding_text text,
    embedding extensions.vector(384),
    embedding_model text,
    embedding_version text,
    embedding_status text NOT NULL DEFAULT 'pending'
        CHECK (embedding_status IN ('pending','processing','ready','failed')),
    embedded_at timestamptz,
    use_yn boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (embedding_status <> 'ready' OR (
        embedding IS NOT NULL
        AND NULLIF(btrim(embedding_text), '') IS NOT NULL
        AND NULLIF(btrim(embedding_model), '') IS NOT NULL
        AND NULLIF(btrim(embedding_version), '') IS NOT NULL
        AND embedded_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS recipe_embeddings_cosine_idx ON public.recipe_embeddings
    USING hnsw (embedding extensions.vector_cosine_ops)
    WHERE use_yn AND embedding_status = 'ready';
ALTER TABLE public.recipe_embeddings ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS recipe_embeddings_read ON public.recipe_embeddings;
CREATE POLICY recipe_embeddings_read ON public.recipe_embeddings FOR SELECT TO anon, authenticated
    USING (use_yn AND embedding_status = 'ready'
        AND EXISTS (SELECT 1 FROM public.recipes r WHERE r.id = recipe_id AND r.use_yn
                    AND r.ingredients_raw IS NOT DISTINCT FROM embedding_text));
GRANT SELECT ON public.recipe_embeddings TO anon, authenticated;
