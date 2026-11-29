-- Read-only login for litellm-lens.
--
-- It can SELECT LiteLLM's two daily spend tables and only the ID and display-name
-- columns of the user, team and key tables. It cannot read prompts, responses,
-- password hashes, key metadata or the raw request log.
--
-- Run it in psql, connected to the LiteLLM database, one part at a time. Who runs
-- each part:
--   * Part A1: a role that can create roles (CREATEROLE), e.g. your admin user.
--   * Part A2: the owner of the database and of the schema, or a superuser.
--     GRANT CONNECT and GRANT USAGE need the owner; CREATEROLE is not enough.
--   * Part B:  the owner of the LiteLLM tables (usually the user LiteLLM connects
--     as), or a superuser.
--   * Part C:  litellm_lens_ro itself.
-- On many setups the LiteLLM user owns the database, the schema and the tables.
-- Replace the database name placeholder first. If the tables are not in the
-- public schema, replace public throughout.

------------------------------------------------------------------------------
-- Part A1: the login role (as a role with CREATEROLE)
------------------------------------------------------------------------------
CREATE ROLE litellm_lens_ro LOGIN CONNECTION LIMIT 5;
ALTER ROLE litellm_lens_ro SET default_transaction_read_only = on;
ALTER ROLE litellm_lens_ro SET statement_timeout = '30s';

-- Then set the password with psql's \password command. It prompts for it and sends
-- it hashed, so it is not kept in your shell history, psql history or server log:
--   \password litellm_lens_ro

------------------------------------------------------------------------------
-- Part A2: connect and schema access (as the database and schema owner)
------------------------------------------------------------------------------
GRANT CONNECT ON DATABASE "<litellm database>" TO litellm_lens_ro;
GRANT USAGE ON SCHEMA public TO litellm_lens_ro;

------------------------------------------------------------------------------
-- Part B: the grants (as the table owner)
------------------------------------------------------------------------------
GRANT SELECT ON public."LiteLLM_DailyUserSpend" TO litellm_lens_ro;
GRANT SELECT ON public."LiteLLM_DailyTeamSpend" TO litellm_lens_ro;
GRANT SELECT (user_id, user_email) ON public."LiteLLM_UserTable"         TO litellm_lens_ro;
GRANT SELECT (team_id, team_alias) ON public."LiteLLM_TeamTable"         TO litellm_lens_ro;
GRANT SELECT (token, key_alias)    ON public."LiteLLM_VerificationToken" TO litellm_lens_ro;

------------------------------------------------------------------------------
-- Part C: check, connected AS litellm_lens_ro. Expected: t, t, t, f, f, f
------------------------------------------------------------------------------
SELECT has_table_privilege('public."LiteLLM_DailyUserSpend"', 'SELECT')                 AS daily_user,
       has_table_privilege('public."LiteLLM_DailyTeamSpend"', 'SELECT')                 AS daily_team,
       has_column_privilege('public."LiteLLM_UserTable"', 'user_email', 'SELECT')       AS user_email,
       has_column_privilege('public."LiteLLM_UserTable"', 'password', 'SELECT')         AS user_password,
       has_column_privilege('public."LiteLLM_VerificationToken"', 'metadata', 'SELECT') AS key_metadata,
       has_table_privilege('public."LiteLLM_SpendLogs"', 'SELECT')                      AS raw_logs;

-- Or check from an admin session by naming the role:
--   SELECT has_table_privilege('litellm_lens_ro', 'public."LiteLLM_SpendLogs"', 'SELECT');

------------------------------------------------------------------------------
-- Rotate the password (as a role with CREATEROLE, in psql)
------------------------------------------------------------------------------
--   \password litellm_lens_ro

------------------------------------------------------------------------------
-- Remove everything
------------------------------------------------------------------------------
-- REVOKE SELECT ON public."LiteLLM_DailyUserSpend", public."LiteLLM_DailyTeamSpend" FROM litellm_lens_ro;
-- REVOKE SELECT (user_id, user_email) ON public."LiteLLM_UserTable" FROM litellm_lens_ro;
-- REVOKE SELECT (team_id, team_alias) ON public."LiteLLM_TeamTable" FROM litellm_lens_ro;
-- REVOKE SELECT (token, key_alias) ON public."LiteLLM_VerificationToken" FROM litellm_lens_ro;
-- REVOKE USAGE ON SCHEMA public FROM litellm_lens_ro;
-- REVOKE CONNECT ON DATABASE "<litellm database>" FROM litellm_lens_ro;
-- DROP ROLE litellm_lens_ro;
