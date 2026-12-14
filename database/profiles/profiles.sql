-- DEMO ONLY: Auth FK/이메일 동기화는 회원가입 구현 후 연결한다.
-- 가입 전에는 자동 사용자 생성·더미 개인 정보를 적재하지 않는다.
CREATE TABLE IF NOT EXISTS public.profiles (
    id uuid PRIMARY KEY,
    email text,
    display_name text NOT NULL CHECK (btrim(display_name) <> ''),
    birth_date date,
    height_cm numeric(5,2) CHECK (height_cm > 0),
    weight_kg numeric(6,2) CHECK (weight_kg > 0),
    diet_code text NOT NULL DEFAULT 'unrestricted'
        CHECK (diet_code IN ('unrestricted','vegan','lacto_vegetarian',
                            'ovo_vegetarian','lacto_ovo','pescatarian')),
    goal_codes text[] NOT NULL DEFAULT '{}',
    allergen_codes text[] NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE public.profiles IS 'DEMO: id의 auth.users FK와 이메일 동기화 미연결. 가입 기능 구현 후 수정 필요.';
COMMENT ON COLUMN public.profiles.id IS 'DEMO UUID 자리. Auth FK/자동 생성 없음. 추후 auth.users.id와 동일하게 연결.';
COMMENT ON COLUMN public.profiles.email IS 'DEMO nullable. 추후 Auth 확정 이메일을 서버에서 동기화하고 정책에 따라 NOT NULL 적용.';
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
