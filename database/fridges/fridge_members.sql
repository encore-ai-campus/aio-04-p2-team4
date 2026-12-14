CREATE TABLE IF NOT EXISTS public.fridge_members (
    fridge_id uuid NOT NULL REFERENCES public.fridges(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES public.profiles(id),
    use_yn boolean NOT NULL DEFAULT true,
    joined_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (fridge_id, user_id)
);
CREATE INDEX IF NOT EXISTS fridge_members_user_idx ON public.fridge_members(user_id, fridge_id);
ALTER TABLE public.fridge_members ENABLE ROW LEVEL SECURITY;
