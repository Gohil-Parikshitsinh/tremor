# No official image ships both pgvector and PostGIS (see docs/DECISIONS.md P0-002).
# This environment's network policy also blocks apt.postgresql.org and
# deb.debian.org, so we cannot `apt-get install` pgvector into the postgis image
# the way a normal build would. Instead we copy pgvector's compiled extension
# (a pure-C .so linking only libc, confirmed with ldd) out of the official
# pgvector/pgvector image into postgis/postgis, both of which run Postgres 16.
FROM pgvector/pgvector:pg16-bookworm AS pgvector_src

FROM postgis/postgis:16-3.4

COPY --from=pgvector_src /usr/lib/postgresql/16/lib/vector.so /usr/lib/postgresql/16/lib/vector.so
COPY --from=pgvector_src /usr/share/postgresql/16/extension/vector* /usr/share/postgresql/16/extension/

COPY init.sql /docker-entrypoint-initdb.d/01-init.sql
