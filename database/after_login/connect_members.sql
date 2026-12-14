-- 아직 실행하지 않음. 로그인과 냉장고가 Supabase에 연결된 뒤 한 번만 실행.
-- 실행 전: 지금까지의 기록을 옮길 실제 냉장고 ID(public.fridges.id)로 아래 <FRIDGE_ID>를 바꿈.

do $$
declare
  target uuid := '<FRIDGE_ID>';
  demo constant uuid := '00000000-0000-0000-0000-000000000001';
  t text;
begin
  if not exists (select 1 from public.fridges where id = target) then
    raise exception '냉장고 %가 public.fridges에 없습니다.', target;
  end if;
  -- 품목과 마트를 함께 옮기는 동안만 연결을 풀어 둠
  alter table aimeal.shopping_items drop constraint shopping_items_fridge_site_fkey;
  foreach t in array array['shopping_sites','shopping_items','shopping_exclusions','monthly_budgets','receipts',
    'receipt_lines','expenses','receipt_name_mappings','request_ids','shopping_pending_actions'] loop
    execute format('update aimeal.%I set fridge_id = $1 where fridge_id = $2', t) using target, demo;
    execute format('alter table aimeal.%I alter column fridge_id set default %L', t, target);
    execute format('alter table aimeal.%I add constraint %I foreign key (fridge_id) references public.fridges(id)', t, t || '_fridge_id_fkey');
  end loop;
  alter table aimeal.shopping_items add constraint shopping_items_fridge_site_fkey
    foreign key (fridge_id, site) references aimeal.shopping_sites(fridge_id, code);
end $$;

alter table aimeal.shopping_items add foreign key (created_by) references public.profiles(id), add foreign key (updated_by) references public.profiles(id);
alter table aimeal.expenses add foreign key (created_by) references public.profiles(id), add foreign key (updated_by) references public.profiles(id),
  add foreign key (paid_by) references public.profiles(id);
alter table aimeal.receipts add foreign key (created_by) references public.profiles(id), add foreign key (updated_by) references public.profiles(id);
alter table aimeal.monthly_budgets add foreign key (updated_by) references public.profiles(id);
alter table aimeal.shopping_exclusions add foreign key (created_by) references public.profiles(id);

insert into aimeal.schema_migrations(version) values('connect_members');
