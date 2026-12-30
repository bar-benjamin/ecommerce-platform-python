# E-commerce platform in Python

Five services that sell products together and stay correct when parts of the system fail. An order survives crashes, broker outages and repeated messages without overselling or charging twice.

**Python 3.13, FastAPI, PostgreSQL, MongoDB, RabbitMQ, Redis, Traefik, Docker Compose**

The architecture and design decisions are mine. The code was written with AI assistance.

## Architecture

```mermaid
flowchart TB
    client([Shopper]) --> traefik[Traefik<br/>routing and rate limits]
    traefik --> identity[Identity<br/>users and tokens]
    traefik --> ordering[Ordering<br/>carts, orders, checkout saga]
    traefik --> catalog[Catalog<br/>products and stock]
    traefik --> payments[Payments]
    traefik --> notifications[Notifications]

    ordering -- price lookup --> catalog
    ordering <--> rabbit{{RabbitMQ}}
    catalog <--> rabbit
    payments <--> rabbit
    rabbit --> notifications

    identity --- pg1[(PostgreSQL)]
    ordering --- pg2[(PostgreSQL)]
    payments --- pg3[(PostgreSQL)]
    notifications --- pg4[(PostgreSQL)]
    catalog --- mongo[(MongoDB)]
    catalog --- redis[(Redis)]
    traefik --- redis
```

Each service owns its data and no service reads another one's database.

## How checkout works

```mermaid
sequenceDiagram
    actor S as Shopper
    participant O as Ordering
    participant C as Catalog
    participant P as Payments
    S->>O: POST /orders with an idempotency key
    Note over O: One transaction: save the order,<br/>empty the cart, add DeductStock to the outbox
    O-->>S: 202, PENDING
    O->>C: DeductStock
    C->>O: StockDeducted, or StockRejected
    O->>P: ChargePayment
    P->>O: PaymentSucceeded
    Note over O: PAID
    opt Shopper cancels a paid order
        O->>P: RefundPayment
        P->>O: PaymentRefunded
        O->>C: RestoreStock
    end
```

The whole flow is one state machine in [`saga.py`](services/ordering/ordering/saga.py).

| Problem | Solution | Code |
| --- | --- | --- |
| Crash between saving an order and publishing its message | Transactional outbox and a relay using `FOR UPDATE SKIP LOCKED` | [`outbox.py`](libs/shop_common/shop_common/messaging/outbox.py) |
| The same message arrives twice | Every consumer records message ids in the transaction that does the work | [`saga_handlers.py`](services/ordering/ordering/saga_handlers.py) |
| Two buyers want the last item | One conditional update inside a MongoDB transaction | [`stock_handlers.py`](services/catalog/catalog/stock_handlers.py) |
| The shopper clicks twice | Idempotency key with a unique constraint | [`service.py`](services/ordering/ordering/service.py) |
| A message keeps failing | Five retries with growing delays, then a dead-letter queue and a [replay script](scripts/replay_dead_letters.py) | [`broker.py`](libs/shop_common/shop_common/messaging/broker.py) |
| Crash after the provider took the money | The charge is repeated with the same provider idempotency key | [`payments/service.py`](services/payments/payments/service.py) |
| A stolen refresh token | Tokens work once, and reuse ends the whole session | [`identity/service.py`](services/identity/identity/service.py) |

## Run it

You need Docker and [uv](https://docs.astral.sh/uv/).

```sh
make setup   # creates .env and a token signing key
make up      # http://localhost:8080
make test    # runs against the live stack
```

The first admin's email and password are in `.env`. RabbitMQ's dashboard is at http://localhost:15672, user `shop`.

| Endpoint | Who | What |
| --- | --- | --- |
| `POST /api/v1/auth/register`, `/login`, `/refresh`, `/logout` | Anyone | Accounts and tokens |
| `GET /api/v1/products`, `/{id}`, `/{id}/stock` | Anyone | Search and read products |
| `POST`, `PATCH`, `DELETE /api/v1/products` | Admin | Manage products |
| `POST /api/v1/products/{id}/stock-adjustments` | Admin | Add or remove stock |
| `GET /api/v1/cart`, `PUT` and `DELETE /cart/items/{product_id}` | Shopper | Cart |
| `POST /api/v1/orders` with `Idempotency-Key: <uuid>` | Shopper | Check out |
| `GET /api/v1/orders`, `/{id}` and `POST /{id}/cancel` | Shopper | Own orders |
| `GET /api/v1/payments/{order_id}`, `GET /api/v1/notifications` | Shopper | Own payments and emails |

## Code layout

```
libs/shop_common/      messaging, token checks, errors, logging. No business rules.
services/<name>/
  <name>/routes.py       HTTP in and out
  <name>/service.py      use cases and transactions
  <name>/repository.py   SQL or MongoDB queries
  <name>/main.py         wires the parts together
  migrations/            plain SQL, applied by dbmate
deploy/                gateway routes and database setup
tests/                 checkout, duplicate messages and access control
```

## Decisions and known limits

- **Stock is deducted when the order is placed.** Unpaid orders are not cancelled automatically, so an order whose payment message ends in the dead-letter queue keeps its stock until someone replays it.
- **Payments are fake and always succeed.** A real provider would implement [`PaymentProvider`](services/payments/payments/provider.py), and the saga would need a path for declined cards.
- **An email can be sent twice** if a service dies right after sending it. Sending and recording can't be one atomic step.
- **A cached product can be stale for up to 60 seconds** in a rare race. Checkout compares the price in the database, so nobody pays an outdated price.
- **Relays and consumers run inside each API process.** That keeps local setup small. Under real load they would be separate deployments, because they scale differently.
- **Local only.** MongoDB and Redis have no password and are reachable only inside the Compose network.
