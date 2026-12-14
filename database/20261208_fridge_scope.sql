-- 장보기·가계부·영수증을 팀 테이블(public.fridges, public.profiles) 기준으로 맞춤.
-- 1) household_id → fridge_id, 겹치는 households 테이블 제거
-- 2) 누가 등록·수정했는지 (created_by, updated_by)
-- 3) 냉장고·레시피와 이름을 맞추는 ingredient_name
-- public 테이블은 바꾸지 않음. 실제 냉장고·사용자 연결(FK)은 로그인 연결 후 connect_members.sql로 추가.

-- 1) 냉장고 단위
do $$
declare t text;
begin
  foreach t in array array['shopping_sites','shopping_items','shopping_exclusions','monthly_budgets','receipts',
    'receipt_lines','expenses','receipt_name_mappings','request_ids','shopping_pending_actions'] loop
    execute format('alter table aimeal.%I drop constraint %I', t, t || '_household_id_fkey');
    execute format('alter table aimeal.%I rename column household_id to fridge_id', t);
  end loop;
end $$;
alter table aimeal.shopping_items rename constraint shopping_items_household_site_fkey to shopping_items_fridge_site_fkey;
alter index aimeal.shopping_items_household_idx rename to shopping_items_fridge_idx;
alter index aimeal.receipts_household_idx rename to receipts_fridge_idx;
alter index aimeal.expenses_household_idx rename to expenses_fridge_idx;
drop table aimeal.household_members;
drop table aimeal.households;

-- 2) 사용자: 서버가 로그인한 사용자를 aimeal.user_id로 알려 주면 자동으로 채움. 로그인 전에는 비어 있음
create function aimeal.current_user_id() returns uuid language sql stable set search_path = ''
  as $$ select nullif(current_setting('aimeal.user_id', true), '')::uuid $$;
create function aimeal.set_updated_by() returns trigger language plpgsql set search_path = '' as $$
begin
  new.updated_by := coalesce(aimeal.current_user_id(), old.updated_by);
  return new;
end $$;
revoke all on function aimeal.current_user_id(), aimeal.set_updated_by() from public, anon, authenticated;

alter table aimeal.shopping_items add column created_by uuid default aimeal.current_user_id(), add column updated_by uuid default aimeal.current_user_id();
alter table aimeal.expenses add column created_by uuid default aimeal.current_user_id(), add column updated_by uuid default aimeal.current_user_id();
alter table aimeal.receipts add column created_by uuid default aimeal.current_user_id(), add column updated_by uuid default aimeal.current_user_id();
alter table aimeal.monthly_budgets add column updated_by uuid default aimeal.current_user_id();
alter table aimeal.shopping_exclusions add column created_by uuid default aimeal.current_user_id();
create trigger shopping_items_updated_by before update on aimeal.shopping_items for each row execute function aimeal.set_updated_by();
create trigger expenses_updated_by before update on aimeal.expenses for each row execute function aimeal.set_updated_by();
create trigger receipts_updated_by before update on aimeal.receipts for each row execute function aimeal.set_updated_by();
create trigger monthly_budgets_updated_by before update on aimeal.monthly_budgets for each row execute function aimeal.set_updated_by();

-- 3) 정리된 재료명. public.fridge_ingredients·recipe_ingredients의 ingredient_name과 같은 뜻
alter table aimeal.shopping_items add column ingredient_name text check (ingredient_name is null or btrim(ingredient_name) <> '');

insert into aimeal.schema_migrations(version) values('20261208_fridge_scope');
