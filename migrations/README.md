# Database Migrations

This directory contains SQL migration scripts for SupoClip database schema updates.

## Running Migrations

### Docker (Recommended)

```bash
# Apply performance indexes migration
docker-compose exec postgres psql -U supoclip -d supoclip -f /docker-entrypoint-initdb.d/001_add_performance_indexes.sql
```

### Local PostgreSQL

```bash
# Set your database connection
export DATABASE_URL="postgresql://supoclip:supoclip_password@localhost:5432/supoclip"

# Run migration
psql $DATABASE_URL -f migrations/001_add_performance_indexes.sql
```

### Python Script

```bash
cd backend
python -c "
import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from pathlib import Path

async def run_migration():
    engine = create_async_engine('postgresql+asyncpg://supoclip:supoclip_password@localhost:5432/supoclip')
    async with engine.begin() as conn:
        migration = Path('migrations/001_add_performance_indexes.sql').read_text()
        await conn.execute(text(migration))
        print('✅ Migration completed successfully!')
    await engine.dispose()

asyncio.run(run_migration())
"
```

## Available Migrations

| File                              | Description                                   | Impact                                             |
| --------------------------------- | --------------------------------------------- | -------------------------------------------------- |
| `001_add_performance_indexes.sql` | Adds composite indexes for query optimization | +50-100% query speed on task lists, clip retrieval |

## Verification

After running migrations, verify indexes were created:

```sql
-- List all indexes on tasks table
SELECT indexname, indexdef
FROM pg_indexes
WHERE tablename = 'tasks'
ORDER BY indexname;

-- Check index sizes
SELECT
    indexname,
    pg_size_pretty(pg_relation_size(indexrelid)) as size
FROM pg_stat_user_indexes
WHERE schemaname = 'public'
AND tablename IN ('tasks', 'generated_clips', 'processing_cache')
ORDER BY pg_relation_size(indexrelid) DESC;
```

## Performance Impact

Expected query speed improvements:

- **GET /tasks/** (user task list): 2-10x faster
- **GET /tasks/{id}** (with clips): 5-20x faster
- **Worker task selection**: 3-5x faster
- **Cache lookups**: 10-50x faster
- **Analytics queries**: 5-15x faster

**Note:** Impact scales with data size. Larger datasets see bigger improvements.
