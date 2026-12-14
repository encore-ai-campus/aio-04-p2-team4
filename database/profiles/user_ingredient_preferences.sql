CREATE TABLE IF NOT EXISTS public.user_ingredient_preferences (
    user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    ingredient_name text NOT NULL CHECK (btrim(ingredient_name) <> ''),
    preference text NOT NULL CHECK (preference IN ('like','dislike','exclude')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, ingredient_name)
);
ALTER TABLE public.user_ingredient_preferences ENABLE ROW LEVEL SECURITY;
