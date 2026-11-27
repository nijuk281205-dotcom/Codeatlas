"""python run.py  ->  http://127.0.0.1:8000   (HOST/PORT env vars are honoured for hosting)"""
import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run("app.main:app", host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")))
