-- Runs once on first container start (docker-entrypoint-initdb.d).
-- The applications create their own tables at startup; this file only
-- splits the two logical databases on the shared postgres instance.
CREATE DATABASE vietful;