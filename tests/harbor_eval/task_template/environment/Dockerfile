FROM python:3.12-slim
# For the verifier's grade.py, which runs in this container after the agent
RUN pip install --no-cache-dir pydantic=={pydantic}
COPY app/ /app/
{copy_account}WORKDIR /app
