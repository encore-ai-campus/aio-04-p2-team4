-- 20261209_login_fridge_scope.sql 되돌리기. 저장된 기록은 지우지 않는다.
-- 주의: 되돌린 뒤에는 서버 코드도 이전 버전이어야 한다 (현재 코드는 aimeal_app 역할로 전환함).
BEGIN;
DO $$
DECLARE t text;
BEGIN
  FOR t IN SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid
           WHERE c.relnamespace = 'aimeal'::regnamespace AND c.relkind = 'r'
             AND a.attname = 'fridge_id' AND NOT a.attisdropped
  LOOP
    EXECUTE format('DROP POLICY IF EXISTS aimeal_app_own_fridge ON aimeal.%I', t);
    EXECUTE format('ALTER TABLE aimeal.%I ALTER COLUMN fridge_id SET DEFAULT %L::uuid', t, '00000000-0000-0000-0000-000000000001');
  END LOOP;
END $$;
DROP POLICY IF EXISTS aimeal_app_own_fridge ON aimeal.receipt_images;
DROP FUNCTION IF EXISTS aimeal.fridge_people();
DROP FUNCTION IF EXISTS aimeal.current_fridge();
REVOKE ALL ON ALL TABLES IN SCHEMA aimeal FROM aimeal_app;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA aimeal FROM aimeal_app;
REVOKE ALL ON SCHEMA aimeal FROM aimeal_app;
COMMIT;
