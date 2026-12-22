-- The login the AI service uses in local development and tests. It has only what medbill_ai may do.
-- Hosted databases get their own login with a random password.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'medbill_ai_local') THEN
        CREATE ROLE medbill_ai_local LOGIN PASSWORD 'local-ai-password-not-for-production' IN ROLE medbill_ai;
    END IF;
END
$$;
