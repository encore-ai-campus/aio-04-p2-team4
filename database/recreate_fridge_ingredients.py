"""재고·메모 테이블을 백업 후 삭제·재생성. 계정·냉장고·레시피는 유지."""
import json
from datetime import datetime
from _common import ROOT, connect


def main():
    stamp = datetime.now().astimezone().strftime('%Y%m%d_%H%M%S')
    backup_path = ROOT / f'results/fridge_inventory_before_{stamp}.json'
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('aimeal_schema'))")
        conn.execute('LOCK TABLE public.fridges, public.fridge_ingredients IN ACCESS EXCLUSIVE MODE')
        notes_exists = conn.execute("SELECT to_regclass('public.fridge_ingredients_notes')").fetchone()[0] is not None
        if notes_exists:
            conn.execute('LOCK TABLE public.fridge_ingredients_notes IN ACCESS EXCLUSIVE MODE')
        backup = {}
        for table in ('fridge_ingredients','fridge_ingredients_notes'):
            backup[table] = (conn.execute(f'SELECT to_jsonb(t) FROM public.{table} t').fetchall()
                             if table != 'fridge_ingredients_notes' or notes_exists else [])
            backup[table] = [r[0] for r in backup[table]]
        has_receipts = conn.execute("SELECT to_regclass('aimeal_home.receipt_items')").fetchone()[0] is not None
        if has_receipts:
            conn.execute('LOCK TABLE aimeal_home.receipt_items IN ACCESS EXCLUSIVE MODE')
            backup['receipt_inventory_links'] = [r[0] for r in conn.execute(
                'SELECT to_jsonb(t) FROM aimeal_home.receipt_items t WHERE inventory_id IS NOT NULL')]
        preserved = ('profiles','fridges','fridge_members','recipes','recipe_ingredients','recipe_steps','recipe_embeddings')
        before = {t: conn.execute(f'SELECT count(*) FROM public.{t}').fetchone()[0] for t in preserved}
        backup_path.write_text(json.dumps(backup,ensure_ascii=False,indent=2))
        affected_fridges = [r[0] for r in conn.execute('SELECT DISTINCT fridge_id FROM public.fridge_ingredients')]
        # CASCADE로 다른 객체를 삭제하지 않고, 알려진 연결만 명시적으로 분리·복원.
        conn.execute('DROP VIEW IF EXISTS aimeal_home.inventory') if conn.execute(
            "SELECT to_regclass('aimeal_home.inventory')").fetchone()[0] else None
        conn.execute('DROP VIEW IF EXISTS public.fridge_ingredients_notes_by_lot')
        conn.execute('DROP VIEW IF EXISTS public.fridge_ingredients_current')
        conn.execute('DROP TABLE IF EXISTS public.fridge_ingredients_notes')
        if has_receipts:
            conn.execute('ALTER TABLE aimeal_home.receipt_items DROP CONSTRAINT IF EXISTS receipt_items_inventory_id_fkey')
            conn.execute('UPDATE aimeal_home.receipt_items SET inventory_id=NULL WHERE inventory_id IS NOT NULL')
        conn.execute('DROP TABLE public.fridge_ingredients')
        for name in ('fridges/fridge_ingredients.sql','fridges/fridge_ingredients_notes.sql',
                     'fridges/home_inventory_compat.sql','triggers.sql'):
            conn.execute((ROOT/name).read_text(),prepare=False)
        if has_receipts:
            conn.execute('ALTER TABLE aimeal_home.receipt_items ADD CONSTRAINT receipt_items_inventory_id_fkey '
                         'FOREIGN KEY (inventory_id) REFERENCES public.fridge_ingredients(id) ON DELETE SET NULL')
        for fridge_id in affected_fridges:
            conn.execute("UPDATE public.fridges SET ingredients_version=ingredients_version+1,embedding_status='empty',"
                         'embedding=NULL,embedding_text=NULL,embedding_model=NULL,embedding_version=NULL,'
                         'embedded_ingredients_version=NULL,embedded_at=NULL WHERE id=%s',(fridge_id,))
        after = {t:conn.execute(f'SELECT count(*) FROM public.{t}').fetchone()[0] for t in preserved}
        if before != after:
            raise RuntimeError('유지 대상 테이블 건수 변경으로 작업을 취소합니다.')
    result = dict(finished_at=datetime.now().astimezone().isoformat(),
                  recreated_tables=['fridge_ingredients','fridge_ingredients_notes'],
                  deleted_record_counts={t:len(backup[t]) for t in ('fridge_ingredients','fridge_ingredients_notes')},
                  backup_file=str(backup_path),preserved_counts=after,
                  receipt_links_cleared=len(backup.get('receipt_inventory_links',[])),committed=True)
    (ROOT/'results/fridge_inventory_recreation_summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
