-- 20261211_receipt_non_food_budget.sql 되돌리기
alter table public.receipts drop column if exists budget_excludes_non_food;
