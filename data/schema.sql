-- Schema export for autopay-recovery-agent stored database (app.db)
-- Generated for graphify semantic & structural indexing

CREATE TABLE customers (
    customer_id VARCHAR NOT NULL PRIMARY KEY,
    name VARCHAR NOT NULL,
    phone VARCHAR,
    amount_paise INTEGER NOT NULL,
    currency VARCHAR NOT NULL,
    failure_reason VARCHAR NOT NULL,
    retry_count INTEGER NOT NULL,
    status VARCHAR NOT NULL,
    subscription VARCHAR,
    card_last4 VARCHAR,
    simulated_outcome VARCHAR NOT NULL,
    due_date VARCHAR,
    notes TEXT,
    last_call_at VARCHAR,
    recovery_link TEXT,
    scheduled_at VARCHAR,
    current_state VARCHAR NOT NULL
);

CREATE TABLE calls (
    call_id VARCHAR NOT NULL PRIMARY KEY,
    customer_id VARCHAR NOT NULL,
    mode VARCHAR NOT NULL,
    state VARCHAR NOT NULL,
    identity_verified BOOLEAN NOT NULL,
    locked BOOLEAN NOT NULL,
    answered BOOLEAN NOT NULL,
    outcome VARCHAR,
    follow_up_required BOOLEAN NOT NULL,
    created_at VARCHAR NOT NULL,
    finalized_at VARCHAR,
    identity_attempts INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY(customer_id) REFERENCES customers (customer_id)
);

CREATE TABLE call_events (
    id VARCHAR NOT NULL PRIMARY KEY,
    call_id VARCHAR NOT NULL,
    event_type VARCHAR NOT NULL,
    payload TEXT NOT NULL,
    latency_ms INTEGER,
    created_at VARCHAR NOT NULL,
    FOREIGN KEY(call_id) REFERENCES calls (call_id)
);

CREATE TABLE payments (
    id VARCHAR NOT NULL PRIMARY KEY,
    customer_id VARCHAR NOT NULL,
    amount_paise INTEGER NOT NULL,
    status VARCHAR NOT NULL,
    transaction_id VARCHAR,
    created_at VARCHAR NOT NULL,
    FOREIGN KEY(customer_id) REFERENCES customers (customer_id)
);
