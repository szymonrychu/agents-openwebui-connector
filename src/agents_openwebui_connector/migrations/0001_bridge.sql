-- The one Open WebUI App identity: written once, read on every reconnect (a changed token or
-- installation id makes Open WebUI refuse the connection).
CREATE TABLE app_state (
    id smallint PRIMARY KEY CHECK (id = 1),
    installation_id uuid NOT NULL,
    connection_token text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- One channel per agent session.
CREATE TABLE channels (
    session_id uuid PRIMARY KEY,
    channel_id text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Users already added to a channel (an add is skipped when the row exists).
CREATE TABLE channel_members (
    session_id uuid NOT NULL REFERENCES channels (session_id) ON DELETE CASCADE,
    email text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (session_id, email)
);

-- Messages already forwarded to the orchestrator (dedup between events and polling).
CREATE TABLE inbound (
    message_id text PRIMARY KEY,
    session_id uuid NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now()
);
