-- Agent-published HTML/JS bundles and attachments, served under capability URLs. One artifact
-- per (session, name); every upload is a new immutable version.
CREATE TABLE artifacts (
    id bigserial PRIMARY KEY,
    session_id uuid NOT NULL,
    name text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('bundle', 'attachment')),
    token text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (session_id, name)
);

CREATE TABLE artifact_versions (
    artifact_id bigint NOT NULL REFERENCES artifacts (id) ON DELETE CASCADE,
    version integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (artifact_id, version)
);

CREATE TABLE artifact_files (
    artifact_id bigint NOT NULL,
    version integer NOT NULL,
    path text NOT NULL,
    content_type text NOT NULL,
    data bytea NOT NULL,
    PRIMARY KEY (artifact_id, version, path),
    FOREIGN KEY (artifact_id, version) REFERENCES artifact_versions (artifact_id, version)
        ON DELETE CASCADE
);
