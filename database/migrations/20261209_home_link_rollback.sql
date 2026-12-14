-- 홈 연결 공간 aimeal_home을 통째로 지운다. 팀 테이블(public, aimeal_private)은 영향 없음.
-- 주의: 홈 대화·활동 기록·바로가기 등 aimeal_home 안의 데이터도 함께 지워진다.
DROP SCHEMA IF EXISTS aimeal_home CASCADE;
