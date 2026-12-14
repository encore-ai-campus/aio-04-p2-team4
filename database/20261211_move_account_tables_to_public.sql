-- Run after the account, nickname and profile migrations.
BEGIN;

SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '30s';

ALTER TABLE aimeal_private.account_settings SET SCHEMA public;
ALTER TABLE aimeal_private.invitations SET SCHEMA public;
ALTER TABLE aimeal_private.nickname_claims SET SCHEMA public;

-- Keep the same access boundary even though public is exposed to the Data API.
REVOKE ALL ON TABLE public.account_settings, public.invitations, public.nickname_claims
    FROM PUBLIC, anon, authenticated;
REVOKE ALL ON SEQUENCE public.invitations_id_seq FROM PUBLIC, anon, authenticated;

-- PostgreSQL keeps foreign keys, triggers and view dependencies on the same objects.
-- Function bodies use qualified names and need their table references updated.
DO $$
DECLARE
    definition text;
    old_reference constant text := 'aimeal_private\.(account_settings|invitations|nickname_claims)\M';
BEGIN
    FOR definition IN
        SELECT pg_get_functiondef(p.oid)
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE p.prokind = 'f' AND p.prosrc ~ old_reference
          AND (
              (n.nspname = 'public' AND p.proname IN (
                  'aimeal_invitation_target', 'aimeal_invite', 'aimeal_login_email',
                  'aimeal_member', 'aimeal_members', 'aimeal_nickname_available',
                  'aimeal_profile', 'aimeal_respond_invitation', 'aimeal_save_profile'
              ))
              OR (n.nspname = 'aimeal_private' AND p.proname IN (
                  'claim_nickname', 'register_profile', 'release_signup_nickname', 'sync_profile_nickname'
              ))
          )
    LOOP
        EXECUTE regexp_replace(definition, old_reference, 'public.\1', 'g');
    END LOOP;

    IF EXISTS (SELECT 1 FROM pg_proc WHERE prokind = 'f' AND prosrc ~ old_reference) THEN
        RAISE EXCEPTION 'A function still refers to a moved account table';
    END IF;
END;
$$;

-- Older recommendation servers can continue reading during rollout.
CREATE VIEW aimeal_private.account_settings WITH (security_invoker = true) AS
    SELECT user_id, diet, allergy_status, allergy, excluded_ingredients, shared
    FROM public.account_settings;
REVOKE ALL ON TABLE aimeal_private.account_settings FROM PUBLIC, anon, authenticated;

NOTIFY pgrst, 'reload schema';

COMMIT;
