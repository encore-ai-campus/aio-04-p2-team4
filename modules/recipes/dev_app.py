"""레시피만 독립 실행: uvicorn modules.recipes.dev_app:app --reload --port 8001"""
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from .router import router

app = FastAPI(title="AImeal 레시피 개발 서버")
app.include_router(router)


@app.get("/", include_in_schema=False)
def index():
    return RedirectResponse("/api/recipes/page")
