CREATE EXTENSION IF NOT EXISTS vector;

CREATE FUNCTION valid_goal_tags(tags text[]) RETURNS boolean
LANGUAGE sql IMMUTABLE STRICT AS $$
    SELECT cardinality(tags) <= 20
       AND count(DISTINCT tag COLLATE "C") = cardinality(tags)
       AND coalesce(bool_and(length(tag) BETWEEN 1 AND 40 AND tag ~ '[^[:space:]]'), true)
    FROM unnest(tags) AS tag
$$;

CREATE TABLE goals (
    id uuid PRIMARY KEY,
    title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200 AND title ~ '[^[:space:]]'),
    body text NOT NULL DEFAULT '' CHECK (length(body) <= 50000),
    tags text[] NOT NULL DEFAULT '{}' CHECK (valid_goal_tags(tags)),
    due_at timestamptz NOT NULL CHECK (extract(second FROM due_at) = 0),
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX goals_created_id ON goals (created_at DESC, id);

CREATE TABLE notes (
    id uuid PRIMARY KEY,
    goal_id uuid NOT NULL REFERENCES goals ON DELETE CASCADE,
    body text NOT NULL CHECK (length(body) BETWEEN 1 AND 20000 AND body ~ '[^[:space:]]'),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (goal_id, id)
);

CREATE TABLE tasks (
    id uuid PRIMARY KEY,
    goal_id uuid NOT NULL REFERENCES goals ON DELETE CASCADE,
    title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200 AND title ~ '[^[:space:]]'),
    memo text NOT NULL DEFAULT '' CHECK (length(memo) <= 20000),
    estimated_minutes integer NOT NULL CHECK (
        estimated_minutes BETWEEN 15 AND 10080 AND estimated_minutes % 15 = 0
    ),
    position integer NOT NULL CHECK (position >= 0),
    basis text NOT NULL CHECK (basis IN ('source', 'estimate', 'user')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (goal_id, id)
);
CREATE INDEX tasks_goal_position ON tasks (goal_id, position);

CREATE TABLE task_dependencies (
    goal_id uuid NOT NULL REFERENCES goals ON DELETE CASCADE,
    task_id uuid NOT NULL,
    depends_on_id uuid NOT NULL,
    PRIMARY KEY (task_id, depends_on_id),
    FOREIGN KEY (goal_id, task_id) REFERENCES tasks (goal_id, id) ON DELETE CASCADE,
    FOREIGN KEY (goal_id, depends_on_id) REFERENCES tasks (goal_id, id) ON DELETE CASCADE,
    CHECK (task_id <> depends_on_id)
);
CREATE INDEX task_dependencies_goal_task ON task_dependencies (goal_id, task_id);
CREATE INDEX task_dependencies_goal_predecessor ON task_dependencies (goal_id, depends_on_id);

CREATE TABLE events (
    id uuid PRIMARY KEY,
    goal_id uuid REFERENCES goals ON DELETE CASCADE,
    task_id uuid,
    kind text NOT NULL,
    title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200 AND title ~ '[^[:space:]]'),
    memo text NOT NULL DEFAULT '' CHECK (length(memo) <= 20000),
    starts_at timestamptz NOT NULL CHECK (extract(second FROM starts_at) = 0),
    ends_at timestamptz NOT NULL CHECK (extract(second FROM ends_at) = 0),
    completed boolean NOT NULL DEFAULT false,
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (goal_id, task_id) REFERENCES tasks (goal_id, id) ON DELETE CASCADE,
    CHECK (starts_at < ends_at),
    CHECK (
        (kind = 'appointment' AND goal_id IS NULL AND task_id IS NULL AND NOT completed)
        OR (kind = 'task' AND goal_id IS NOT NULL AND task_id IS NOT NULL
            AND extract(minute FROM starts_at AT TIME ZONE 'Asia/Seoul') % 15 = 0
            AND extract(epoch FROM ends_at - starts_at) % 900 = 0)
    )
);
CREATE INDEX events_range ON events (starts_at, ends_at);
CREATE INDEX events_goal_task ON events (goal_id, task_id);

CREATE TABLE availability_settings (
    id uuid PRIMARY KEY,
    goal_id uuid UNIQUE REFERENCES goals ON DELETE CASCADE,
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX availability_single_default
    ON availability_settings ((goal_id IS NULL)) WHERE goal_id IS NULL;

CREATE TABLE availability_windows (
    id uuid PRIMARY KEY,
    setting_id uuid NOT NULL REFERENCES availability_settings ON DELETE CASCADE,
    weekday smallint NOT NULL CHECK (weekday BETWEEN 1 AND 7),
    start_minute smallint NOT NULL,
    end_minute smallint NOT NULL,
    CHECK (0 <= start_minute AND start_minute < end_minute AND end_minute <= 1440),
    CHECK (start_minute % 15 = 0 AND end_minute % 15 = 0)
);
CREATE INDEX availability_windows_setting ON availability_windows (setting_id);

INSERT INTO availability_settings (id) VALUES (gen_random_uuid());
