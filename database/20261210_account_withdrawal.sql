BEGIN;

CREATE OR REPLACE FUNCTION public.aimeal_withdraw_account(p_user_id uuid)
RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
BEGIN
    PERFORM 1 FROM auth.users WHERE id = p_user_id FOR UPDATE;
    IF NOT FOUND THEN
        RETURN 'missing';
    END IF;

    PERFORM 1 FROM public.profiles WHERE id = p_user_id FOR UPDATE;
    IF EXISTS (SELECT 1 FROM public.fridges WHERE created_by = p_user_id) THEN
        RETURN 'owns_fridge';
    END IF;

    BEGIN
        DELETE FROM public.fridge_members WHERE user_id = p_user_id;
        DELETE FROM public.profiles WHERE id = p_user_id;
        DELETE FROM auth.users WHERE id = p_user_id;
    EXCEPTION WHEN foreign_key_violation THEN
        RETURN 'linked_data';
    END;
    RETURN 'deleted';
END;
$$;

REVOKE ALL ON FUNCTION public.aimeal_withdraw_account(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.aimeal_withdraw_account(uuid) TO service_role;

COMMIT;
