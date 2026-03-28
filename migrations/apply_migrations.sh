#!/bin/bash
# Apply performance optimization migrations
# This script runs the migration SQL file inside the docker container

set -e

echo "🚀 Applying SupoClip performance optimization migrations..."

# Check if running in Docker
if [ -f /.dockerenv ]; then
    # Running inside container
    psql -U supoclip -d supoclip -f /docker-entrypoint-initdb.d/migrations/001_add_performance_indexes.sql
else
    # Running on host machine - use docker exec
    docker-compose exec -T postgres psql -U supoclip -d supoclip -f /docker-entrypoint-initdb.d/migrations/001_add_performance_indexes.sql
fi

echo "✅ Performance indexes applied successfully!"
echo ""
echo "📊 Verifying indexes..."

# Show created indexes
if [ -f /.dockerenv ]; then
    psql -U supoclip -d supoclip <<EOF
SELECT
    tablename,
    indexname,
    pg_size_pretty(pg_relation_size(indexrelid)) as index_size
FROM pg_stat_user_indexes
WHERE schemaname = 'public'
    AND indexname LIKE 'idx_%'
ORDER BY tablename, indexname;
EOF
else
    docker-compose exec -T postgres psql -U supoclip -d supoclip <<EOF
SELECT
    tablename,
    indexname,
    pg_size_pretty(pg_relation_size(indexrelid)) as index_size
FROM pg_stat_user_indexes
WHERE schemaname = 'public'
    AND indexname LIKE 'idx_%'
ORDER BY tablename, indexname;
EOF
fi

echo ""
echo "✨ Migration complete! Your database is now optimized for better performance."
