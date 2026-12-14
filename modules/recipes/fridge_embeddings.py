"""재료 등록 후 추천 시 해당 냉장고 벡터만 갱신. 외부 API 동안 DB 잠금은 잡지 않음."""
from threading import Lock

from .config import RecipeError
from .embeddings import embed

_locks = [Lock() for _ in range(64)]


def current_fridge_vector(repository, fridge_id: str, user_id: str, model: str) -> dict:
    try:
        return repository.fridge_vector(fridge_id,user_id,model)
    except RecipeError as error:
        if error.status != 409:
            raise
    with _locks[hash(fridge_id) % len(_locks)]:
        # 같은 프로세스의 중복 요청은 먼저 완료한 벡터를 재사용합니다.
        for _ in range(2):
            try:
                return repository.fridge_vector(fridge_id,user_id,model)
            except RecipeError as error:
                if error.status != 409:
                    raise
            snapshot = repository.fridge_refresh_snapshot(fridge_id,user_id)
            text = ", ".join(sorted({name.strip() for name in snapshot["names"] if name and name.strip()}))
            if not text:
                raise RecipeError("냉장고에 재료가 없어요. 먼저 재료를 등록해 주세요.",422)
            vector = embed(text,model)
            if repository.save_fridge_vector(fridge_id,user_id,snapshot["ingredients_version"],text,vector,model):
                return {"vector":vector,"embedding_text":text}
        raise RecipeError("추천 중 재료가 바뀌었어요. 다시 추천해 주세요.",409)
