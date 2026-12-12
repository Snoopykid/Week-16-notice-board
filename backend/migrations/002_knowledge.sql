CREATE TABLE files (
    id uuid PRIMARY KEY,
    goal_id uuid NOT NULL REFERENCES goals ON DELETE CASCADE,
    original_name text NOT NULL,
    storage_key text NOT NULL UNIQUE,
    media_type text NOT NULL,
    size_bytes bigint NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (goal_id, id)
);

CREATE TABLE knowledge_sources (
    id uuid PRIMARY KEY,
    goal_id uuid NOT NULL REFERENCES goals ON DELETE CASCADE,
    note_id uuid UNIQUE,
    file_id uuid UNIQUE,
    kind text NOT NULL,
    status text NOT NULL CHECK (status IN ('processing', 'ready', 'failed')),
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    indexed_revision bigint CHECK (indexed_revision > 0),
    extracted_pages jsonb CHECK (jsonb_typeof(extracted_pages) = 'array'),
    failure_code text,
    failure_message text,
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (goal_id, note_id) REFERENCES notes (goal_id, id) ON DELETE CASCADE,
    FOREIGN KEY (goal_id, file_id) REFERENCES files (goal_id, id) ON DELETE CASCADE,
    CHECK (
        (kind = 'goal' AND note_id IS NULL AND file_id IS NULL)
        OR (kind = 'note' AND note_id IS NOT NULL AND file_id IS NULL)
        OR (kind = 'file' AND note_id IS NULL AND file_id IS NOT NULL)
    ),
    CHECK (status <> 'ready' OR (indexed_revision IS NOT NULL AND indexed_revision = revision))
);
CREATE UNIQUE INDEX knowledge_sources_one_goal ON knowledge_sources (goal_id) WHERE kind = 'goal';
CREATE INDEX knowledge_sources_goal_status ON knowledge_sources (goal_id, status);
CREATE INDEX knowledge_sources_goal_note ON knowledge_sources (goal_id, note_id);
CREATE INDEX knowledge_sources_goal_file ON knowledge_sources (goal_id, file_id);

CREATE TABLE chunks (
    id uuid PRIMARY KEY,
    source_id uuid NOT NULL REFERENCES knowledge_sources ON DELETE CASCADE,
    revision bigint NOT NULL CHECK (revision > 0),
    ordinal integer NOT NULL CHECK (ordinal >= 0),
    page integer CHECK (page >= 1),
    content text NOT NULL,
    embedding vector(1536) NOT NULL,
    UNIQUE (source_id, revision, ordinal)
);

CREATE TABLE file_deletions (
    storage_key text PRIMARY KEY,
    attempts integer NOT NULL DEFAULT 0,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO knowledge_sources (id, goal_id, kind, status)
SELECT gen_random_uuid(), id, 'goal', 'processing' FROM goals
ON CONFLICT DO NOTHING;

INSERT INTO knowledge_sources (id, goal_id, note_id, kind, status)
SELECT gen_random_uuid(), goal_id, id, 'note', 'processing' FROM notes
ON CONFLICT DO NOTHING;
