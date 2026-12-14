-- 홈·활동 기록(유진)을 팀 테이블에 연결하는 전용 공간 aimeal_home (1/2)
-- 팀 테이블(profiles, fridges, fridge_members, fridge_ingredients, aimeal_private.*)은 바꾸지 않고 읽기만 한다.
-- 적용 순서는 database/apply_home_link.py 참고: before → 20261209_home_activity.sql(search_path=aimeal_home) → after
-- 되돌리기: 20261209_home_link_rollback.sql
BEGIN;
SELECT pg_advisory_xact_lock(786392401);

CREATE SCHEMA IF NOT EXISTS aimeal_home;

-- 홈 바로가기(5칸)는 팀 테이블에 칸이 없어 홈 공간에 저장
CREATE TABLE IF NOT EXISTS aimeal_home.user_shortcuts (
  user_id uuid PRIMARY KEY REFERENCES public.profiles(id) ON DELETE CASCADE,
  shortcuts text NOT NULL
);

-- 홈 코드의 users: 이름은 profiles.display_name, 식단·알레르기는 정한님 account_settings
CREATE OR REPLACE VIEW aimeal_home.users AS
SELECT p.id,
       p.display_name AS name,
       p.email,
       jsonb_build_object(
         'email', p.email, 'birth', p.birth_date, 'height', p.height_cm, 'weight', p.weight_kg,
         'constitution', s.constitution, 'diet', s.diet, 'allergy_status', s.allergy_status,
         'allergy', s.allergy, 'excluded_ingredients', s.excluded_ingredients,
         'shared', coalesce(s.shared, false)
       ) AS profile,
       coalesce(us.shortcuts, '[null,null,null,null,null]') AS shortcuts
FROM public.profiles p
LEFT JOIN aimeal_private.account_settings s ON s.user_id = p.id
LEFT JOIN aimeal_home.user_shortcuts us ON us.user_id = p.id;

-- 홈의 바로가기 저장(UPDATE users SET shortcuts=...)만 받아서 user_shortcuts에 저장
CREATE OR REPLACE FUNCTION aimeal_home.save_shortcuts() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, aimeal_home AS $$
BEGIN
  IF NEW.shortcuts IS DISTINCT FROM OLD.shortcuts THEN
    INSERT INTO aimeal_home.user_shortcuts (user_id, shortcuts) VALUES (OLD.id, NEW.shortcuts)
    ON CONFLICT (user_id) DO UPDATE SET shortcuts = EXCLUDED.shortcuts;
  END IF;
  RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER save_shortcuts INSTEAD OF UPDATE ON aimeal_home.users
  FOR EACH ROW EXECUTE FUNCTION aimeal_home.save_shortcuts();

-- 홈 코드의 inventory: 냉장고의 현재 재고 (묶음 lot 하나 = 재료 한 줄).
-- 팀 재료 테이블은 변경 기록(한 줄 = 늘거나 준 양)이라, 현재 재고는 fridge_ingredients_current에서 읽는다.
-- id는 묶음 번호(lot_id). 묶음의 첫 기록 id도 lot_id와 같게 만들어 receipt_items 연결이 유지된다.
-- 분류(category) 칸은 팀 테이블에 없어 비워 둔다.
CREATE OR REPLACE VIEW aimeal_home.inventory AS
SELECT c.lot_id AS id, c.fridge_id, c.ingredient_name AS name, c.total_quantity AS amount, c.unit,
       NULL::text AS category, c.use_by_date AS expiry, first.created_at, c.display_name, c.notes,
       c.is_available, first.created_by, c.created_by AS updated_by, c.created_at AS updated_at
FROM public.fridge_ingredients_current c
JOIN LATERAL (
  SELECT created_at, created_by FROM public.fridge_ingredients
  WHERE fridge_id = c.fridge_id AND lot_id = c.lot_id
  ORDER BY record_no
  LIMIT 1
) first ON true
WHERE c.is_available;

-- 홈의 등록·수정·삭제를 팀 규칙대로 "기록 추가"로 바꾼다 (기존 기록은 고치지 않음).
--   등록 → 새 묶음 첫 기록, 수량 변경 → 늘거나 준 만큼 기록, 소비기한 변경 → 양 0 기록,
--   삭제(다 씀) → 남은 양을 빼는 기록 (누적 0 → 사용 끝)
-- 누가 했는지는 홈 DB 연결이 설정하는 aimeal.actor_id를 쓴다.
-- 냉장고 임베딩 상태(pending)는 팀 트리거가 그대로 처리한다.
CREATE OR REPLACE FUNCTION aimeal_home.inventory_write() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
DECLARE
  actor uuid := nullif(current_setting('aimeal.actor_id', true), '')::uuid;
  lot uuid;
BEGIN
  IF TG_OP = 'INSERT' THEN
    lot := gen_random_uuid();
    INSERT INTO public.fridge_ingredients
      (id, fridge_id, lot_id, ingredient_name, display_name, quantity, unit, notes, use_by_date, created_by)
    VALUES (lot, NEW.fridge_id, lot, NEW.name, NEW.display_name, NEW.amount, NEW.unit, NEW.notes,
            NEW.expiry, coalesce(NEW.created_by, actor));
    NEW.id := lot;
    RETURN NEW;
  ELSIF TG_OP = 'UPDATE' THEN
    INSERT INTO public.fridge_ingredients
      (fridge_id, lot_id, ingredient_name, display_name, quantity, unit, notes, use_by_date, created_by)
    VALUES (OLD.fridge_id, OLD.id, OLD.name, NEW.display_name, NEW.amount - OLD.amount, OLD.unit, NEW.notes,
            NEW.expiry, coalesce(NEW.updated_by, actor));
    RETURN NEW;
  END IF;
  -- DELETE: 수량을 모르는 재료(NULL)도 사용 끝으로 표시
  INSERT INTO public.fridge_ingredients
    (fridge_id, lot_id, ingredient_name, display_name, quantity, unit, notes, use_by_date, is_available, created_by)
  VALUES (OLD.fridge_id, OLD.id, OLD.name, OLD.display_name, -OLD.amount, OLD.unit, OLD.notes,
          OLD.expiry, false, actor);
  RETURN OLD;
END $$;
CREATE OR REPLACE TRIGGER inventory_write INSTEAD OF INSERT OR UPDATE OR DELETE ON aimeal_home.inventory
  FOR EACH ROW EXECUTE FUNCTION aimeal_home.inventory_write();

COMMIT;
