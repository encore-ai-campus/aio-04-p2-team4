-- 2026-12-11 영수증: 가계부에 비식재료 금액을 뺄지 사용자가 고른 값 (정민)
-- true(기본) = 결제 총액 − 비식재료 금액을 가계부에 기록, false = 결제 총액 그대로
-- 비식재료 줄은 receipt_lines.kind = 'non_food' (kind는 글자 칸이라 바꿀 것 없음)
-- 되돌리기: 20261211_receipt_non_food_budget_rollback.sql
alter table public.receipts add column if not exists budget_excludes_non_food boolean not null default true;
