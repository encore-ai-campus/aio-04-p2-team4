"""public 레시피 조회와 pgvector 코사인 검색. 개인 냉장고는 구성원만 접근."""
from contextlib import contextmanager
import json
from psycopg import Error as DatabaseError
from psycopg.rows import dict_row
from shared.database import connection
from .config import EXCLUDED_PANTRY_NAMES, SOY_SAUCE_ALIASES, REQUESTED_RECOMMENDATION_LIMIT, REQUESTED_FALLBACK_LIMIT, RecipeError, setting
from .embeddings import DIMENSIONS, FRIDGE_VERSION, RECIPE_VERSION, validate_vector, vector_literal
from .matching import RECOMMENDATION_SQL, REQUESTED_RECOMMENDATION_SQL
from .availability import AVAILABILITY_SQL
from .profile_preferences import recommendation_preferences

CARD_FIELDS = """r.id, r.title, r.cooking_method, r.dish_type, r.energy_kcal,
    r.cover_small_source_url, r.ingredients_raw, r.source_hashtag"""


class RecipeRepository:
    def __init__(self, db=None):
        # db를 주면 동일 트랜잭션을 사용: 테스트 데이터를 rollback 가능.
        self.db = db

    def recommend_by_ingredients(self, fridge_id: str, user_id: str, limit: int, *, exclusions=(), requested_diet=None) -> dict:
        with self.cursor() as cur:
            rules = self._profile_rules(cur, fridge_id, user_id, exclusions, requested_diet)
            cur.execute(RECOMMENDATION_SQL, (fridge_id, user_id, list(EXCLUDED_PANTRY_NAMES), rules, limit))
            result = cur.fetchone()
        if result is None:
            raise RecipeError("냉장고가 없거나 접근 권한이 없어요.", 404)
        result["applied_diet"] = json.loads(rules)["diet"]
        result["has_restrictions"] = json.loads(rules)["strict"]
        return result

    def ensure_fridge_access(self, fridge_id: str, user_id: str) -> None:
        """Check membership before sending even the request text to the parser."""
        with self.cursor() as cur:
            cur.execute("""SELECT f.id
                FROM public.fridges f WHERE f.id=%s AND f.use_yn
                AND EXISTS (SELECT 1 FROM public.fridge_members m
                    WHERE m.fridge_id=f.id AND m.user_id=%s AND m.use_yn)""", (fridge_id,user_id))
            row = cur.fetchone()
        if row is None:
            raise RecipeError("냉장고가 없거나 접근 권한이 없어요.",404)

    def ingredient_availability(self, recipe_id: str, fridge_id: str, user_id: str) -> dict:
        with self.cursor() as cur:
            cur.execute(AVAILABILITY_SQL, (fridge_id, user_id, list(EXCLUDED_PANTRY_NAMES), recipe_id, recipe_id))
            row=cur.fetchone()
        if row is None:
            raise RecipeError("레시피 또는 냉장고가 없거나 접근 권한이 없어요.",404)
        return dict(row)

    def recommend_with_requested_ingredients(self, fridge_id: str, user_id: str,
                                            names: list[str], limit: int, *, exclusions=(), requested_diet=None) -> dict:
        with self.cursor() as cur:
            rules = self._profile_rules(cur, fridge_id, user_id, exclusions, requested_diet)
            cur.execute(REQUESTED_RECOMMENDATION_SQL, (
                fridge_id,user_id,names,list(EXCLUDED_PANTRY_NAMES),rules,
                min(limit,REQUESTED_RECOMMENDATION_LIMIT),min(limit,REQUESTED_FALLBACK_LIMIT)))
            result = cur.fetchone()
        if result is None:
            raise RecipeError("냉장고가 없거나 접근 권한이 없어요.",404)
        result["applied_diet"] = json.loads(rules)["diet"]
        result["has_restrictions"] = json.loads(rules)["strict"]
        return result

    def profile_context(self, fridge_id: str, user_id: str) -> list[dict]:
        with self.cursor() as cur:
            return self._profile_rows(cur, fridge_id, user_id)

    def _profile_rules(self, cur, fridge_id: str, user_id: str, exclusions, requested_diet=None) -> str:
        rows = self._profile_rows(cur, fridge_id, user_id)
        return json.dumps(recommendation_preferences(rows, exclusions, requested_diet), ensure_ascii=False)

    def _profile_rows(self, cur, fridge_id: str, user_id: str) -> list[dict]:
        cur.execute("""SELECT s.diet, s.allergy_status, s.allergy, s.excluded_ingredients,
                       s.user_id = %s AS is_self
                FROM public.account_settings s
                WHERE s.user_id = %s OR (s.shared AND EXISTS (
                    SELECT 1 FROM public.fridge_members own
                    JOIN public.fridge_members member USING (fridge_id)
                    JOIN public.fridges f ON f.id = own.fridge_id
                    WHERE own.user_id = %s AND own.fridge_id = %s AND own.use_yn AND f.use_yn
                      AND member.user_id = s.user_id AND member.use_yn
                ))""", (user_id, user_id, user_id, fridge_id))
        return [dict(row) for row in cur.fetchall()]

    @contextmanager
    def cursor(self):
        try:
            if self.db is not None:
                with self.db.cursor(row_factory=dict_row) as cur:
                    yield cur
            else:
                with connection() as db, db.cursor(row_factory=dict_row) as cur:
                    cur.execute("SET LOCAL statement_timeout = '12s'")
                    yield cur
        except DatabaseError:
            raise RecipeError("레시피 DB에 연결하지 못했어요. DATABASE_URL과 테이블 설정을 확인해 주세요.") from None

    def search_model(self) -> str:
        model = setting("OPENAI_EMBEDDING_MODEL")
        if not model:
            raise RecipeError(".env에 기존 레시피를 임베딩한 OPENAI_EMBEDDING_MODEL을 설정해 주세요.")
        with self.cursor() as cur:
            cur.execute("""SELECT 1 FROM public.recipe_embeddings e JOIN public.recipes r ON r.id=e.recipe_id
                WHERE e.use_yn AND r.use_yn AND e.embedding_status='ready' AND e.embedding IS NOT NULL
                AND e.embedding_model=%s AND e.embedding_version=%s
                AND e.embedding_text IS NOT DISTINCT FROM r.ingredients_raw
                AND extensions.vector_dims(e.embedding)=%s LIMIT 1""", (model, RECIPE_VERSION, DIMENSIONS))
            if not cur.fetchone():
                raise RecipeError("같은 모델·버전의 최신 레시피 벡터가 없어요. 임베딩 상태를 확인해 주세요.", 409)
        return model

    def search(self, vector, model: str, limit: int = 6, minimum: float = 0,
               excluded: list[str] | None = None, required: list[str] | None = None) -> list[dict]:
        literal = vector_literal(vector)
        # 한 그룹 안은 동의어 OR, 그룹 사이는 AND입니다. 벡터 점수는 변경하지 않습니다.
        aliases = {"달걀": ["달걀", "계란"], "계란": ["달걀", "계란"]}
        aliases.update({"".join(name.split()): list(SOY_SAUCE_ALIASES) for name in SOY_SAUCE_ALIASES})
        groups = [aliases.get("".join(name.split()), [name]) for name in (required or [])]
        exclusion_names = list(dict.fromkeys(alias for name in (excluded or []) for alias in aliases.get("".join(name.split()), [name])))
        with self.cursor() as cur:
            # similarity = 1 - cosine distance. SQL 값은 모두 바인딩합니다.
            cur.execute(f"""SELECT {CARD_FIELDS},
                1 - (e.embedding OPERATOR(extensions.<=>) %s::extensions.vector) AS similarity
                FROM public.recipe_embeddings e JOIN public.recipes r ON r.id=e.recipe_id
                WHERE e.use_yn AND r.use_yn AND e.embedding_status='ready' AND e.embedding IS NOT NULL
                  AND e.embedding_model=%s AND e.embedding_version=%s
                  AND e.embedding_text IS NOT DISTINCT FROM r.ingredients_raw
                  AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(%s::jsonb) AS g(names)
                      WHERE NOT EXISTS (SELECT 1 FROM jsonb_array_elements_text(g.names) AS a(name)
                          WHERE position(lower(a.name) in lower(coalesce(r.ingredients_raw,''))) > 0))
                  AND NOT EXISTS (SELECT 1 FROM unnest(%s::text[]) AS x(name)
                      WHERE position(lower(x.name) in lower(coalesce(r.ingredients_raw,''))) > 0)
                  AND 1 - (e.embedding OPERATOR(extensions.<=>) %s::extensions.vector) >= %s
                ORDER BY e.embedding OPERATOR(extensions.<=>) %s::extensions.vector, r.id LIMIT %s""",
                (literal, model, RECIPE_VERSION, json.dumps(groups), exclusion_names, literal, minimum, literal, limit))
            return [dict(row) for row in cur.fetchall()]

    def fridges(self, user_id: str) -> list[dict]:
        with self.cursor() as cur:
            cur.execute("""SELECT f.id,f.name,
                f.ingredients_version,f.embedded_ingredients_version,
                ARRAY(SELECT DISTINCT btrim(c.ingredient_name, E' \\t\\n\\r')
                      FROM public.fridge_ingredients_current c
                      WHERE c.fridge_id=f.id AND c.is_available
                        AND btrim(c.ingredient_name, E' \\t\\n\\r') <> ''
                      ORDER BY 1) AS ingredient_names
                FROM public.fridges f JOIN public.fridge_members m ON m.fridge_id=f.id
                WHERE m.user_id=%s AND m.use_yn AND f.use_yn ORDER BY f.created_at,f.id""", (user_id,))
            return [dict(row, id=str(row["id"])) for row in cur.fetchall()]

    def fridge_vector(self, fridge_id: str, user_id: str, model: str) -> dict:
        with self.cursor() as cur:
            cur.execute("""SELECT f.* FROM public.fridges f JOIN public.fridge_members m ON m.fridge_id=f.id
                WHERE f.id=%s AND m.user_id=%s AND m.use_yn AND f.use_yn""", (fridge_id, user_id))
            row = cur.fetchone()
        if row is None:
            raise RecipeError("냉장고가 없거나 접근 권한이 없어요.", 404)
        if (row["embedding_status"] != "ready" or row["embedding"] is None
                or row["embedded_ingredients_version"] != row["ingredients_version"]
                or row["embedding_model"] != model or row["embedding_version"] != FRIDGE_VERSION
                or not row["embedding_text"]):
            raise RecipeError("냉장고 재료 벡터를 최신 상태로 갱신한 뒤 다시 추천해 주세요.", 409)
        value = row["embedding"]
        row["vector"] = validate_vector(json.loads(value) if isinstance(value, str) else value)
        return row

    def fridge_refresh_snapshot(self, fridge_id: str, user_id: str) -> dict:
        with self.cursor() as cur:
            cur.execute("""SELECT f.id,f.ingredients_version,
                ARRAY(SELECT DISTINCT c.ingredient_name FROM public.fridge_ingredients_current c
                      WHERE c.fridge_id=f.id AND c.is_available ORDER BY c.ingredient_name) AS names
                FROM public.fridges f JOIN public.fridge_members m ON m.fridge_id=f.id
                WHERE f.id=%s AND f.use_yn AND m.user_id=%s AND m.use_yn""", (fridge_id,user_id))
            row = cur.fetchone()
        if row is None:
            raise RecipeError("냉장고가 없거나 접근 권한이 없어요.",404)
        return dict(row)

    def save_fridge_vector(self, fridge_id: str, user_id: str, version: int,
                           text: str, vector, model: str) -> bool:
        with self.cursor() as cur:
            cur.execute("""UPDATE public.fridges f SET embedding_text=%s,embedding=%s::extensions.vector,
                embedding_model=%s,embedding_version=%s,embedded_ingredients_version=%s,
                embedding_status='ready',embedded_at=now(),updated_at=now()
                WHERE f.id=%s AND f.use_yn AND f.ingredients_version=%s
                  AND EXISTS(SELECT 1 FROM public.fridge_members m
                             WHERE m.fridge_id=f.id AND m.user_id=%s AND m.use_yn)""",
                (text,vector_literal(vector),model,FRIDGE_VERSION,version,fridge_id,version,user_id))
            return cur.rowcount == 1

    def detail(self, recipe_id: str) -> dict:
        with self.cursor() as cur:
            cur.execute("""SELECT id,title,cooking_method,dish_type,serving_weight_g,energy_kcal,
                carbohydrate_g,protein_g,fat_g,sodium_mg,source_hashtag,cover_small_source_url,
                ingredients_raw,sodium_reduction_tip FROM public.recipes WHERE id=%s AND use_yn""", (recipe_id,))
            row = cur.fetchone()
            if row is None:
                raise RecipeError("레시피를 찾을 수 없어요.", 404)
            recipe = dict(row)
            cur.execute("""SELECT source_step_no,instruction,source_image_url FROM public.recipe_steps
                WHERE recipe_id=%s AND use_yn ORDER BY source_step_no ASC""", (recipe_id,))
            recipe["steps"] = [dict(step) for step in cur.fetchall()]
        return recipe
