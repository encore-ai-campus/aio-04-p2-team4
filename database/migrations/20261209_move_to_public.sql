-- 2026-12-09 장보기·영수증·가계부 표를 aimeal 스키마 → public 스키마로 이전 (정민, 팀 요청)
-- 팀 규칙: 표는 public 스키마에 만든다. 냉장고·레시피·프로필 표도 public에서 조회한다.
--
-- ALTER TABLE ... SET SCHEMA는 데이터를 복사하지 않고 위치만 바꾼다.
-- 인덱스·제약·외래키·소유 시퀀스·행 보안 정책·권한·트리거가 표와 함께 옮겨진다.
-- 도우미 함수(aimeal.current_fridge, current_user_id, set_updated_by, fridge_people)는
-- 표가 아니고 기본값·정책·트리거가 이름이 아닌 내부 번호로 가리키므로 aimeal 스키마에 그대로 둔다.
-- 되돌리기: 20261209_move_to_public_rollback.sql
begin;

alter table aimeal.schema_migrations        set schema public;
alter table aimeal.shopping_sites           set schema public;
alter table aimeal.shopping_items           set schema public;
alter table aimeal.shopping_exclusions      set schema public;
alter table aimeal.shopping_pending_actions set schema public;
alter table aimeal.request_ids              set schema public;
alter table aimeal.receipts                 set schema public;
alter table aimeal.receipt_lines            set schema public;
alter table aimeal.receipt_images           set schema public;
alter table aimeal.receipt_name_mappings    set schema public;
alter table aimeal.expenses                 set schema public;
alter table aimeal.monthly_budgets          set schema public;

insert into public.schema_migrations(version) values('20261209_move_to_public');

commit;
