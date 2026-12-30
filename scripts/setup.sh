#!/bin/sh
# Creates local secrets. Running it again keeps the ones you already have.
set -eu
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
  umask 077
  cat > .env <<EOF
POSTGRES_PASSWORD=$(openssl rand -hex 24)
SERVICE_DB_PASSWORD=$(openssl rand -hex 24)
RABBITMQ_PASSWORD=$(openssl rand -hex 24)
FIRST_ADMIN_EMAIL=admin@example.com
FIRST_ADMIN_PASSWORD=$(openssl rand -hex 12)
EOF
  echo "Created .env"
fi

if [ ! -f .secrets/jwt_private_key.pem ]; then
  mkdir -p .secrets
  chmod 700 .secrets
  openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out .secrets/jwt_private_key.pem 2>/dev/null
  # The container runs as another user and must be able to read it. The folder stays private.
  chmod 644 .secrets/jwt_private_key.pem
  echo "Created the token signing key"
fi
