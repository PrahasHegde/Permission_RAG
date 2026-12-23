"""Permission-aware multi-tenant RAG."""

import os

# NumPy's math library starts one thread per core. For the small matrices of the built-in embedding model,
# coordinating them takes 20 times longer than the work itself. This must be set before NumPy is imported.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
