#!/bin/sh
set -eu
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
DEST="/backups/${STAMP}"
mkdir -p "${DEST}/minio"
echo "Dumping Postgres to ${DEST}/postgres.sql"
PGPASSWORD="${POSTGRES_PASSWORD}" pg_dump \
  -h postgres -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" \
  --no-owner --no-acl > "${DEST}/postgres.sql"
echo "Mirroring MinIO bucket ${MINIO_BUCKET}"
mc alias set local "http://minio:9000" "${MINIO_ROOT_USER}" "${MINIO_ROOT_PASSWORD}" >/dev/null
mc mb --ignore-existing "local/${MINIO_BUCKET}" >/dev/null
mc mirror "local/${MINIO_BUCKET}" "${DEST}/minio"
echo "Backup written to ${DEST}"
ls -la "${DEST}"
