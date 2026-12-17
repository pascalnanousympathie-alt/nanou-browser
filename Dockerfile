FROM mcr.microsoft.com/playwright/python:v1.55.0-noble

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app
COPY agent-service/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY agent-service/server.py /app/server.py
COPY agent-service/advanced_navigation.py /app/advanced_navigation.py
COPY agent-service/memory_profile.py /app/memory_profile.py
COPY agent-service/private_workspace.py /app/private_workspace.py
COPY agent-service/private_worker_bridge.py /app/private_worker_bridge.py
COPY agent-service/github_ci_bridge.py /app/github_ci_bridge.py
COPY agent-service/private_workspace_store.py /app/private_workspace_store.py
COPY agent-service/profile_vault.py /app/profile_vault.py
COPY agent-service/private_profile_store.py /app/private_profile_store.py
COPY agent-service/profile_redirect_guard.py /app/profile_redirect_guard.py
COPY agent-service/oauth_resource.py /app/oauth_resource.py
COPY agent-service/browser_ui.html /app/browser_ui.html
COPY agent-service/credential_vault.py /app/credential_vault.py
COPY agent-service/credential_approval.py /app/credential_approval.py
COPY agent-service/run_store.py /app/run_store.py
COPY agent-service/migrations /app/migrations

EXPOSE 8080
CMD ["sh", "-c", "uvicorn server:app --host 0.0.0.0 --port ${PORT:-8080}"]
