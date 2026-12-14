"""Read-only SQL recommendation diagnostic; no OpenAI or embedding calls."""
import argparse
import json
from uuid import UUID
import psycopg
from psycopg.rows import dict_row
from .config import setting, RecipeError
from .repository import RecipeRepository
from .schemas import RecommendationRequest
from .service import recommend


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fridge-id',type=UUID,required=True)
    parser.add_argument('--user-id',type=UUID,required=True,help='Existing member to verify; not an HTTP authentication substitute')
    args=parser.parse_args()
    with psycopg.connect(setting('DATABASE_URL'),connect_timeout=15,
                         options='-c default_transaction_read_only=on',row_factory=dict_row) as db:
        repo=RecipeRepository(db)
        result=recommend(RecommendationRequest(fridge_id=args.fridge_id),str(args.user_id),repo)
        if result['recipes']:
            detail=repo.detail(result['recipes'][0]['recipe_id'])
            numbers=[s['source_step_no'] for s in detail['steps']]
            assert numbers==sorted(numbers)
        print(json.dumps(result,ensure_ascii=False,indent=2,default=str))


if __name__=='__main__':
    try:
        main()
    except RecipeError as error:
        print(error.message)
        raise SystemExit(1) from None
