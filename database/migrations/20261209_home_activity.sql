-- Home/activity only. Apply after the team's profile/fridge/ingredient migrations.
-- No account, fridge, inventory table, dummy data or legacy import tables are created.
BEGIN;
SELECT pg_advisory_xact_lock(786392401);
CREATE TABLE IF NOT EXISTS consumptions (
 id bigserial PRIMARY KEY, fridge_id uuid NOT NULL REFERENCES fridges(id), actor_id uuid NOT NULL REFERENCES profiles(id),
 name text NOT NULL, amount numeric(12,3) NOT NULL, unit text NOT NULL, at text NOT NULL
);
CREATE TABLE IF NOT EXISTS operations (
 user_id uuid NOT NULL REFERENCES profiles(id), key text NOT NULL, signature text NOT NULL,
 response text NOT NULL, PRIMARY KEY(user_id,key)
);
CREATE TABLE IF NOT EXISTS uploads (
 id text PRIMARY KEY, user_id uuid NOT NULL REFERENCES profiles(id), filename text NOT NULL,
 mime text NOT NULL, created_at text NOT NULL, imported integer NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS activities (
 id bigserial PRIMARY KEY, fridge_id uuid NOT NULL REFERENCES fridges(id), actor_id uuid NOT NULL REFERENCES profiles(id),
 type text NOT NULL, label text NOT NULL, detail text NOT NULL DEFAULT '', source text NOT NULL,
 occurred_at text NOT NULL, created_at text NOT NULL, metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);
-- Preserve old activity IDs, timestamps and JSON values. This runs within
-- the schema transaction; invalid JSON aborts the whole migration.
DO $activity_metadata_jsonb$
BEGIN
 IF EXISTS (
   SELECT 1 FROM pg_attribute
   WHERE attrelid='activities'::regclass AND attname='metadata'
     AND atttypid='text'::regtype AND NOT attisdropped
 ) THEN
   ALTER TABLE activities ALTER COLUMN metadata DROP DEFAULT;
   ALTER TABLE activities ALTER COLUMN metadata TYPE jsonb USING metadata::jsonb;
   ALTER TABLE activities ALTER COLUMN metadata SET DEFAULT '{}'::jsonb;
 END IF;
END
$activity_metadata_jsonb$;
CREATE TABLE IF NOT EXISTS notification_reads (
 user_id uuid NOT NULL REFERENCES profiles(id), notification_key text NOT NULL, read_at text NOT NULL,
 PRIMARY KEY(user_id,notification_key)
);
CREATE INDEX IF NOT EXISTS activity_page ON activities(fridge_id,occurred_at DESC,id DESC);
CREATE TABLE IF NOT EXISTS conversations (
 id bigserial PRIMARY KEY, user_id uuid NOT NULL REFERENCES profiles(id), fridge_id uuid NOT NULL REFERENCES fridges(id),
 title text NOT NULL, created_at text NOT NULL, updated_at text NOT NULL
);
CREATE INDEX IF NOT EXISTS conversations_owner ON conversations(user_id,fridge_id,updated_at DESC,id DESC);
CREATE TABLE IF NOT EXISTS messages (
 id bigserial PRIMARY KEY, user_id uuid NOT NULL REFERENCES profiles(id), fridge_id uuid NOT NULL REFERENCES fridges(id),
 conversation_id bigint REFERENCES conversations(id), role text NOT NULL, content text NOT NULL, created_at text NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_conversation ON messages(conversation_id,id);
CREATE TABLE IF NOT EXISTS chat_inventory_actions (
 id text PRIMARY KEY, user_id uuid NOT NULL REFERENCES profiles(id), fridge_id uuid NOT NULL REFERENCES fridges(id),
 conversation_id bigint NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
 items text NOT NULL, status text NOT NULL, result text NOT NULL, created_at text NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_requests (
 user_id uuid NOT NULL REFERENCES profiles(id), fridge_id uuid NOT NULL REFERENCES fridges(id), request_id text NOT NULL,
 signature text NOT NULL, conversation_id bigint NOT NULL, assistant_message_id bigint NOT NULL, result text,
 PRIMARY KEY(user_id,fridge_id,request_id)
);
CREATE TABLE IF NOT EXISTS receipt_items (
 id bigserial PRIMARY KEY, fridge_id uuid NOT NULL REFERENCES fridges(id), actor_id uuid NOT NULL REFERENCES profiles(id),
 upload_id text REFERENCES uploads(id), inventory_id uuid REFERENCES fridge_ingredients(id) ON DELETE SET NULL,
 name text NOT NULL, amount numeric(12,3) NOT NULL, unit text NOT NULL, total bigint, created_at text NOT NULL
);

DO $views$ BEGIN
 IF to_regclass('users') IS NULL THEN
   EXECUTE 'CREATE VIEW users AS SELECT * FROM profiles';
 END IF;
 IF to_regclass('inventory') IS NULL THEN
   EXECUTE 'CREATE VIEW inventory AS SELECT id,fridge_id,ingredient_name AS name,quantity AS amount,unit,category,expiry,created_at,display_name,notes,is_available,created_by,updated_by,updated_at FROM fridge_ingredients WHERE is_available=true WITH LOCAL CHECK OPTION';
 END IF;
END $views$;

COMMIT;
