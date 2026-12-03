CREATE TABLE IF NOT EXISTS nanou_browser_agent_runs (
    run_id UUID PRIMARY KEY,
    goal TEXT NOT NULL CHECK (char_length(goal) BETWEEN 3 AND 4000),
    start_url TEXT,
    session_id TEXT,
    max_steps SMALLINT NOT NULL CHECK (max_steps BETWEEN 1 AND 20),
    status TEXT NOT NULL CHECK (
        status IN ('queued', 'running', 'completed', 'failed', 'cancelled', 'interrupted')
    ),
    created_at TIMESTAMPTZ NOT NULL,
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    result JSONB,
    error TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_nanou_browser_agent_runs_created
    ON nanou_browser_agent_runs (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_nanou_browser_agent_runs_status
    ON nanou_browser_agent_runs (status, created_at DESC);
