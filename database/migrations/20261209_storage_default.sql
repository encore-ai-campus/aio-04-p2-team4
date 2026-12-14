-- 2026-12-09 냉장고 재료 저장 시 보관방법이 없으면 '냉장보관'으로 저장 (정민, 사용자 승인)
-- 이전: 보관방법이 없으면 '보관방법을 선택하세요' 오류로 저장을 거절 → 냉장고 화면·홈 채팅 저장이 모두 실패
-- 되돌리기: 이 함수의 아래 한 줄을 예전 IF ... RAISE EXCEPTION ... END IF; 로 바꿔 다시 실행
CREATE OR REPLACE FUNCTION aimeal_home.inventory_write()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
    DECLARE
        actor uuid := nullif(current_setting('aimeal.actor_id', true), '')::uuid;
        new_record uuid;
        lot uuid;
    BEGIN
        IF TG_OP = 'INSERT' THEN
            -- 보관방법을 보내지 않는 화면(냉장고·홈 채팅·사진 등록)은 냉장보관으로 저장한다.
            NEW.storage_method := coalesce(NEW.storage_method, '냉장보관');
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
    $function$;
