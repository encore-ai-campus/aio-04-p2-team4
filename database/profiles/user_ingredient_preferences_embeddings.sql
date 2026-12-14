CREATE TABLE IF NOT EXISTS public.user_ingredient_preferences_embeddings (
    user_id uuid PRIMARY KEY REFERENCES public.profiles(id) ON DELETE CASCADE,
    preferences_version bigint NOT NULL DEFAULT 0 CHECK (preferences_version >= 0),
    embedding_text text,
    embedding extensions.vector(384),
    embedding_model text,
    embedding_version text,
    embedded_preferences_version bigint CHECK (
        embedded_preferences_version >= 0 AND embedded_preferences_version <= preferences_version),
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
        AND embedded_preferences_version IS NOT NULL
        AND embedded_preferences_version = preferences_version
        AND embedded_at IS NOT NULL))
);
ALTER TABLE public.user_ingredient_preferences_embeddings ENABLE ROW LEVEL SECURITY;
