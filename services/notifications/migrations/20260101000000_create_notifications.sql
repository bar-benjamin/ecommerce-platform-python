-- migrate:up
CREATE TABLE notifications (
    id         uuid PRIMARY KEY DEFAULT uuidv7(),
    -- Doubles as the inbox: one row per message, however often it is delivered.
    message_id uuid NOT NULL UNIQUE,
    order_id   uuid NOT NULL,
    user_id    uuid NOT NULL,
    recipient  text NOT NULL,
    subject    text NOT NULL,
    body       text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    sent_at    timestamptz
);

CREATE INDEX notifications_by_user ON notifications (user_id, id DESC);

-- migrate:down
DROP TABLE notifications;
