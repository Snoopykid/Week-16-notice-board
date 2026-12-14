CREATE TABLE conversations (
    id uuid PRIMARY KEY,
    goal_id uuid REFERENCES goals(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX conversations_goal_idx ON conversations (goal_id, created_at DESC, id);

CREATE TABLE messages (
    id uuid PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    content text NOT NULL,
    citations jsonb NOT NULL DEFAULT '[]',
    tools_used jsonb NOT NULL DEFAULT '[]',
    warnings jsonb NOT NULL DEFAULT '[]',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX messages_conversation_idx ON messages (conversation_id, created_at, id);

CREATE TABLE agent_runs (
    id uuid PRIMARY KEY,
    request_id uuid NOT NULL,
    conversation_id uuid NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    request_message_id uuid NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    response_message_id uuid REFERENCES messages(id) ON DELETE SET NULL,
    request_type text NOT NULL CHECK (request_type IN ('ask', 'summarize', 'plan', 'replan', 'event')),
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed', 'limited')),
    started_at timestamptz NOT NULL,
    finished_at timestamptz,
    error_code text
);
CREATE INDEX agent_runs_conversation_idx ON agent_runs (conversation_id);
CREATE INDEX agent_runs_request_message_idx ON agent_runs (request_message_id);
CREATE INDEX agent_runs_response_message_idx ON agent_runs (response_message_id);

CREATE TABLE agent_steps (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    iteration integer NOT NULL CHECK (iteration BETWEEN 1 AND 6),
    tool_call_id text,
    tool_name text,
    arguments jsonb,
    result_summary jsonb,
    status text NOT NULL CHECK (status IN ('succeeded', 'failed', 'blocked')),
    duration_ms integer NOT NULL CHECK (duration_ms >= 0),
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX agent_steps_run_idx ON agent_steps (run_id, iteration);
