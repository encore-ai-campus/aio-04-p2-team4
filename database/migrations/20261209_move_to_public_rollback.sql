-- 20261209_move_to_public.sql 되돌리기: public → aimeal (코드도 aimeal.로 되돌려야 함)
begin;
delete from public.schema_migrations where version = '20261209_move_to_public';
alter table public.monthly_budgets          set schema aimeal;
alter table public.expenses                 set schema aimeal;
alter table public.receipt_name_mappings    set schema aimeal;
alter table public.receipt_images           set schema aimeal;
alter table public.receipt_lines            set schema aimeal;
alter table public.receipts                 set schema aimeal;
alter table public.request_ids              set schema aimeal;
alter table public.shopping_pending_actions set schema aimeal;
alter table public.shopping_exclusions      set schema aimeal;
alter table public.shopping_items           set schema aimeal;
alter table public.shopping_sites           set schema aimeal;
alter table public.schema_migrations        set schema aimeal;
commit;
