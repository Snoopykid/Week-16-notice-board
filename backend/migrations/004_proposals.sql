CREATE TABLE plan_proposals (
    id uuid PRIMARY KEY,
    goal_id uuid NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    run_id uuid REFERENCES agent_runs(id) ON DELETE SET NULL,
    mode text NOT NULL CHECK (mode IN ('plan', 'replan')),
    status text NOT NULL CHECK (status IN ('draft', 'committed', 'expired')),
    payload jsonb NOT NULL,
    base_versions jsonb NOT NULL,
    expires_at timestamptz NOT NULL,
    committed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX plan_proposals_goal_status_idx ON plan_proposals (goal_id, status);
CREATE UNIQUE INDEX plan_proposals_run_idx ON plan_proposals (run_id);

ALTER TABLE messages ADD COLUMN event_draft jsonb;
