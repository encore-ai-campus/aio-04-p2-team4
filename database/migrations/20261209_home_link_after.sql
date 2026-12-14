-- 홈·활동 기록(유진)을 팀 테이블에 연결하는 전용 공간 aimeal_home (2/2)
-- 홈 테이블을 만든 뒤에 적용한다. 홈 테이블의 REFERENCES profiles/fridges가 아래 뷰가 아니라
-- public 팀 테이블을 가리키도록, 같은 이름의 뷰는 이 파일에서 만든다.
BEGIN;
SELECT pg_advisory_xact_lock(786392401);

-- 홈 코드의 profiles: 이름 칸만 맞춤
CREATE OR REPLACE VIEW aimeal_home.profiles AS
SELECT id, display_name AS name, email
FROM public.profiles;

-- 홈 코드의 fridges: 소유자는 created_by, 사용 중인 냉장고만
CREATE OR REPLACE VIEW aimeal_home.fridges AS
SELECT id, name, created_by AS owner_id, created_at, updated_at
FROM public.fridges
WHERE use_yn;

-- 홈 코드의 members: 만든 사람은 owner, fridge_members의 나머지는 member
CREATE OR REPLACE VIEW aimeal_home.members AS
SELECT f.id AS fridge_id, f.created_by AS user_id, 'owner'::text AS role
FROM public.fridges f
WHERE f.use_yn
UNION
SELECT m.fridge_id, m.user_id, 'member'::text
FROM public.fridge_members m
JOIN public.fridges f ON f.id = m.fridge_id
WHERE m.use_yn AND f.use_yn AND m.user_id <> f.created_by;

-- 홈 코드의 invitations: 정한님 초대는 사람 단위라, 보낸 사람이 만든 냉장고로 연결
CREATE OR REPLACE VIEW aimeal_home.invitations AS
SELECT i.id, f.id AS fridge_id, i.owner_id AS sender_id, i.recipient_id, i.status,
       ''::text AS created_at  -- 초대 테이블에 시각이 없음. 홈은 알림 구분 값에만 사용
FROM aimeal_private.invitations i
LEFT JOIN LATERAL (
  SELECT id FROM public.fridges
  WHERE created_by = i.owner_id AND use_yn
  ORDER BY created_at
  LIMIT 1
) f ON true;

-- 서버(DB 직접 연결)만 사용. Supabase 공개 API 역할에는 열지 않는다.
REVOKE ALL ON SCHEMA aimeal_home FROM PUBLIC;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
    EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA aimeal_home FROM anon, authenticated';
    EXECUTE 'REVOKE ALL ON SCHEMA aimeal_home FROM anon, authenticated';
  END IF;
END $$;

COMMIT;
