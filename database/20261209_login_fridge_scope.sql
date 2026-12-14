-- 장보기·영수증·가계부(aimeal 스키마)를 로그인한 사람의 냉장고로 한정한다.
-- 서버는 요청마다 트랜잭션 안에서 set_config('aimeal.fridge_id', ...) + SET LOCAL ROLE aimeal_app 을 한다
-- (shared/database.py). aimeal_app은 RLS를 무시하지 않으므로 그 냉장고의 행만 보이고 저장된다.
-- 팀 테이블(public.*)과 Supabase 공개 API 역할(anon, authenticated)은 바꾸지 않는다.
-- 되돌리기: 20261209_login_fridge_scope_rollback.sql
BEGIN;

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aimeal_app') THEN
    CREATE ROLE aimeal_app NOLOGIN NOBYPASSRLS;
  END IF;
END $$;
GRANT aimeal_app TO current_user;

GRANT USAGE ON SCHEMA aimeal TO aimeal_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA aimeal TO aimeal_app;
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA aimeal TO aimeal_app;
-- 기록한 사람(created_by·updated_by)을 남기는 기존 함수
GRANT EXECUTE ON FUNCTION aimeal.current_user_id(), aimeal.set_updated_by() TO aimeal_app;

-- 현재 냉장고 (설정이 없으면 NULL → 아무 행도 보이지 않음)
CREATE OR REPLACE FUNCTION aimeal.current_fridge() RETURNS uuid
LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('aimeal.fridge_id', true), '')::uuid $$;
GRANT EXECUTE ON FUNCTION aimeal.current_fridge() TO aimeal_app;

-- 새 기록은 현재 냉장고로 (이전 기본값: 데모 공동 냉장고)
DO $$
DECLARE t text;
BEGIN
  FOR t IN SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid
           WHERE c.relnamespace = 'aimeal'::regnamespace AND c.relkind = 'r'
             AND a.attname = 'fridge_id' AND NOT a.attisdropped
  LOOP
    EXECUTE format('ALTER TABLE aimeal.%I ALTER COLUMN fridge_id SET DEFAULT aimeal.current_fridge()', t);
    EXECUTE format('ALTER TABLE aimeal.%I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS aimeal_app_own_fridge ON aimeal.%I', t);
    EXECUTE format('CREATE POLICY aimeal_app_own_fridge ON aimeal.%I TO aimeal_app
                    USING (fridge_id = aimeal.current_fridge()) WITH CHECK (fridge_id = aimeal.current_fridge())', t);
  END LOOP;
END $$;

-- 영수증 사진은 fridge_id가 없어 영수증을 통해 확인
ALTER TABLE aimeal.receipt_images ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS aimeal_app_own_fridge ON aimeal.receipt_images;
CREATE POLICY aimeal_app_own_fridge ON aimeal.receipt_images TO aimeal_app
  USING (EXISTS (SELECT 1 FROM aimeal.receipts r WHERE r.id = receipt_id))
  WITH CHECK (EXISTS (SELECT 1 FROM aimeal.receipts r WHERE r.id = receipt_id));

-- 가계부 "낸 사람" 목록: 팀 테이블은 aimeal_app이 직접 못 읽으므로, 현재 냉장고 구성원만 돌려주는 함수
CREATE OR REPLACE FUNCTION aimeal.fridge_people()
RETURNS TABLE (id uuid, name text, active boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
  SELECT p.id, p.display_name, m.use_yn
  FROM public.fridge_members m JOIN public.profiles p ON p.id = m.user_id
  WHERE m.fridge_id = aimeal.current_fridge()
  ORDER BY m.joined_at, p.id
$$;
REVOKE ALL ON FUNCTION aimeal.fridge_people() FROM PUBLIC;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
    EXECUTE 'REVOKE ALL ON FUNCTION aimeal.fridge_people() FROM anon, authenticated';
  END IF;
END $$;
GRANT EXECUTE ON FUNCTION aimeal.fridge_people() TO aimeal_app;

COMMIT;
