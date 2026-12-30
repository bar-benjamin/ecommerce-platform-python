-- migrate:up
CREATE TABLE cart_items (
    user_id          uuid NOT NULL,
    product_id       text NOT NULL,
    name             text NOT NULL,
    unit_price_cents bigint NOT NULL CHECK (unit_price_cents >= 0),
    currency         char(3) NOT NULL,
    quantity         integer NOT NULL CHECK (quantity > 0),
    added_at         timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, product_id)
);

CREATE TABLE orders (
    id              uuid PRIMARY KEY DEFAULT uuidv7(),
    user_id         uuid NOT NULL,
    email           text NOT NULL,
    idempotency_key uuid NOT NULL,
    status          text NOT NULL CHECK (
        status IN ('PENDING', 'AWAITING_PAYMENT', 'PAID', 'REJECTED', 'CANCELLING', 'CANCELLED')
    ),
    status_reason   text,
    total_cents     bigint NOT NULL CHECK (total_cents >= 0),
    currency        char(3) NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    -- The safety net behind the lock in checkout: a repeated request can't create two orders.
    UNIQUE (user_id, idempotency_key)
);

CREATE INDEX orders_by_user ON orders (user_id, id DESC);

CREATE TABLE order_lines (
    order_id         uuid NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
    product_id       text NOT NULL,
    name             text NOT NULL,
    unit_price_cents bigint NOT NULL CHECK (unit_price_cents >= 0),
    currency         char(3) NOT NULL,
    quantity         integer NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (order_id, product_id)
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
DROP TABLE order_lines;
DROP TABLE orders;
DROP TABLE cart_items;
