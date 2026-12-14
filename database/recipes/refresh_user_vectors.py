"""냉장고·사용자 선호 재료명 벡터 갱신. 레시피 원문 임베딩과 분리."""
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
from langchain_openai import OpenAIEmbeddings
from pgvector.psycopg import register_vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _common import ROOT, connect, required_env

DIMENSIONS = 384
INPUT_VERSION = 'ingredient_names_sorted_v1'
# 대상에 따라 테이블/버전/재료 조회만 바꾸고 같은 임베딩 과정을 사용한다.
TARGETS = {
    'fridges': dict(table='fridges', key='id', version='ingredients_version',
        embedded='embedded_ingredients_version',
        names="SELECT ingredient_name FROM public.fridge_ingredients_current WHERE fridge_id=e.id AND is_available",
        active='e.use_yn'),
    'preferences': dict(table='user_ingredient_preferences_embeddings',key='user_id',version='preferences_version',
        embedded='embedded_preferences_version',
        names="SELECT ingredient_name FROM public.user_ingredient_preferences WHERE user_id=e.user_id AND preference='like'",
        active='true'),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target',choices=TARGETS,default='fridges')
    parser.add_argument('--model',help='.env의 OPENAI_EMBEDDING_MODEL을 명시적으로 재정의')
    parser.add_argument('--batch-size',type=int,default=64)
    parser.add_argument('--limit',type=int,help='소량 시범 실행')
    parser.add_argument('--force',action='store_true',help='같은 모델의 ready 벡터도 다시 생성; API 비용 발생')
    args=parser.parse_args()
    if not 1 <= args.batch_size <= 128: parser.error('batch-size는 1~128')
    model=args.model or required_env('OPENAI_EMBEDDING_MODEL')
    if model not in ('text-embedding-3-small','text-embedding-3-large'):
        raise RuntimeError('384차원 설정을 지원하는 올바른 text-embedding-3 모델명을 확인하세요.')
    config=TARGETS[args.target]
    table,key,version,embedded=(config[k] for k in ('table','key','version','embedded'))
    embeddings=OpenAIEmbeddings(model=model,api_key=required_env('OPENAI_API_KEY'),
        dimensions=DIMENSIONS,max_retries=2,request_timeout=90)
    saved=stale=failed=empty=0
    errors=[]
    with connect() as conn:
        register_vector(conn)
        # 이 스크립트를 중복 실행해 같은 대상에 API 비용이 중복 발생하는 것을 막는다.
        locked=conn.execute('SELECT pg_try_advisory_lock(hashtext(%s))',
                            (f'aimeal_embeddings:{args.target}',)).fetchone()[0]
        if not locked: raise RuntimeError('동일 대상의 임베딩 작업이 실행 중입니다.')
        query=f"""SELECT e.{key},e.{version},ARRAY({config['names']}) AS names
            FROM public.{table} e WHERE {config['active']}
            AND (%s OR e.embedding_status <> 'ready' OR e.embedding_model IS DISTINCT FROM %s
                 OR e.embedding_version IS DISTINCT FROM %s)
            ORDER BY e.{key}"""
        rows=conn.execute(query,(args.force,model,INPUT_VERSION)).fetchall()
        if args.limit: rows=rows[:args.limit]
        conn.commit()
        candidates=[]
        for row_id,revision,names in rows:
            text=', '.join(sorted({name.strip() for name in names if name and name.strip()}))
            if not text:
                state='empty'
                conn.execute(f'UPDATE public.{table} SET embedding_status=%s,embedding=NULL,'
                    f'embedding_text=NULL,embedding_model=NULL,embedding_version=NULL,'
                    f'{embedded}=NULL,embedded_at=NULL WHERE {key}=%s AND {version}=%s',
                    (state,row_id,revision))
                empty+=1
            else:candidates.append((row_id,revision,text))
        conn.commit()
        for start in range(0,len(candidates),args.batch_size):
            batch=candidates[start:start+args.batch_size]
            with conn.cursor() as cur:
                cur.executemany(f"UPDATE public.{table} SET embedding_status='processing' "
                    f"WHERE {key}=%s AND {version}=%s",[(r[0],r[1]) for r in batch])
            conn.commit()
            try:
                # 수업 day33 s2_ingest_wine_pgvector.py와 같은 핵심 호출.
                vectors=embeddings.embed_documents([r[2] for r in batch])
                if len(vectors)!=len(batch):raise ValueError('embedding_count_mismatch')
                for vector in vectors:
                    if len(vector)!=DIMENSIONS or not np.isfinite(vector).all() or np.linalg.norm(vector)==0:
                        raise ValueError('invalid_embedding')
                for (row_id,revision,text),vector in zip(batch,vectors):
                    # 모델 호출 중 재료가 바뀌었다면 이전 결과를 저장하지 않는다.
                    result=conn.execute(f"UPDATE public.{table} SET embedding_text=%s,embedding=%s,"
                        f"embedding_model=%s,embedding_version=%s,{embedded}=%s,"
                        f"embedding_status='ready',embedded_at=now() WHERE {key}=%s AND {version}=%s",
                        (text,np.array(vector,dtype=np.float32),model,INPUT_VERSION,revision,row_id,revision))
                    saved+=result.rowcount;stale+=1-result.rowcount
                conn.commit()
            except Exception as exc:
                conn.rollback()
                # 외부 응답·인증키는 저장하지 않고 예외 종류만 기록한다.
                errors.append({'batch_start':start,'exception':type(exc).__name__})
                with conn.cursor() as cur:
                    cur.executemany(f"UPDATE public.{table} SET embedding_status='failed' "
                        f"WHERE {key}=%s AND {version}=%s AND embedding_status='processing'",
                        [(r[0],r[1]) for r in batch])
                conn.commit();failed+=len(batch)
            print(f'{args.target}: processed={min(start+len(batch),len(candidates))}/{len(candidates)} saved={saved} failed={failed}',flush=True)
            if failed:break  # 인증/모델 오류로 모든 배치를 반복 호출하지 않는다.
    summary=dict(finished_at=datetime.now().astimezone().isoformat(),target=args.target,
                 model=model,dimensions=DIMENSIONS,input_version=INPUT_VERSION,
                 requested_candidates=len(candidates),saved=saved,stale_results_discarded=stale,
                 empty_inputs=empty,failed=failed,errors=errors)
    (ROOT/f'results/embedding_{args.target}_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    return 1 if failed else 0


if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception as exc:
        print(f'Embedding failed: {type(exc).__name__}. 환경변수·결과 보고서를 확인하세요.',file=sys.stderr)
        raise SystemExit(1) from None
