-- TopperGrade — PostgreSQL initialization script
-- Runs once on first container start (docker-entrypoint-initdb.d)

-- ── Extensions ────────────────────────────────────────────────────────────────
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";       -- gen_random_uuid() fallback
CREATE EXTENSION IF NOT EXISTS "pgcrypto";        -- gen_random_bytes() for tokens
CREATE EXTENSION IF NOT EXISTS "pg_trgm";         -- trigram indexes for ILIKE search
CREATE EXTENSION IF NOT EXISTS "unaccent";        -- accent-insensitive search

-- ── Performance indexes (created after Alembic migrations run) ───────────────
-- These are advisory — Alembic migrations will create table-level indexes.
-- Add any extra composite / partial indexes here that Alembic won't generate.

-- Fast user lookup by email (case-insensitive)
-- CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS ix_users_email_lower
--     ON users (lower(email));

-- Full-text search on user names for admin search
-- CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_users_name_trgm
--     ON users USING gin (name gin_trgm_ops);

-- ── Connection limit per role ─────────────────────────────────────────────────
-- ALTER ROLE toppergrade CONNECTION LIMIT 150;

COMMENT ON DATABASE toppergrade IS 'TopperGrade AI Answer Sheet Grading Platform';
