# Workout Tracker

Workout Tracker is a FastAPI MVP for extracting and persisting structured
strength-training workouts from app screenshots.

## What it does

- Exposes HTTP endpoints for workout extraction, CRUD persistence, and S3 upload URLs.
- Validates uploaded PNG and JPEG screenshots and enforces upload size limits.
- Extracts workouts locally in-container using lightweight open-source Tesseract OCR (`EXTRACTION_PROVIDER=ocr`, default — no images leave your server/VPC and no per-token LLM costs), or optionally via AWS Bedrock (`EXTRACTION_PROVIDER=bedrock`) or mock mode (`MOCK_BEDROCK=true`).
- Extracts workout date, exercise sets, weights, repetitions, set numbers, and unreadable regions using Pydantic schemas.
- Persists extracted workouts in SQLite (local dev) or PostgreSQL (`docker-compose.yaml`).
- Computes deterministic cross-session exercise dynamics (estimated 1RM, volume deltas, PR flags, plateau/progression trends) and powers a grounded post-workout AI Progression Coach chat via Bedrock Converse (with mock fallback when `MOCK_BEDROCK=true`).
- Generates S3 pre-signed URLs for direct PNG or JPEG uploads when `S3_BUCKET` is configured.
- Includes starter Terraform provider configuration in `src/infra/`.

## Project layout

- `src/workout_tracker/main.py` - FastAPI app factory, lifespan DB initialization, and `/health` endpoint
- `src/workout_tracker/config.py` - environment-backed application settings
- `src/workout_tracker/schemas.py` - workout extraction and API Pydantic models
- `src/workout_tracker/db.py` - SQLite and PostgreSQL workout and chat persistence repository
- `src/workout_tracker/analytics.py` - deterministic exercise progression, e1RM, PR, and trend calculations
- `src/workout_tracker/aws.py` - shared boto3 session/client helper
- `src/workout_tracker/ai/extraction.py` - OCR / AWS Bedrock vision extraction and mock mode
- `src/workout_tracker/ai/chat.py` - AWS Bedrock post-workout progression coach with read-only history tools
- `src/workout_tracker/api/workouts.py` - `/workouts` extract, list, get, and delete endpoints
- `src/workout_tracker/api/chat.py` - `/workouts/{workout_id}/analytics` and `/chat` endpoints
- `src/workout_tracker/api/uploads.py` - `/uploads/presigned-url` endpoint
- `src/infra/` - Terraform configuration for VPC, ECR, S3, RDS PostgreSQL, IAM, ALB, and ECS Fargate
- `scripts/deploy.sh` - build/push Docker image to ECR and apply Terraform
- `.github/workflows/ci.yml` - CI pipeline for Python tests and Terraform validation
- `tests/` - unit and API integration tests
- `Dockerfile` & `docker-compose.yaml` - local PostgreSQL and API containers
- `pyproject.toml` - package metadata and dependencies

## API endpoints

- `GET /health` - liveness status, active database backend, and mock mode flag
- `GET /ready` - readiness check verifying database connectivity
- `POST /workouts/extract` - multipart PNG or JPEG upload (`file`), extracts and persists a workout
- `GET /workouts` - list saved workouts (`limit`, `offset`)
- `GET /workouts/{workout_id}` - fetch a saved workout by ID
- `DELETE /workouts/{workout_id}` - delete a saved workout by ID
- `GET /workouts/{workout_id}/analytics` - compute exercise dynamics, PRs, and load progression
- `GET /workouts/{workout_id}/chat` - fetch analytics, suggested prompts, and persisted coach messages
- `POST /workouts/{workout_id}/chat` - send a question to the AI progression coach
- `DELETE /workouts/{workout_id}/chat` - clear persisted chat messages for a workout
- `POST /uploads/presigned-url` - generate a pre-signed S3 PUT URL for `{"user_id": "..."}`

## Running locally

Copy `.env.example` to `.env` (for local SQLite + mock Bedrock):

```bash
cp .env.example .env
```

Install dependencies (or use the existing `venv`):

```bash
python -m venv venv
source venv/bin/activate
pip install -e ".[dev]"
```

Start the API server:

```bash
PYTHONPATH=src uvicorn workout_tracker.main:app --reload
```

Or run the full PostgreSQL + API stack with Docker Compose:

```bash
docker compose up --build
```

## Example usage

```bash
curl http://localhost:8000/health
curl -X POST http://localhost:8000/workouts/extract -F "file=@screenshot.jpg;type=image/jpeg"
curl http://localhost:8000/workouts
```

## Running tests

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

## Deploying to AWS

Prerequisites:
- AWS CLI configured with permissions for VPC, ECR, ECS, RDS, S3, IAM, Secrets Manager, and CloudWatch
- Docker (supporting `linux/amd64` builds) and Terraform `>= 1.6`
- Bedrock model access enabled in your target AWS region (e.g. `amazon.nova-lite-v1:0`)

1. Review and optionally copy `src/infra/terraform.tfvars.example` to `src/infra/terraform.tfvars`.
2. Deploy with the helper script:

```bash
AWS_REGION=us-east-1 ./scripts/deploy.sh
```

The script initializes Terraform, creates the ECR repository, builds and pushes a `linux/amd64` image, provisions the VPC, private RDS PostgreSQL instance (with `DATABASE_URL` stored in Secrets Manager), S3 uploads bucket, least-privilege IAM roles, ALB, and ECS Fargate service, and prints the live API URL. For HTTPS, provide `certificate_arn` in `terraform.tfvars`.
