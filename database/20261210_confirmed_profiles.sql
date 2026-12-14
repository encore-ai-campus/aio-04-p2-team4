BEGIN;

-- Keep the legacy username for clients that still supply it.
ALTER TABLE aimeal_private.account_settings ALTER COLUMN username DROP NOT NULL;

CREATE OR REPLACE FUNCTION aimeal_private.register_profile()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    legacy_name text := NEW.raw_user_meta_data->>'aimeal_username';
    display text := btrim(NEW.raw_user_meta_data->>'display_name');
BEGIN
    IF NEW.email_confirmed_at IS NULL
       OR (NEW.raw_user_meta_data->>'aimeal_signup' IS DISTINCT FROM 'true' AND legacy_name IS NULL) THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.email_confirmed_at IS NOT NULL THEN
        RETURN NEW;
    END IF;
    IF display IS NULL OR length(display) NOT BETWEEN 1 AND 40 OR NEW.email IS NULL
       OR (legacy_name IS NOT NULL AND legacy_name !~ '^[a-z0-9_]{3,30}$') THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'Invalid AImeal signup metadata';
    END IF;
    INSERT INTO public.profiles (id, email, display_name)
    VALUES (NEW.id, NEW.email, display)
    ON CONFLICT (id) DO NOTHING;
    INSERT INTO aimeal_private.account_settings (user_id, username)
    VALUES (NEW.id, legacy_name)
    ON CONFLICT (user_id) DO NOTHING;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS zz_aimeal_register_profile ON auth.users;
CREATE TRIGGER zz_aimeal_register_profile AFTER INSERT OR UPDATE OF email_confirmed_at ON auth.users
FOR EACH ROW EXECUTE FUNCTION aimeal_private.register_profile();

COMMIT;
