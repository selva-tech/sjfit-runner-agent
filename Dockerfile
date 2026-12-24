FROM python:3.13-slim

WORKDIR /app

# The SDK package includes the Claude Code program it runs, so no Node.js needed.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .

# Run as a normal user. /tmp is the only folder the agent writes to.
RUN useradd --uid 10001 --no-create-home agent
USER 10001
ENV HOME=/tmp \
    PYTHONUNBUFFERED=1 \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1

EXPOSE 8080
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
