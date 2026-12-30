-- migrate:up
CREATE TABLE payments (
    id                 uuid PRIMARY KEY DEFAULT uuidv7(),
    order_id           uuid NOT NULL UNIQUE,
    user_id            uuid NOT NULL,
    status             text NOT NULL CHECK (status IN ('PENDING', 'SUCCEEDED', 'REFUNDED')),
    amount_cents       bigint NOT NULL CHECK (amount_cents >= 0),
    currency           char(3) NOT NULL,
    provider_reference text,
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE outbox (
    id             uuid PRIMARY KEY,
    type           text NOT NULL,
    body           text NOT NULL,
    correlation_id text NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT clock_timestamp(),
    published_at   timestamptz
);

-- Only waiting rows are indexed, so the relay stays fast however long the history gets.
CREATE INDEX outbox_waiting ON outbox (created_at) WHERE published_at IS NULL;

CREATE TABLE inbox (
    message_id   uuid PRIMARY KEY,
    processed_at timestamptz NOT NULL DEFAULT now()
);

-- migrate:down
DROP TABLE inbox;
DROP TABLE outbox;
DROP TABLE payments;
