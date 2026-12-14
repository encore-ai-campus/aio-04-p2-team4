BEGIN;

-- Apply after supabase_accounts.sql. Serialize backfill with registration and profile writes.
LOCK TABLE auth.users, public.profiles IN SHARE ROW EXCLUSIVE MODE;

CREATE OR REPLACE FUNCTION aimeal_private.nickname_key(p_name text)
RETURNS text LANGUAGE sql IMMUTABLE STRICT SET search_path = '' AS $$
    SELECT lower(normalize(regexp_replace(p_name, '^[[:space:]]+|[[:space:]]+$', '', 'g'), NFC))
$$;

CREATE TABLE IF NOT EXISTS aimeal_private.nickname_claims (
    nickname_key text PRIMARY KEY CHECK (nickname_key <> ''),
    user_id uuid NOT NULL UNIQUE
);
ALTER TABLE aimeal_private.nickname_claims ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON aimeal_private.nickname_claims FROM PUBLIC, anon, authenticated;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM (
            SELECT id, aimeal_private.nickname_key(display_name) AS key FROM public.profiles
            UNION ALL
            SELECT u.id, aimeal_private.nickname_key(u.raw_user_meta_data->>'display_name')
            FROM auth.users u
            WHERE u.email_confirmed_at IS NULL
              AND u.raw_user_meta_data->>'aimeal_signup' = 'true'
              AND NOT EXISTS (SELECT 1 FROM public.profiles p WHERE p.id = u.id)
        ) AS names
        WHERE key <> ''
        GROUP BY key HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION 'Resolve existing duplicate AImeal nicknames before applying this migration';
    END IF;
END;
$$;

INSERT INTO aimeal_private.nickname_claims (nickname_key, user_id)
SELECT aimeal_private.nickname_key(p.display_name), p.id FROM public.profiles p
UNION ALL
SELECT aimeal_private.nickname_key(u.raw_user_meta_data->>'display_name'), u.id
FROM auth.users u
WHERE u.email_confirmed_at IS NULL
  AND u.raw_user_meta_data->>'aimeal_signup' = 'true'
  AND coalesce(aimeal_private.nickname_key(u.raw_user_meta_data->>'display_name'), '') <> ''
  AND NOT EXISTS (SELECT 1 FROM public.profiles p WHERE p.id = u.id)
ON CONFLICT (user_id) DO UPDATE SET nickname_key = excluded.nickname_key;

CREATE OR REPLACE FUNCTION aimeal_private.claim_nickname(p_user_id uuid, p_name text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    name_key text := aimeal_private.nickname_key(p_name);
BEGIN
    IF name_key IS NULL OR char_length(name_key) NOT BETWEEN 1 AND 40 THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'Invalid AImeal nickname';
    END IF;
    INSERT INTO aimeal_private.nickname_claims (nickname_key, user_id)
    VALUES (name_key, p_user_id)
    ON CONFLICT (user_id) DO UPDATE SET nickname_key = excluded.nickname_key;
EXCEPTION WHEN unique_violation THEN
    RAISE EXCEPTION USING ERRCODE = '23505', MESSAGE = 'AImeal nickname already in use';
END;
$$;

CREATE OR REPLACE FUNCTION aimeal_private.reserve_signup_nickname()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    IF NEW.raw_user_meta_data->>'aimeal_signup' = 'true' THEN
        PERFORM aimeal_private.claim_nickname(NEW.id, NEW.raw_user_meta_data->>'display_name');
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION aimeal_private.sync_profile_nickname()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        DELETE FROM aimeal_private.nickname_claims WHERE user_id = OLD.id;
        RETURN OLD;
    END IF;
    PERFORM aimeal_private.claim_nickname(NEW.id, NEW.display_name);
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION aimeal_private.release_signup_nickname()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.profiles WHERE id = OLD.id) THEN
        DELETE FROM aimeal_private.nickname_claims WHERE user_id = OLD.id;
    END IF;
    RETURN OLD;
END;
$$;

DROP TRIGGER IF EXISTS aimeal_reserve_signup_nickname ON auth.users;
CREATE TRIGGER aimeal_reserve_signup_nickname AFTER INSERT ON auth.users
FOR EACH ROW EXECUTE FUNCTION aimeal_private.reserve_signup_nickname();
DROP TRIGGER IF EXISTS aimeal_release_signup_nickname ON auth.users;
CREATE TRIGGER aimeal_release_signup_nickname AFTER DELETE ON auth.users
FOR EACH ROW EXECUTE FUNCTION aimeal_private.release_signup_nickname();
DROP TRIGGER IF EXISTS aimeal_sync_profile_nickname ON public.profiles;
CREATE TRIGGER aimeal_sync_profile_nickname AFTER INSERT OR UPDATE OF display_name OR DELETE ON public.profiles
FOR EACH ROW EXECUTE FUNCTION aimeal_private.sync_profile_nickname();

CREATE OR REPLACE FUNCTION public.aimeal_nickname_available(p_name text)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
    SELECT coalesce(char_length(aimeal_private.nickname_key(p_name)) BETWEEN 1 AND 40, false)
        AND NOT EXISTS (SELECT 1 FROM aimeal_private.nickname_claims
                        WHERE nickname_key = aimeal_private.nickname_key(p_name))
$$;

REVOKE ALL ON FUNCTION aimeal_private.claim_nickname(uuid, text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.aimeal_nickname_available(text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.aimeal_nickname_available(text) TO anon, authenticated;

COMMIT;
