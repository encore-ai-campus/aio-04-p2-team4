"""레시피별 recipes.ingredients_raw를 그대로 한 번 임베딩해 저장한다."""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
from langchain_openai import OpenAIEmbeddings
from pgvector.psycopg import register_vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _common import ROOT, connect, required_env

DIMENSIONS = 384
INPUT_VERSION = 'recipes_ingredients_raw_v1'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target',choices=['recipes','fridges','preferences'],default='recipes')
    parser.add_argument('--model')
    parser.add_argument('--batch-size',type=int,default=64)
    parser.add_argument('--limit',type=int)
    parser.add_argument('--force',action='store_true',help='같은 원문도 다시 생성; API 비용 발생')
    args=parser.parse_args()
    if args.target!='recipes':
        # 기존 냉장고·선호 캐시 기능은 별도 파일로 유지한다.
        from refresh_user_vectors import main as refresh
        return refresh()
    if not 1<=args.batch_size<=128 or (args.limit is not None and args.limit<1):
        parser.error('batch-size 1~128, limit 1 이상')
    model=args.model or required_env('OPENAI_EMBEDDING_MODEL')
    if model not in ('text-embedding-3-small','text-embedding-3-large'):
        raise RuntimeError('384차원을 지원하는 text-embedding-3 모델명을 확인하세요.')
    # 내부 문서 분할/평균 없이, DB 원문을 입력 문자열 그대로 보낸다.
    embeddings=OpenAIEmbeddings(model=model,api_key=required_env('OPENAI_API_KEY'),
        dimensions=DIMENSIONS,check_embedding_ctx_length=False,max_retries=2,request_timeout=90)
    saved=stale=failed=0
    submitted=[];blocked=[];errors=[]
    with connect() as conn:
        register_vector(conn)
        if not conn.execute("SELECT pg_try_advisory_lock(hashtext('aimeal_embeddings:recipes'))").fetchone()[0]:
            raise RuntimeError('레시피 임베딩 작업이 이미 실행 중입니다.')
        rows=conn.execute("""
            SELECT r.id,r.ingredients_raw FROM public.recipes r
            JOIN public.recipe_embeddings e ON e.recipe_id=r.id
            WHERE r.use_yn AND e.use_yn AND (
                %s OR e.embedding_status <> 'ready'
                OR e.embedding_model IS DISTINCT FROM %s
                OR e.embedding_version IS DISTINCT FROM %s
                OR e.embedding_text IS DISTINCT FROM r.ingredients_raw)
            ORDER BY r.id
        """,(args.force,model,INPUT_VERSION)).fetchall()
        if args.limit:rows=rows[:args.limit]
        candidates=[]
        for rid,raw in rows:
            # 유효성만 검사한다. 저장/임베딩할 문자열에 strip·정렬·치환은 하지 않는다.
            if raw and any(ch.isalpha() for ch in raw):candidates.append((rid,raw))
            else:blocked.append(rid)
        if blocked:
            conn.execute("""UPDATE public.recipe_embeddings SET embedding_status='failed',
                embedding=NULL,embedding_text=NULL,embedding_model=NULL,embedding_version=NULL,embedded_at=NULL
                WHERE recipe_id=ANY(%s::uuid[])""",(blocked,))
        conn.commit()
        for start in range(0,len(candidates),args.batch_size):
            batch=candidates[start:start+args.batch_size]
            with conn.cursor() as cur:
                cur.executemany("""UPDATE public.recipe_embeddings e SET embedding_status='processing'
                    FROM public.recipes r WHERE r.id=e.recipe_id AND e.recipe_id=%s
                    AND r.ingredients_raw IS NOT DISTINCT FROM %s""",batch)
            conn.commit()
            try:
                texts=[raw for _,raw in batch]
                submitted.extend(str(rid) for rid,_ in batch)
                # 레시피 원문 하나당 입력 하나. 여러 레시피의 요청만 배치로 묶는다.
                vectors=embeddings.embed_documents(texts)
                if len(vectors)!=len(batch) or any(len(v)!=DIMENSIONS or not np.isfinite(v).all()
                    or np.linalg.norm(v)==0 for v in vectors):raise ValueError('invalid_embedding')
                # 모델 호출 도중 원문이 바뀌면 결과를 버리고, 저장하는 짧은 동안만 원문 행을 잠근다.
                current=dict(conn.execute('SELECT id,ingredients_raw FROM public.recipes '
                    'WHERE id=ANY(%s::uuid[]) ORDER BY id FOR UPDATE',([r[0] for r in batch],)).fetchall())
                values=[(raw,np.asarray(vector,dtype=np.float32),model,INPUT_VERSION,rid)
                        for (rid,raw),vector in zip(batch,vectors) if current.get(rid)==raw]
                if values:
                    with conn.cursor() as cur:
                        cur.executemany("""UPDATE public.recipe_embeddings SET embedding_text=%s,embedding=%s,
                            embedding_model=%s,embedding_version=%s,embedding_status='ready',embedded_at=now()
                            WHERE recipe_id=%s""",values)
                conn.commit();saved+=len(values);stale+=len(batch)-len(values)
            except Exception as exc:
                conn.rollback()
                with conn.cursor() as cur:
                    cur.executemany("""UPDATE public.recipe_embeddings e SET embedding_status='failed'
                        FROM public.recipes r WHERE r.id=e.recipe_id AND e.recipe_id=%s
                        AND r.ingredients_raw IS NOT DISTINCT FROM %s AND e.embedding_status='processing'""",batch)
                conn.commit();failed+=len(batch)
                errors.append({'batch_start':start,'exception':type(exc).__name__});break
            print(f'recipes: processed={min(start+len(batch),len(candidates))}/{len(candidates)} saved={saved}',flush=True)
    report=dict(finished_at=datetime.now().astimezone().isoformat(),target='recipes',model=model,
        dimensions=DIMENSIONS,input_version=INPUT_VERSION,candidates=len(candidates),saved=saved,
        stale_results_discarded=stale,blocked_input_count=len(blocked),blocked_recipe_ids=[str(x) for x in blocked],
        failed=failed,submitted_input_count=len(submitted),unique_submitted_count=len(set(submitted)),
        duplicate_submitted_inputs=len(submitted)-len(set(submitted)),errors=errors)
    (ROOT/'results/embedding_recipes_summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(report,ensure_ascii=False,indent=2));return 1 if failed else 0


if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception as exc:
        print(f'Embedding failed: {type(exc).__name__}. 환경변수·결과 보고서를 확인하세요.',file=sys.stderr)
        raise SystemExit(1) from None
