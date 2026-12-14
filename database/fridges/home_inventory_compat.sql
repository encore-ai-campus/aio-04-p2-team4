-- 기존 앱의 aimeal_home.inventory 인터페이스를 새 재고·메모 테이블에 연결한다.
-- aimeal_home이 아직 없는 환경에서는 생략한다.
DO $migration$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'aimeal_home') THEN
        RETURN;
    END IF;
    EXECUTE $view$
    CREATE OR REPLACE VIEW aimeal_home.inventory WITH (security_invoker = true) AS
    SELECT c.lot_id AS id, c.fridge_id, c.ingredient_name AS name,
        c.total_quantity AS amount, c.unit, NULL::text AS category,
        c.use_by_date AS expiry, first.created_at, c.display_name,
        memo.notes, c.is_available, first.created_by,
        c.created_by AS updated_by, c.created_at AS updated_at, c.storage_method
    FROM public.fridge_ingredients_current c
    JOIN LATERAL (
        SELECT i.created_at, i.created_by FROM public.fridge_ingredients i
        WHERE i.fridge_id = c.fridge_id AND i.lot_id = c.lot_id
        ORDER BY i.record_no LIMIT 1
    ) first ON true
    LEFT JOIN LATERAL (
        SELECT string_agg(n.notes, E'\n' ORDER BY n.created_at, n.id) AS notes
        FROM public.fridge_ingredients_notes_by_lot n
        WHERE n.fridge_id = c.fridge_id AND n.lot_id = c.lot_id
    ) memo ON true
    WHERE c.is_available
    $view$;
    EXECUTE $function$
    CREATE OR REPLACE FUNCTION aimeal_home.inventory_write()
    RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public AS $body$
    DECLARE
        actor uuid := nullif(current_setting('aimeal.actor_id', true), '')::uuid;
        new_record uuid;
        lot uuid;
    BEGIN
        IF TG_OP = 'INSERT' THEN
            IF NEW.storage_method IS NULL THEN
                RAISE EXCEPTION '보관방법을 선택하세요: 냉동보관/냉장보관/실온보관';
            END IF;
            lot := gen_random_uuid();
            INSERT INTO public.fridge_ingredients
                (id,fridge_id,lot_id,ingredient_name,display_name,quantity,unit,
                 storage_method,use_by_date,created_by)
            VALUES (lot,NEW.fridge_id,lot,NEW.name,NEW.display_name,NEW.amount,NEW.unit,
                    NEW.storage_method,NEW.expiry,coalesce(NEW.created_by,actor))
            RETURNING id INTO new_record;
            IF NULLIF(btrim(NEW.notes),'') IS NOT NULL THEN
                INSERT INTO public.fridge_ingredients_notes(notes,ingredient_id,fridge_id,created_by)
                VALUES (NEW.notes,new_record,NEW.fridge_id,coalesce(NEW.created_by,actor));
            END IF;
            NEW.id := lot;
            RETURN NEW;
        ELSIF TG_OP = 'UPDATE' THEN
            -- 메모만 추가하는 경우 재고 이력을 만들지 않는다.
            IF (NEW.name,NEW.amount,NEW.unit,NEW.display_name,NEW.expiry,NEW.storage_method,NEW.is_available)
                IS DISTINCT FROM
               (OLD.name,OLD.amount,OLD.unit,OLD.display_name,OLD.expiry,OLD.storage_method,OLD.is_available) THEN
                INSERT INTO public.fridge_ingredients
                    (fridge_id,lot_id,ingredient_name,display_name,quantity,unit,
                     storage_method,use_by_date,is_available,created_by)
                VALUES (OLD.fridge_id,OLD.id,NEW.name,NEW.display_name,
                        CASE WHEN NEW.amount IS NULL OR OLD.amount IS NULL THEN NULL
                             ELSE NEW.amount - OLD.amount END,
                        NEW.unit,NEW.storage_method,NEW.expiry,NEW.is_available,
                        coalesce(NEW.updated_by,actor))
                RETURNING id INTO new_record;
            ELSE
                SELECT id INTO new_record FROM public.fridge_ingredients_current
                WHERE fridge_id=OLD.fridge_id AND lot_id=OLD.id;
            END IF;
            -- 구형 단일 notes 입력은 새 메모 추가로 변환한다. 개별 수정·삭제는 메모 테이블에서 수행.
            IF NEW.notes IS DISTINCT FROM OLD.notes AND NULLIF(btrim(NEW.notes),'') IS NOT NULL THEN
                INSERT INTO public.fridge_ingredients_notes(notes,ingredient_id,fridge_id,created_by)
                VALUES (NEW.notes,new_record,OLD.fridge_id,coalesce(NEW.updated_by,actor));
            END IF;
            RETURN NEW;
        END IF;
        INSERT INTO public.fridge_ingredients
            (fridge_id,lot_id,ingredient_name,display_name,quantity,unit,
             storage_method,use_by_date,is_available,created_by)
        VALUES (OLD.fridge_id,OLD.id,OLD.name,OLD.display_name,-OLD.amount,OLD.unit,
                OLD.storage_method,OLD.expiry,false,actor);
        RETURN OLD;
    END;
    $body$
    $function$;
    EXECUTE 'DROP TRIGGER IF EXISTS inventory_write ON aimeal_home.inventory';
    EXECUTE 'CREATE TRIGGER inventory_write INSTEAD OF INSERT OR UPDATE OR DELETE '
         || 'ON aimeal_home.inventory FOR EACH ROW EXECUTE FUNCTION aimeal_home.inventory_write()';
END;
$migration$;
