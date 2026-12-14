-- Apply after database/profiles/profiles.sql and after reviewing the development project's existing Auth triggers and policies.
BEGIN;

DO $$
DECLARE
    profile_id smallint;
    auth_id smallint;
BEGIN
    SELECT attnum INTO STRICT profile_id FROM pg_attribute
    WHERE attrelid = 'public.profiles'::regclass AND attname = 'id' AND NOT attisdropped;
    SELECT attnum INTO STRICT auth_id FROM pg_attribute
    WHERE attrelid = 'auth.users'::regclass AND attname = 'id' AND NOT attisdropped;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE contype = 'f' AND conrelid = 'public.profiles'::regclass
          AND confrelid = 'auth.users'::regclass
          AND conkey = ARRAY[profile_id] AND confkey = ARRAY[auth_id]
    ) THEN
        -- Enforce the Auth ID for new profiles while keeping any pre-Auth demo rows intact.
        ALTER TABLE public.profiles ADD CONSTRAINT aimeal_profiles_auth_user_fkey
            FOREIGN KEY (id) REFERENCES auth.users(id) NOT VALID;
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_constraint WHERE conrelid = 'public.profiles'::regclass
          AND conname = 'aimeal_profiles_auth_user_fkey' AND NOT convalidated
    ) AND NOT EXISTS (
        SELECT 1 FROM public.profiles p LEFT JOIN auth.users u ON u.id = p.id WHERE u.id IS NULL
    ) THEN
        ALTER TABLE public.profiles VALIDATE CONSTRAINT aimeal_profiles_auth_user_fkey;
    END IF;
END;
$$;

CREATE SCHEMA IF NOT EXISTS aimeal_private;
REVOKE ALL ON SCHEMA aimeal_private FROM PUBLIC, anon, authenticated;

CREATE TABLE IF NOT EXISTS aimeal_private.account_settings (
    user_id uuid PRIMARY KEY REFERENCES public.profiles(id) ON DELETE CASCADE,
    constitution text,
    diet text NOT NULL DEFAULT '일반 식단',
    allergy_status text CHECK (allergy_status IN ('yes', 'no')),
    allergy text,
    excluded_ingredients text,
    shared boolean NOT NULL DEFAULT false
);
ALTER TABLE aimeal_private.account_settings ENABLE ROW LEVEL SECURITY;

-- Existing installations retain the old private column for compatibility with their data.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_attribute
               WHERE attrelid = 'aimeal_private.account_settings'::regclass
                 AND attname = 'username' AND NOT attisdropped) THEN
        ALTER TABLE aimeal_private.account_settings ALTER COLUMN username DROP NOT NULL;
    END IF;
END;
$$;

CREATE TABLE IF NOT EXISTS aimeal_private.invitations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    recipient_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    status text NOT NULL CHECK (status IN ('pending', 'accepted', 'declined', 'cancelled')),
    CHECK (owner_id <> recipient_id)
);
ALTER TABLE aimeal_private.invitations ENABLE ROW LEVEL SECURITY;
CREATE UNIQUE INDEX IF NOT EXISTS aimeal_active_invitation
    ON aimeal_private.invitations(owner_id, recipient_id) WHERE status IN ('pending', 'accepted');

CREATE TABLE IF NOT EXISTS aimeal_private.consumption (
    user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    completion_id text NOT NULL,
    ingredient text NOT NULL,
    unit text NOT NULL,
    amount numeric NOT NULL CHECK (amount > 0),
    consumed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, completion_id, ingredient, unit)
);
ALTER TABLE aimeal_private.consumption ENABLE ROW LEVEL SECURITY;

CREATE OR REPLACE FUNCTION aimeal_private.register_profile()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    display text := btrim(new.raw_user_meta_data->>'display_name');
BEGIN
    -- Other Auth flows may already create their own profile.
    IF new.raw_user_meta_data->>'aimeal_signup' IS DISTINCT FROM 'true' OR new.email_confirmed_at IS NULL THEN
        RETURN new;
    END IF;
    IF TG_OP = 'UPDATE' AND old.email_confirmed_at IS NOT NULL THEN
        RETURN new;
    END IF;
    IF display IS NULL OR length(display) NOT BETWEEN 1 AND 40 OR new.email IS NULL THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'Invalid AImeal signup metadata';
    END IF;
    INSERT INTO public.profiles (id, email, display_name)
    VALUES (new.id, new.email, display)
    ON CONFLICT (id) DO UPDATE SET email = EXCLUDED.email;
    INSERT INTO aimeal_private.account_settings(user_id) VALUES (new.id) ON CONFLICT (user_id) DO NOTHING;
    RETURN new;
END;
$$;

-- The suffix lets the conventional trigger on_auth_user_created run first.
DROP TRIGGER IF EXISTS zz_aimeal_register_profile ON auth.users;
CREATE TRIGGER zz_aimeal_register_profile AFTER INSERT OR UPDATE OF email_confirmed_at ON auth.users
FOR EACH ROW EXECUTE FUNCTION aimeal_private.register_profile();

CREATE OR REPLACE FUNCTION aimeal_private.sync_verified_email()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    UPDATE public.profiles SET email = new.email, updated_at = now() WHERE id = new.id;
    RETURN new;
END;
$$;
DROP TRIGGER IF EXISTS zz_aimeal_sync_verified_email ON auth.users;
CREATE TRIGGER zz_aimeal_sync_verified_email AFTER UPDATE OF email ON auth.users
FOR EACH ROW WHEN (new.email IS NOT NULL AND old.email IS DISTINCT FROM new.email
                  AND new.email_confirmed_at IS NOT NULL)
EXECUTE FUNCTION aimeal_private.sync_verified_email();

DROP FUNCTION IF EXISTS public.aimeal_login_email(text);
DROP FUNCTION IF EXISTS public.aimeal_invite(text);
DROP FUNCTION IF EXISTS public.aimeal_invitation_target(text);

CREATE OR REPLACE FUNCTION aimeal_private.profile_consumption_events(p_user_id uuid)
RETURNS TABLE (event_key text, ingredient text, unit text, amount numeric)
LANGUAGE plpgsql STABLE SET search_path = '' AS $$
BEGIN
    RETURN QUERY
    SELECT 'profile:' || c.completion_id, c.ingredient, c.unit, c.amount
    FROM aimeal_private.consumption c
    WHERE c.user_id = p_user_id AND c.consumed_at BETWEEN now() - interval '30 days' AND now();

    IF to_regclass('aimeal_home.consumptions') IS NOT NULL THEN
        RETURN QUERY
        SELECT 'home:' || c.id::text, c.name, c.unit, c.amount
        FROM aimeal_home.consumptions c
        WHERE c.actor_id = p_user_id AND c.at::timestamptz BETWEEN now() - interval '30 days' AND now();
    ELSIF to_regclass('public.consumptions') IS NOT NULL THEN
        RETURN QUERY
        SELECT 'home:' || c.id::text, c.name, c.unit, c.amount
        FROM public.consumptions c
        WHERE c.actor_id = p_user_id AND c.at::timestamptz BETWEEN now() - interval '30 days' AND now();
    END IF;
END;
$$;
REVOKE ALL ON FUNCTION aimeal_private.profile_consumption_events(uuid) FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.aimeal_profile()
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    current_id uuid := auth.uid();
    result jsonb;
BEGIN
    WITH events AS MATERIALIZED (
        SELECT * FROM aimeal_private.profile_consumption_events(current_id)
    )
    SELECT jsonb_build_object(
        'id', p.id, 'name', p.display_name, 'email', p.email,
        'birth', p.birth_date, 'height', p.height_cm, 'weight', p.weight_kg,
        'constitution', s.constitution, 'diet', s.diet, 'allergy', s.allergy,
        'allergy_status', s.allergy_status, 'excluded_ingredients', s.excluded_ingredients,
        'shared', s.shared,
        'consumption', COALESCE((
            SELECT jsonb_agg(to_jsonb(r) ORDER BY r.uses DESC, r.name)
            FROM (
                SELECT c.ingredient AS name, count(DISTINCT c.event_key) AS uses,
                    (SELECT jsonb_agg(to_jsonb(a) ORDER BY a.unit) FROM (
                        SELECT d.unit, round(sum(d.amount), 6) AS total
                        FROM events d
                        WHERE d.ingredient = c.ingredient
                        GROUP BY d.unit
                    ) a) AS amounts
                FROM events c
                GROUP BY c.ingredient ORDER BY uses DESC, c.ingredient LIMIT 5
            ) r
        ), '[]'::jsonb))
    INTO result
    FROM public.profiles p
    JOIN aimeal_private.account_settings s ON s.user_id = p.id
    WHERE p.id = current_id;
    IF result IS NULL THEN
        RAISE no_data_found;
    END IF;
    RETURN result;
END;
$$;

CREATE OR REPLACE FUNCTION public.aimeal_save_profile(p_changes jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    current_id uuid := auth.uid();
    next_status text;
    next_allergy text;
    next_diet text := p_changes->>'diet';
    next_allergen_codes text[] := '{}';
BEGIN
    IF current_id IS NULL THEN RAISE no_data_found; END IF;
    SELECT CASE WHEN p_changes ? 'allergy_status' THEN p_changes->>'allergy_status' ELSE allergy_status END,
           CASE WHEN p_changes ? 'allergy' THEN nullif(btrim(p_changes->>'allergy'), '') ELSE allergy END
    INTO next_status, next_allergy
    FROM aimeal_private.account_settings WHERE user_id = current_id FOR UPDATE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;

    IF next_status = 'yes' AND next_allergy IS NULL THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'Allergy details are required';
    END IF;
    IF length(p_changes->>'name') > 40 OR btrim(p_changes->>'name') IS NULL
       OR btrim(p_changes->>'name') = ''
       OR length(next_allergy) > 80 OR length(p_changes->>'constitution') > 40
       OR length(p_changes->>'excluded_ingredients') > 80
       OR (p_changes->>'birth')::date > current_date
       OR (p_changes->>'height')::numeric NOT BETWEEN 50 AND 250
       OR (p_changes->>'weight')::numeric NOT BETWEEN 10 AND 300
       OR next_diet NOT IN (
           '일반 식단','한식','일식','중식','고단백 식단','저탄수 식단','저염 식단',
           '간편 식단','비건 식단','유제품·달걀 허용 채식','채소 중심 식단'
       ) THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'Invalid profile fields';
    END IF;

    IF next_status = 'yes' AND (p_changes ? 'allergy_status' OR p_changes ? 'allergy') THEN
        SELECT coalesce(array_agg(DISTINCT code ORDER BY code), '{}') INTO next_allergen_codes
        FROM (
            SELECT CASE btrim(lower(entry))
                WHEN '우유' THEN 'milk'
                WHEN '땅콩' THEN 'peanut'
                WHEN '계란' THEN 'egg'
                WHEN '달걀' THEN 'egg'
                WHEN '난류' THEN 'egg'
                WHEN '밀' THEN 'wheat'
                WHEN '대두' THEN 'soy'
                WHEN '새우' THEN 'shrimp'
                WHEN '게' THEN 'crab'
                WHEN '호두' THEN 'walnut'
                WHEN '잣' THEN 'pine_nut'
                ELSE nullif(btrim(lower(entry)), '')
            END AS code
            FROM regexp_split_to_table(next_allergy, '[,;·\n\r]+') AS entries(entry)
        ) normalized
        WHERE code IS NOT NULL;
        IF cardinality(next_allergen_codes) = 0 THEN
            RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'Allergy details are required';
        END IF;
    END IF;

    UPDATE public.profiles SET
        display_name = btrim(p_changes->>'name'),
        birth_date = CASE WHEN p_changes ? 'birth' THEN (p_changes->>'birth')::date ELSE birth_date END,
        height_cm = CASE WHEN p_changes ? 'height' THEN (p_changes->>'height')::numeric ELSE height_cm END,
        weight_kg = CASE WHEN p_changes ? 'weight' THEN (p_changes->>'weight')::numeric ELSE weight_kg END,
        diet_code = CASE WHEN next_diet IS NULL THEN diet_code
                         WHEN next_diet = '비건 식단' THEN 'vegan'
                         WHEN next_diet = '유제품·달걀 허용 채식' THEN 'lacto_ovo'
                         ELSE 'unrestricted' END,
        goal_codes = CASE WHEN next_diet IS NULL THEN goal_codes ELSE
            ARRAY(SELECT goal FROM unnest(goal_codes) AS goals(goal)
                  WHERE goal NOT IN ('high_protein','plant_forward','low_carb','low_sodium','quick')) ||
            CASE next_diet WHEN '고단백 식단' THEN ARRAY['high_protein']
                           WHEN '채소 중심 식단' THEN ARRAY['plant_forward']
                           WHEN '저탄수 식단' THEN ARRAY['low_carb']
                           WHEN '저염 식단' THEN ARRAY['low_sodium']
                           WHEN '간편 식단' THEN ARRAY['quick']
                           ELSE '{}'::text[] END END,
        allergen_codes = CASE WHEN p_changes ? 'allergy_status' OR p_changes ? 'allergy'
                             THEN next_allergen_codes ELSE allergen_codes END,
        updated_at = now()
    WHERE id = current_id;

    UPDATE aimeal_private.account_settings SET
        constitution = CASE WHEN p_changes ? 'constitution' THEN nullif(btrim(p_changes->>'constitution'), '') ELSE constitution END,
        diet = COALESCE(next_diet, diet),
        allergy_status = next_status,
        allergy = CASE WHEN next_status = 'no' THEN NULL ELSE next_allergy END,
        excluded_ingredients = CASE WHEN p_changes ? 'excluded_ingredients'
            THEN nullif(btrim(p_changes->>'excluded_ingredients'), '') ELSE excluded_ingredients END,
        shared = COALESCE((p_changes->>'shared')::boolean, shared)
    WHERE user_id = current_id;
    RETURN public.aimeal_profile();
END;
$$;

CREATE OR REPLACE FUNCTION aimeal_private.invitable_account(p_email text)
RETURNS uuid LANGUAGE plpgsql STABLE SET search_path = '' AS $$
DECLARE
    current_id uuid := auth.uid();
    target_id uuid;
BEGIN
    IF current_id IS NULL THEN RAISE no_data_found; END IF;
    SELECT u.id INTO STRICT target_id
    FROM auth.users u JOIN aimeal_private.account_settings s ON s.user_id = u.id
    WHERE lower(u.email) = lower(btrim(p_email)) AND u.email_confirmed_at IS NOT NULL;
    IF target_id = current_id THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'Cannot invite yourself';
    END IF;
    IF EXISTS (SELECT 1 FROM aimeal_private.invitations
       WHERE owner_id = current_id AND recipient_id = target_id AND status IN ('pending','accepted')) THEN
        RAISE unique_violation;
    END IF;
    RETURN target_id;
EXCEPTION WHEN too_many_rows THEN
    RAISE no_data_found;
END;
$$;
REVOKE ALL ON FUNCTION aimeal_private.invitable_account(text) FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.aimeal_invitation_target_by_email(p_email text)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
    SELECT jsonb_build_object('name', display_name)
    FROM public.profiles WHERE id = aimeal_private.invitable_account(p_email);
$$;

CREATE OR REPLACE FUNCTION public.aimeal_invite_by_email(p_email text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE result jsonb;
BEGIN
    INSERT INTO aimeal_private.invitations (owner_id, recipient_id, status)
    VALUES (auth.uid(), aimeal_private.invitable_account(p_email), 'pending')
    RETURNING jsonb_build_object('id',id,'status',status) INTO result;
    RETURN result;
END;
$$;

CREATE OR REPLACE FUNCTION public.aimeal_members()
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
    WITH members AS (
        SELECT i.id, i.status, i.owner_id = auth.uid() AS sent, p.display_name AS name
        FROM aimeal_private.invitations i
        JOIN public.profiles p ON p.id = CASE WHEN i.owner_id = auth.uid() THEN i.recipient_id ELSE i.owner_id END
        WHERE auth.uid() IN (i.owner_id, i.recipient_id) AND i.status IN ('pending','accepted')
    )
    SELECT jsonb_build_object(
        'sent', COALESCE(jsonb_agg(to_jsonb(m) - 'sent' ORDER BY m.id DESC) FILTER (WHERE m.sent), '[]'::jsonb),
        'received', COALESCE(jsonb_agg(to_jsonb(m) - 'sent' ORDER BY m.id DESC) FILTER (WHERE NOT m.sent), '[]'::jsonb)
    ) FROM members m;
$$;

CREATE OR REPLACE FUNCTION public.aimeal_member(p_invitation bigint)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = '' AS $$
DECLARE result jsonb;
BEGIN
    SELECT jsonb_build_object('name',p.display_name,'role',
        CASE WHEN p.id = i.owner_id THEN '소유자' ELSE '구성원' END)
    INTO result FROM aimeal_private.invitations i
    JOIN public.profiles p ON p.id = CASE WHEN i.owner_id = auth.uid() THEN i.recipient_id ELSE i.owner_id END
    WHERE i.id = p_invitation AND auth.uid() IN (i.owner_id, i.recipient_id) AND i.status = 'accepted';
    IF result IS NULL THEN RAISE no_data_found; END IF;
    RETURN result;
END;
$$;

CREATE OR REPLACE FUNCTION public.aimeal_respond_invitation(p_invitation bigint, p_action text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE result jsonb;
BEGIN
    UPDATE aimeal_private.invitations SET status =
        CASE p_action WHEN 'accept' THEN 'accepted' WHEN 'decline' THEN 'declined' ELSE 'cancelled' END
    WHERE id = p_invitation AND status = 'pending'
    AND ((p_action = 'cancel' AND owner_id = auth.uid())
      OR (p_action IN ('accept','decline') AND recipient_id = auth.uid()))
    RETURNING jsonb_build_object('id',id,'status',status) INTO result;
    IF result IS NULL THEN RAISE no_data_found; END IF;
    RETURN result;
END;
$$;

REVOKE ALL ON FUNCTION public.aimeal_profile(), public.aimeal_save_profile(jsonb),
    public.aimeal_invitation_target_by_email(text), public.aimeal_invite_by_email(text), public.aimeal_members(),
    public.aimeal_member(bigint), public.aimeal_respond_invitation(bigint,text)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.aimeal_profile(), public.aimeal_save_profile(jsonb),
    public.aimeal_invitation_target_by_email(text), public.aimeal_invite_by_email(text), public.aimeal_members(),
    public.aimeal_member(bigint), public.aimeal_respond_invitation(bigint,text)
    TO authenticated;

-- Add the app's own-read rule. Existing team SELECT policies need review before rollout.
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS aimeal_read_own_profile ON public.profiles;
CREATE POLICY aimeal_read_own_profile ON public.profiles FOR SELECT TO authenticated USING (id = auth.uid());
GRANT SELECT ON public.profiles TO authenticated;

COMMIT;
