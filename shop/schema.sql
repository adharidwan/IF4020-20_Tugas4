CREATE TABLE IF NOT EXISTS accounts (
    user_id TEXT PRIMARY KEY,
    params BLOB NOT NULL,
    public_key BLOB NOT NULL,
    relin_keys BLOB NOT NULL,
    balance BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS topups (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES accounts(user_id),
    amount BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS purchases (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES accounts(user_id),
    quantity BLOB NOT NULL,
    metadata BLOB NOT NULL,
    total BLOB NOT NULL
);

CREATE INDEX IF NOT EXISTS purchases_by_user ON purchases(user_id, id);
