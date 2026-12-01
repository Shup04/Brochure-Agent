import os

from openai import OpenAI


def build_client() -> OpenAI:
    if not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError("The site owner needs to configure OPENAI_API_KEY to enable AI drafting.")
    # Leave time for upload parsing and the HTTP response inside the Vercel function.
    return OpenAI(timeout=235, max_retries=0)
