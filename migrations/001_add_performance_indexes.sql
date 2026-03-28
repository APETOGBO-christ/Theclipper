-- Performance optimization migration
-- Adds composite indexes for frequently used query patterns
-- Run this migration after init.sql

-- ============================================================================
-- COMPOSITE INDEXES FOR TASKS TABLE
-- ============================================================================

-- Most common query: Get user tasks filtered by status, ordered by creation date
-- Speeds up: GET /tasks/?status=processing
CREATE INDEX IF NOT EXISTS idx_tasks_user_status_created
ON tasks(user_id, status, created_at DESC);

-- Query for active/processing tasks only (partial index for efficiency)
-- Speeds up: Worker queue monitoring, dashboard active tasks
CREATE INDEX IF NOT EXISTS idx_tasks_active_processing
ON tasks(user_id, created_at DESC)
WHERE status IN ('queued', 'processing');

-- Query for completed tasks with completion time
-- Speeds up: Task history, analytics
CREATE INDEX IF NOT EXISTS idx_tasks_completed
ON tasks(user_id, completed_at DESC NULLS LAST)
WHERE status = 'completed';

-- Query by processing mode and status for queue management
-- Speeds up: Worker task selection by mode
CREATE INDEX IF NOT EXISTS idx_tasks_mode_status_created
ON tasks(processing_mode, status, created_at ASC)
WHERE status IN ('queued', 'processing');

-- ============================================================================
-- COMPOSITE INDEXES FOR GENERATED_CLIPS TABLE
-- ============================================================================

-- Most common query: Get all clips for a task, ordered by clip_order
-- Speeds up: GET /tasks/{id} with clips
CREATE INDEX IF NOT EXISTS idx_clips_task_order
ON generated_clips(task_id, clip_order ASC);

-- Query clips by task with virality score filtering
-- Speeds up: GET /tasks/{id}/clips?min_score=75
CREATE INDEX IF NOT EXISTS idx_clips_task_virality
ON generated_clips(task_id, virality_score DESC NULLS LAST);

-- ============================================================================
-- COMPOSITE INDEXES FOR PROCESSING_CACHE TABLE
-- ============================================================================

-- Cache lookup with freshness check
-- Speeds up: Cache hit detection
CREATE INDEX IF NOT EXISTS idx_cache_lookup_freshness
ON processing_cache(cache_key, updated_at DESC);

-- Query by source URL and type for cache reuse
-- Speeds up: Duplicate video detection
CREATE INDEX IF NOT EXISTS idx_cache_source_type
ON processing_cache(source_url, source_type, updated_at DESC);

-- ============================================================================
-- COVERING INDEXES (include commonly selected columns)
-- ============================================================================

-- Cover task list queries without table lookup
-- PostgreSQL 11+ supports INCLUDE for non-key columns
DO $$
BEGIN
    IF (SELECT current_setting('server_version_num')::int >= 110000) THEN
        -- Covering index for task list (includes status, progress without table access)
        EXECUTE 'CREATE INDEX IF NOT EXISTS idx_tasks_list_covering
                 ON tasks(user_id, created_at DESC)
                 INCLUDE (status, progress, progress_message, processing_mode)';
    END IF;
END
$$;

-- ============================================================================
-- EXPRESSION INDEXES FOR COMPUTED QUERIES
-- ============================================================================

-- Index on timestamp date for daily analytics
CREATE INDEX IF NOT EXISTS idx_tasks_created_date
ON tasks(DATE(created_at));

-- Index for error tracking
CREATE INDEX IF NOT EXISTS idx_tasks_errors
ON tasks(error_code, created_at DESC)
WHERE error_code IS NOT NULL;

-- ============================================================================
-- VACUUM AND ANALYZE
-- ============================================================================

-- Update statistics for query planner
ANALYZE tasks;
ANALYZE generated_clips;
ANALYZE processing_cache;
ANALYZE sources;

-- Show index sizes for monitoring
SELECT
    schemaname,
    tablename,
    indexname,
    pg_size_pretty(pg_relation_size(indexrelid)) as index_size
FROM pg_stat_user_indexes
WHERE schemaname = 'public'
ORDER BY pg_relation_size(indexrelid) DESC;
