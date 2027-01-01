# The image in which models are fitted (plan GDR6, SBR3). Nothing that trades contains it: PyTorch lives here only, and what leaves
# is a file of weights with a fingerprint, which the engine calculates. Built on the API's image (`base`), so that the engine and
# the reading of prices are the same code.
FROM base
RUN pip install --no-cache-dir torch==2.7.1 --index-url https://download.pytorch.org/whl/cpu
WORKDIR /app
