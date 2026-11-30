"""uv run python -m anc_service --engine-dir /tmp/anc --data ../data --port 8000"""
import argparse

import uvicorn

from .app import create_app

ap = argparse.ArgumentParser()
ap.add_argument("--engine-dir", default="/tmp/anc")
ap.add_argument("--data", default="../data")
ap.add_argument("--host", default="127.0.0.1")
ap.add_argument("--port", type=int, default=8000)
a = ap.parse_args()
uvicorn.run(create_app(a.engine_dir, a.data), host=a.host, port=a.port)
