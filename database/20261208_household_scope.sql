-- Prepare one shared household for multiple invited accounts.
-- Authentication and invitation endpoints are a separate feature.
create table aimeal.households (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  created_at timestamptz not null default now()
);
insert into aimeal.households(id,name)
values('00000000-0000-0000-0000-000000000001','AImeal 데모 공동 냉장고');

create table aimeal.household_members (
  household_id uuid not null references aimeal.households(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  role text not null check (role in ('owner','editor','viewer')),
  joined_at timestamptz not null default now(),
  primary key(household_id,user_id)
);
create index household_members_user_idx on aimeal.household_members(user_id);

alter table aimeal.shopping_sites add column household_id uuid not null
  default '00000000-0000-0000-0000-000000000001' references aimeal.households(id);
alter table aimeal.shopping_items drop constraint shopping_items_site_fkey;
alter table aimeal.shopping_sites drop constraint shopping_sites_pkey;
alter table aimeal.shopping_sites add primary key(household_id,code);

alter table aimeal.shopping_items add column household_id uuid not null
  default '00000000-0000-0000-0000-000000000001' references aimeal.households(id);
alter table aimeal.shopping_items add constraint shopping_items_household_site_fkey
  foreign key(household_id,site) references aimeal.shopping_sites(household_id,code);
create index shopping_items_household_idx on aimeal.shopping_items(household_id);

alter table aimeal.shopping_exclusions add column household_id uuid not null
  default '00000000-0000-0000-0000-000000000001' references aimeal.households(id);
alter table aimeal.shopping_exclusions drop constraint shopping_exclusions_pkey;
alter table aimeal.shopping_exclusions add primary key(household_id,name_key);

alter table aimeal.monthly_budgets add column household_id uuid not null
  default '00000000-0000-0000-0000-000000000001' references aimeal.households(id);
alter table aimeal.monthly_budgets drop constraint monthly_budgets_pkey;
alter table aimeal.monthly_budgets add primary key(household_id,month);

alter table aimeal.receipts add column household_id uuid not null
  default '00000000-0000-0000-0000-000000000001' references aimeal.households(id);
create index receipts_household_idx on aimeal.receipts(household_id);

alter table aimeal.receipt_lines add column household_id uuid not null
  default '00000000-0000-0000-0000-000000000001' references aimeal.households(id);
alter table aimeal.expenses add column household_id uuid not null
  default '00000000-0000-0000-0000-000000000001' references aimeal.households(id);
create index expenses_household_idx on aimeal.expenses(household_id);

alter table aimeal.receipt_name_mappings add column household_id uuid not null
  default '00000000-0000-0000-0000-000000000001' references aimeal.households(id);
alter table aimeal.receipt_name_mappings drop constraint receipt_name_mappings_pkey;
alter table aimeal.receipt_name_mappings add primary key(household_id,raw_key);

alter table aimeal.request_ids add column household_id uuid not null
  default '00000000-0000-0000-0000-000000000001' references aimeal.households(id);
alter table aimeal.request_ids drop constraint request_ids_pkey;
alter table aimeal.request_ids add primary key(household_id,scope,request_id);

alter table aimeal.shopping_pending_actions add column household_id uuid not null
  default '00000000-0000-0000-0000-000000000001' references aimeal.households(id);

revoke all on aimeal.households,aimeal.household_members from public,anon,authenticated;
alter table aimeal.households enable row level security;
alter table aimeal.household_members enable row level security;
insert into aimeal.schema_migrations(version) values('20261208_household_scope');
