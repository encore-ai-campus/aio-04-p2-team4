CREATE TABLE IF NOT EXISTS account_users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_digest TEXT NOT NULL,
    email_verified INTEGER NOT NULL DEFAULT 0 CHECK (email_verified IN (0, 1)),
    birth TEXT,
    constitution TEXT,
    height REAL,
    weight REAL,
    diet TEXT NOT NULL DEFAULT '일반 식단',
    allergy TEXT,
    allergy_status TEXT CHECK (allergy_status IN ('yes', 'no')),
    excluded_ingredients TEXT,
    shared INTEGER NOT NULL DEFAULT 0 CHECK (shared IN (0, 1))
);

CREATE TABLE IF NOT EXISTS account_sessions (
    digest TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES account_users(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS refrigerator_invitations (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES account_users(id) ON DELETE CASCADE,
    recipient_id INTEGER NOT NULL REFERENCES account_users(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('pending', 'accepted', 'declined', 'cancelled')),
    CHECK (owner_id <> recipient_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS refrigerator_active_invitation
    ON refrigerator_invitations (owner_id, recipient_id)
    WHERE status IN ('pending', 'accepted');

CREATE TABLE IF NOT EXISTS cooking_consumptions (
    user_id INTEGER NOT NULL REFERENCES account_users(id) ON DELETE CASCADE,
    completion_id TEXT NOT NULL,
    ingredient TEXT NOT NULL,
    unit TEXT NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0),
    consumed_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, completion_id, ingredient, unit)
);

CREATE INDEX IF NOT EXISTS cooking_consumptions_by_user_and_time
    ON cooking_consumptions (user_id, consumed_at);

CREATE TABLE IF NOT EXISTS account_password_resets (
    user_id INTEGER PRIMARY KEY REFERENCES account_users(id) ON DELETE CASCADE,
    digest TEXT NOT NULL UNIQUE,
    expires_at INTEGER NOT NULL,
    requested_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS account_email_confirmations (
    user_id INTEGER PRIMARY KEY REFERENCES account_users(id) ON DELETE CASCADE,
    digest TEXT NOT NULL UNIQUE,
    expires_at INTEGER NOT NULL
);

CREATE TRIGGER IF NOT EXISTS aimeal_unique_nickname_insert
BEFORE INSERT ON account_users
WHEN EXISTS (
    SELECT 1 FROM account_users AS existing
    WHERE aimeal_nickname_key(existing.name) = aimeal_nickname_key(NEW.name)
)
BEGIN
    SELECT RAISE(ABORT, 'aimeal_nickname_in_use');
END;

CREATE TRIGGER IF NOT EXISTS aimeal_unique_nickname_update
BEFORE UPDATE OF name ON account_users
WHEN aimeal_nickname_key(OLD.name) <> aimeal_nickname_key(NEW.name)
 AND EXISTS (
    SELECT 1 FROM account_users AS existing
    WHERE existing.id <> OLD.id AND aimeal_nickname_key(existing.name) = aimeal_nickname_key(NEW.name)
)
BEGIN
    SELECT RAISE(ABORT, 'aimeal_nickname_in_use');
END;
