"""Memory: passages and hybrid search (rag), local embedding model (embedmodel), text extraction.

Layer above llm (transcription and summary of documents) and db; the connectors put what they read into it
(Drive), the features search it. Nothing at import (the Dockerfile runs `python -m assistant.memory.embedmodel` with
only this package copied).
"""
