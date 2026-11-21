# Engine API tests check the stack right after each upload: stack inline (the server stacks in the background).
import os

os.environ.setdefault("BACKGROUND_INTEGRATE", "0")
