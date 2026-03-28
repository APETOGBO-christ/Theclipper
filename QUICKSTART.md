# SupoClip Quick Start Guide

Run SupoClip with Docker in just one command!

## Prerequisites

1. **Docker Desktop** installed and running
2. **API Keys** (get these from the providers):
   - At least one AI provider:
     - [OpenAI API Key](https://platform.openai.com/api-keys) (recommended)
     - [Google AI API Key](https://makersuite.google.com/app/apikey)
     - [Anthropic API Key](https://console.anthropic.com/)
     - [Ollama](https://ollama.com/) (local/self-hosted, no API key required for local)

## Quick Start (Single Command)

```bash
./start.sh
```

That's it! The script will:

- Check prerequisites
- Build Docker images
- Start all services
- Show you where to access the app

## First Time Setup

### 1. Configure Environment Variables

Edit the `.env` file in the project root and add your API keys:

```bash
# Choose one AI provider for clip selection
OPENAI_API_KEY=your_openai_key_here

# Configure which AI model to use
LLM=openai:gpt-4

# OR use Ollama locally
# LLM=ollama:llama3.2:3b
# OLLAMA_BASE_URL=http://ollama:11434/v1
# OLLAMA_MODEL=llama3.2:3b

# Optional: Resend for waitlist + subscription lifecycle emails
# Required if you want hosted billing emails when SELF_HOST=false
# RESEND_API_KEY=your_resend_api_key_here
# RESEND_FROM_EMAIL="SupoClip <onboarding@your-domain.com>"
```

### 2. Start SupoClip

```bash
./start.sh
```

### 3. Access the Application

- **Frontend**: http://localhost:3000
- **Backend API**: http://localhost:8000
- **API Documentation**: http://localhost:8000/docs

## Manual Docker Commands

If you prefer to use Docker commands directly:

```bash
# Start all services
docker-compose up -d --build

# View logs
docker-compose logs -f

# Stop all services
docker-compose down

# Rebuild after code changes
docker-compose up -d --build
```

## Environment Configuration

### Required Variables

| Variable              | Description                  | Where to Get                                   |
| --------------------- | ---------------------------- | ---------------------------------------------- |
| `LLM`                 | AI model identifier          | e.g., `openai:gpt-5.2` or `ollama:llama3.2:3b` |

### Optional Variables

| Variable             | Default                            | Description                                                             |
| -------------------- | ---------------------------------- | ----------------------------------------------------------------------- |
| `WHISPER_MODEL_SIZE` | `medium`                           | Whisper model size (tiny/base/small/medium/large)                       |
| `BETTER_AUTH_SECRET` | dev secret                         | Auth secret (change in production!)                                     |
| `GOOGLE_API_KEY`     | -                                  | For Google Gemini models                                                |
| `ANTHROPIC_API_KEY`  | -                                  | For Claude models                                                       |
| `OLLAMA_BASE_URL`    | `http://ollama:11434/v1`           | Docker-safe Ollama endpoint; use `http://localhost:11434/v1` outside Docker |
| `OLLAMA_MODEL`       | `llama3.2:3b`                      | Model to pull or keep aligned with `LLM=ollama:*`                        |
| `OLLAMA_API_KEY`     | -                                  | Optional, required for Ollama Cloud                                     |
| `RESEND_API_KEY`     | -                                  | Optional in self-host mode, required for hosted billing/waitlist emails |
| `RESEND_FROM_EMAIL`  | `SupoClip <onboarding@resend.dev>` | Verified sender for backend subscription emails                         |

### Hosted Billing Email Setup

If you enable hosted monetization with `SELF_HOST=false`, set these as well:

| Variable                | Description                                                   |
| ----------------------- | ------------------------------------------------------------- |
| `BACKEND_AUTH_SECRET`   | Shared secret used by frontend API routes to call the backend |
| `STRIPE_SECRET_KEY`     | Stripe server-side API key                                    |
| `STRIPE_WEBHOOK_SECRET` | Stripe webhook signing secret                                 |
| `STRIPE_PRICE_ID`       | Stripe price ID for the Pro subscription                      |
| `RESEND_API_KEY`        | Resend API key used to send subscription emails               |
| `RESEND_FROM_EMAIL`     | Verified sender address used for subscription emails          |

The billing flow sends:

- A thank-you email after `checkout.session.completed`
- A cancellation email after `customer.subscription.deleted`

## Supported AI Models

### OpenAI (Recommended)

```bash
LLM=openai:gpt-4
LLM=openai:gpt-4-turbo
LLM=openai:gpt-3.5-turbo
```

### Anthropic

```bash
LLM=anthropic:claude-3-5-sonnet-20241022
LLM=anthropic:claude-3-opus
LLM=anthropic:claude-3-haiku
```

### Google

```bash
LLM=google-gla:gemini-3-flash-preview
LLM=google-gla:gemini-3-pro-preview
```

### Ollama

```bash
LLM=ollama:llama3.2:3b
OLLAMA_BASE_URL=http://ollama:11434/v1
OLLAMA_MODEL=llama3.2:3b
```

## Troubleshooting

### Services not starting?

1. **Check Docker is running**:

   ```bash
   docker info
   ```

2. **View service logs**:

   ```bash
   docker-compose logs -f
   ```

3. **Check service health**:
   ```bash
   docker-compose ps
   ```

### API Keys not working?

1. Verify keys are set in `.env` file
2. Ensure no extra spaces around the `=` sign
3. Restart services after changing `.env`:
   ```bash
   docker-compose down
   docker-compose up -d
   ```

### Database issues?

Reset the database:

```bash
docker-compose down -v  # WARNING: This deletes all data!
docker-compose up -d
```

## Architecture

SupoClip runs 4 Docker containers:

1. **Frontend** (Next.js 15) - Port 3000
2. **Backend** (FastAPI + Python) - Port 8000
3. **PostgreSQL** - Port 5432
4. **Redis** - Port 6379

All services are connected via a Docker network and start automatically with proper health checks.

## What Happens When You Run `./start.sh`?

1. Checks if `.env` file exists with required API keys
2. Verifies Docker is running
3. Builds Docker images (first time: ~5-10 minutes)
4. Starts PostgreSQL and waits for it to be healthy
5. Starts Redis cache
6. Starts backend API server
7. Starts frontend web server
8. Displays URLs for accessing the application

## Production Deployment

For production use:

1. Change `BETTER_AUTH_SECRET` to a secure random string
2. Use strong database passwords
3. Enable HTTPS with a reverse proxy (nginx/Caddy)
4. Set up persistent volumes for data
5. Configure backup strategies

## Next Steps

- Read the full documentation in `CLAUDE.md`
- Check out the API docs at http://localhost:8000/docs
- View example clips in the frontend
- Customize fonts by adding TTF files to `backend/fonts/`
- Add transition effects by adding MP4 files to `backend/transitions/`

## Getting Help

- Check logs: `docker-compose logs -f`
- View API documentation: http://localhost:8000/docs
- Report issues: Create a GitHub issue with logs and error messages

---

## 🚀 NEW: Performance Optimizations

### ⚡ Quick Test - New Features (5 minutes)

After starting SupoClip with `./start.sh`:

#### 1. Apply Performance Migrations

```bash
# Apply database indexes for 10x faster queries
bash migrations/apply_migrations.sh

# Verify indexes created
docker-compose exec postgres psql -U supoclip -d supoclip -c "\
SELECT COUNT(*) FROM pg_indexes \
WHERE tablename IN ('tasks', 'generated_clips') \
AND indexname LIKE 'idx_%';"
# Should show 15+ indexes
```

#### 2. Test Bulk Download (ZIP)

```bash
# Create a task and get task ID
TASK_ID="<your_task_id>"

# Download all clips as ZIP
curl -H "user_id: test_user" \
  http://localhost:8000/tasks/$TASK_ID/download-all \
  -o clips.zip

# Verify contents
unzip -l clips.zip
```

#### 3. Configure Error Tracking (Optional)

```bash
# Add to .env
echo "SENTRY_DSN=<your_sentry_dsn>" >> .env
echo "SENTRY_ENVIRONMENT=production" >> .env

# Restart backend
docker-compose restart backend

# Check logs
docker-compose logs backend | grep Sentry
# Should see: "✅ Sentry initialized"
```

### 📊 Expected Performance Improvements

| Metric                 | Before      | After         | Speedup         |
| ---------------------- | ----------- | ------------- | --------------- |
| **Clip generation**    | 15-30s/clip | **3-6s/clip** | **5x faster**   |
| **Database queries**   | 100-500ms   | **10-50ms**   | **10x faster**  |
| **Cache lookups**      | 50-200ms    | **<1ms**      | **200x faster** |
| **Overall processing** | 10 minutes  | **3 minutes** | **3x faster**   |

### New Modules Available

- **FFmpeg Video Processor**: `from src.video import FFmpegVideoProcessor`
- **Redis Cache**: `from src.cache import RedisTranscriptCache`
- **Video Validator**: `from src.validators import VideoValidator`
- **Sentry Monitoring**: `from src.observability import init_sentry, capture_exception`

### Documentation

For complete details on all improvements:

- **Performance Guide**: See `PERFORMANCE_IMPROVEMENTS.md`
- **API Changes**: See backend API docs at http://localhost:8000/docs

Happy clipping! 🎬✨
