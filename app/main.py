from fastapi import FastAPI
from sqlalchemy import text

from app.db import engine
from app.routers import accounts, transfers

app = FastAPI(title="Transaction Ledger API")
app.include_router(accounts.router)
app.include_router(transfers.router)


@app.get("/health")
def health():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok"}
