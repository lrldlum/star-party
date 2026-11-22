# Engine API tests check the stack right after each upload: stack inline (the server stacks in the background).
import os

os.environ.setdefault("BACKGROUND_INTEGRATE", "0")
os.environ.setdefault("ASYNC_INGEST", "0")  # most API tests check the sub right after upload; async has its own tests
os.environ.setdefault("REFRESH_LIVE_LOOKS", "0")  # the startup Live-look refresh has its own test
