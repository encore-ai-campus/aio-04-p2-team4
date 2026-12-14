-- 돈을 낸 사람(paid_by). created_by는 기록한 사람이라 서로 다를 수 있음.
-- 고르지 않으면 로그인한 사용자, 로그인 전에는 비워 둠. profiles 연결(FK)은 connect_members.sql에서 추가.
alter table aimeal.expenses add column paid_by uuid default aimeal.current_user_id();

insert into aimeal.schema_migrations(version) values('20261208_expense_payer');
