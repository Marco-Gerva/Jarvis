-- Honcho Database Initialization
-- Enables pgvector and pg_trgm extensions for Honcho

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- Honcho will manage its own schema via Alembic migrations
-- This file just ensures the required extensions are available
