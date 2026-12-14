-- Read both existing consumption sources under the signed-in account.
BEGIN;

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

COMMIT;
