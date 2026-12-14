CREATE TABLE IF NOT EXISTS public.recipe_steps (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recipe_id uuid NOT NULL REFERENCES public.recipes(id) ON DELETE CASCADE,
    source_step_no smallint NOT NULL CHECK (source_step_no BETWEEN 1 AND 20),
    instruction text,
    source_image_url text,
    created_at timestamptz NOT NULL DEFAULT now(),
    use_yn boolean NOT NULL DEFAULT true,
    UNIQUE (recipe_id, source_step_no),
    CHECK (NULLIF(btrim(instruction), '') IS NOT NULL
        OR NULLIF(btrim(source_image_url), '') IS NOT NULL)
);
ALTER TABLE public.recipe_steps ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS recipe_steps_read ON public.recipe_steps;
CREATE POLICY recipe_steps_read ON public.recipe_steps FOR SELECT TO anon, authenticated
    USING (use_yn AND EXISTS (SELECT 1 FROM public.recipes r WHERE r.id = recipe_id AND r.use_yn));
GRANT SELECT ON public.recipe_steps TO anon, authenticated;
