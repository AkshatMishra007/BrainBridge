-- BrainBridge V1 schema (PostgreSQL 16 + pgvector).
-- Every tenant-owned table carries organization_id; every query filters on it.
-- This file is the only schema the API uses. It is applied at start-up (see db.py) and is safe to run again.
-- database/migrations holds the planned 22-table design, which is not used yet (see database/README.md).
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS organizations (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL,
  plan        TEXT NOT NULL DEFAULT 'Trial',
  settings    JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS users (
  id              TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  name            TEXT NOT NULL,
  email           TEXT NOT NULL,
  role            TEXT NOT NULL CHECK (role IN ('Admin','Manager','Reviewer','Employee','Successor','HR')),
  team            TEXT NOT NULL DEFAULT 'General',
  password_hash   TEXT,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS users_email_uq ON users (lower(email));
CREATE INDEX IF NOT EXISTS users_org_idx ON users (organization_id);

CREATE TABLE IF NOT EXISTS knowledge_items (
  id                  TEXT PRIMARY KEY,
  organization_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  title               TEXT NOT NULL,
  type                TEXT NOT NULL,
  area                TEXT NOT NULL,
  owner_id            TEXT REFERENCES users(id) ON DELETE SET NULL,
  status              TEXT NOT NULL CHECK (status IN ('Draft','Review','Verified','Outdated','Archived','Rejected')),
  confidentiality     TEXT NOT NULL DEFAULT 'Internal' CHECK (confidentiality IN ('Internal','Restricted')),
  coverage            INT  NOT NULL DEFAULT 0 CHECK (coverage BETWEEN 0 AND 100),
  description         TEXT NOT NULL,
  steps               JSONB NOT NULL DEFAULT '[]'::jsonb,
  exceptions          JSONB NOT NULL DEFAULT '[]'::jsonb,
  contacts            JSONB NOT NULL DEFAULT '[]'::jsonb,
  gaps                JSONB NOT NULL DEFAULT '[]'::jsonb,
  source              TEXT NOT NULL DEFAULT 'Manual entry',
  source_interview_id TEXT,
  review_date         TIMESTAMPTZ,
  verified_at         TIMESTAMPTZ,
  verified_by         TEXT REFERENCES users(id) ON DELETE SET NULL,
  review_note         TEXT,
  created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS knowledge_org_status_idx ON knowledge_items (organization_id, status);
CREATE INDEX IF NOT EXISTS knowledge_org_area_idx ON knowledge_items (organization_id, area);

CREATE TABLE IF NOT EXISTS knowledge_versions (
  id                BIGSERIAL PRIMARY KEY,
  knowledge_item_id TEXT NOT NULL REFERENCES knowledge_items(id) ON DELETE CASCADE,
  version           INT  NOT NULL,
  description       TEXT NOT NULL,
  steps             JSONB NOT NULL DEFAULT '[]'::jsonb,
  exceptions        JSONB NOT NULL DEFAULT '[]'::jsonb,
  contacts          JSONB NOT NULL DEFAULT '[]'::jsonb,
  edited_by         TEXT REFERENCES users(id) ON DELETE SET NULL,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (knowledge_item_id, version)
);

CREATE TABLE IF NOT EXISTS interviews (
  id              TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  area            TEXT NOT NULL,
  topic           TEXT NOT NULL,
  mode            TEXT NOT NULL CHECK (mode IN ('text','voice')),
  status          TEXT NOT NULL CHECK (status IN ('In Progress','Completed')),
  coverage        JSONB NOT NULL DEFAULT '{}'::jsonb,
  asked_slots     JSONB NOT NULL DEFAULT '[]'::jsonb,
  knowledge_id    TEXT REFERENCES knowledge_items(id) ON DELETE SET NULL,
  provider        TEXT NOT NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS interviews_org_user_idx ON interviews (organization_id, user_id);

CREATE TABLE IF NOT EXISTS interview_messages (
  id           BIGSERIAL PRIMARY KEY,
  interview_id TEXT NOT NULL REFERENCES interviews(id) ON DELETE CASCADE,
  seq          INT  NOT NULL,
  role         TEXT NOT NULL CHECK (role IN ('assistant','user')),
  slot         TEXT,
  text         TEXT NOT NULL,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (interview_id, seq)
);

CREATE TABLE IF NOT EXISTS transfer_plans (
  id              TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  title           TEXT NOT NULL,
  area            TEXT NOT NULL,
  owner_id        TEXT REFERENCES users(id) ON DELETE SET NULL,
  successor_id    TEXT REFERENCES users(id) ON DELETE SET NULL,
  status          TEXT NOT NULL CHECK (status IN ('Planned','In Progress','Ready for verification','Verified')),
  due             TIMESTAMPTZ,
  readiness_note  TEXT,
  verified_by     TEXT REFERENCES users(id) ON DELETE SET NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS transfers_org_idx ON transfer_plans (organization_id);

CREATE TABLE IF NOT EXISTS transfer_tasks (
  id               TEXT PRIMARY KEY,
  transfer_plan_id TEXT NOT NULL REFERENCES transfer_plans(id) ON DELETE CASCADE,
  position         INT  NOT NULL,
  title            TEXT NOT NULL,
  status           TEXT NOT NULL CHECK (status IN ('Pending','In Progress','Completed')),
  evidence         TEXT,
  knowledge_item_id TEXT  -- item named in the title; no foreign key, so a deleted item stays hidden (see disclosure.py)
);

CREATE TABLE IF NOT EXISTS documents (
  id              TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  name            TEXT NOT NULL,
  type            TEXT NOT NULL,
  status          TEXT NOT NULL CHECK (status IN ('Indexed','Processing','Failed')),
  size_bytes      BIGINT NOT NULL DEFAULT 0,
  area            TEXT NOT NULL DEFAULT 'General',
  text            TEXT NOT NULL DEFAULT '',
  uploaded_by     TEXT REFERENCES users(id) ON DELETE SET NULL,
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS documents_org_idx ON documents (organization_id);

CREATE TABLE IF NOT EXISTS document_links (
  document_id       TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  knowledge_item_id TEXT NOT NULL REFERENCES knowledge_items(id) ON DELETE CASCADE,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (document_id, knowledge_item_id)
);

-- Retrieval index: one row per knowledge chunk, embedding + model/version (spec: "Embedding model/version is stored").
CREATE TABLE IF NOT EXISTS embeddings (
  id                BIGSERIAL PRIMARY KEY,
  organization_id   TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  knowledge_item_id TEXT NOT NULL REFERENCES knowledge_items(id) ON DELETE CASCADE,
  chunk             TEXT NOT NULL,
  embedding         vector(256) NOT NULL,
  model             TEXT NOT NULL,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS embeddings_org_item_idx ON embeddings (organization_id, knowledge_item_id);
CREATE INDEX IF NOT EXISTS embeddings_hnsw_idx ON embeddings USING hnsw (embedding vector_cosine_ops);

-- Uploaded documents, split into passages for the assistant. Kept apart from `embeddings` because document
-- text has not been verified by a reviewer.
CREATE TABLE IF NOT EXISTS document_chunks (
  id              BIGSERIAL PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  document_id     TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  position        INT  NOT NULL,
  chunk           TEXT NOT NULL,
  embedding       vector(256) NOT NULL,
  model           TEXT NOT NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (document_id, position)
);
CREATE INDEX IF NOT EXISTS document_chunks_org_idx ON document_chunks (organization_id);

-- Documents whose indexing failed: how often, and when it may be tried again. Removed when indexing succeeds.
CREATE TABLE IF NOT EXISTS document_index_failures (
  document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
  attempts    INT NOT NULL,
  retry_at    TIMESTAMPTZ NOT NULL
);

-- Sessions ended by signing out. Only a hash is stored, and only until the session would have expired anyway.
CREATE TABLE IF NOT EXISTS revoked_sessions (
  token_hash TEXT PRIMARY KEY,
  expires_at TIMESTAMPTZ NOT NULL,
  revoked_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Sign-in and sign-up counters and used visitor signatures (see login_guard.py). Keys are hashes, never emails or addresses.
CREATE TABLE IF NOT EXISTS login_attempts (
  key          TEXT PRIMARY KEY,
  attempts     INT NOT NULL,
  window_start TIMESTAMPTZ NOT NULL DEFAULT now(),
  locked_until TIMESTAMPTZ
);
-- Sign-ups whose email address is not confirmed yet (see routers/signup.py). They are not accounts. The link's token is
-- stored only as a hash. token_hash is NULL when the address already had an account.
CREATE TABLE IF NOT EXISTS pending_signups (
  id                TEXT PRIMARY KEY,
  email             TEXT NOT NULL,
  name              TEXT NOT NULL,
  organization_name TEXT NOT NULL,
  password_hash     TEXT NOT NULL,
  token_hash        TEXT UNIQUE,
  expires_at        TIMESTAMPTZ NOT NULL,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS pending_signups_email_idx ON pending_signups (email);
CREATE INDEX IF NOT EXISTS pending_signups_expiry_idx ON pending_signups (expires_at);

CREATE INDEX IF NOT EXISTS login_attempts_window_idx ON login_attempts (window_start);  -- finds expired rows to delete

CREATE TABLE IF NOT EXISTS audit_events (
  id              TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  actor_id        TEXT,
  action          TEXT NOT NULL,
  detail          TEXT NOT NULL,
  tone            TEXT NOT NULL DEFAULT 'info',
  template        TEXT,   -- the event with {0}, {1} in place of names that need a permission check
  refs            JSONB,  -- what those names refer to (see disclosure.py); NULL for events written before this existed
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Columns added after the first release. Checked first, so that a normal start takes no table lock.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'transfer_tasks' AND column_name = 'knowledge_item_id') THEN
    ALTER TABLE transfer_tasks ADD COLUMN knowledge_item_id TEXT;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'audit_events' AND column_name = 'refs') THEN
    ALTER TABLE audit_events ADD COLUMN template TEXT, ADD COLUMN refs JSONB;
  END IF;
  -- A deactivated person cannot sign in but keeps everything they contributed. Sessions older than sessions_valid_from are over.
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'users' AND column_name = 'sessions_valid_from') THEN
    ALTER TABLE users ADD COLUMN disabled_at TIMESTAMPTZ, ADD COLUMN sessions_valid_from TIMESTAMPTZ;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'knowledge_versions' AND column_name = 'title') THEN
    ALTER TABLE knowledge_versions ADD COLUMN title TEXT;
  END IF;
  -- Set when somebody asked this person for the interview.
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'interviews' AND column_name = 'requested_by') THEN
    ALTER TABLE interviews ADD COLUMN requested_by TEXT;
  END IF;
END $$;
CREATE INDEX IF NOT EXISTS audit_org_time_idx ON audit_events (organization_id, created_at DESC);

-- The uploaded files themselves, so that people can open the original and a failed one can be read again.
CREATE TABLE IF NOT EXISTS document_files (
  document_id     TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
  organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  content         BYTEA NOT NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Links for choosing a new password (routers/account.py). Only a keyed hash of the token is stored.
CREATE TABLE IF NOT EXISTS password_links (
  token_hash TEXT PRIMARY KEY,
  user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at TIMESTAMPTZ NOT NULL
);

-- People invited by an Admin. The account is created when they open their link and choose a password.
CREATE TABLE IF NOT EXISTS invitations (
  id              TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  email           TEXT NOT NULL,
  role            TEXT NOT NULL,
  team            TEXT NOT NULL DEFAULT 'General',
  token_hash      TEXT UNIQUE,
  invited_by      TEXT REFERENCES users(id) ON DELETE SET NULL,
  expires_at      TIMESTAMPTZ NOT NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS invitations_org_email_uq ON invitations (organization_id, email);

-- Each person's own conversation with the assistant. Permission is checked again whenever it is shown.
CREATE TABLE IF NOT EXISTS assistant_messages (
  id              TEXT PRIMARY KEY,
  organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  question        TEXT NOT NULL,
  answer          JSONB NOT NULL,
  refs            JSONB NOT NULL DEFAULT '[]'::jsonb,  -- every item and document the answer names or quotes
  feedback        TEXT CHECK (feedback IN ('helpful','not_helpful')),
  feedback_note   TEXT,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS assistant_messages_user_idx ON assistant_messages (user_id, created_at DESC);
