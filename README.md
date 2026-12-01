# Workout Tracker

Workout Tracker is a Python prototype for extracting structured strength-training
workouts from app screenshots.

## What it does

- Accepts a JPEG screenshot uploaded by a user.
- Sends the image to an AWS Bedrock vision model.
- Requests a structured extraction using a Pydantic schema.
- Records workout date, exercise sets, weights, repetitions, set numbers, and
  unreadable regions.
- Can generate an S3 pre-signed URL for direct JPEG uploads.
- Includes PostgreSQL configuration for storing application data and pgvector
  support for vector workloads.
- Includes starter AWS and Terraform configuration.

The implementation is currently a set of building blocks rather than a complete
running application. There is no FastAPI route wired to the extraction and upload
functions in `src/`, and the Docker Compose service references modules that are
not yet present.

## Project layout

- `src/main.py` - application entry point/Bedrock initialization placeholder
- `src/config.py` - environment-backed application settings
- `src/schemas.py` - workout extraction data models
- `src/ai/extraction.py` - AWS Bedrock image extraction
- `src/api/uploads.py` - S3 pre-signed upload URL generation
- `src/infra/` - AWS/Terraform provider configuration
- `docker-compose.yaml` - local PostgreSQL and API containers

## Requirements

- Python 3.15 or a compatible Python environment
- AWS account and credentials with access to Bedrock Runtime and S3
- A Bedrock vision model enabled in the configured AWS region
- Docker for the PostgreSQL container
- PostgreSQL/pgvector when running database-backed features

The repository currently has no dependency manifest or Dockerfile, so use the
existing virtual environment or create and install dependencies explicitly:

```bash
python -m venv venv
source venv/bin/activate
pip install boto3 pydantic pydantic-settings
```

## Configuration

Create or update `.env` from the variables used by the application:

```dotenv
AWS_REGION=us-east-1
AWS_PROFILE=
VISION_MODEL_ID=amazon.nova-lite-v1:0
DATABASE_URL=postgresql+psycopg://app:password@localhost:5432/workouts
S3_BUCKET=
MOCK_BEDROCK=true
```

AWS credentials can come from `AWS_PROFILE`, the standard AWS credential chain,
or environment variables. Do not commit credentials or production secrets.

## Data model

The extraction result has the following shape:

```python
{
    "workout_date": "2026-11-27",
    "sets": [
        {
            "exercise": "Bench Press",
            "weight_kg": 80.0,
            "reps": 8,
            "set_number": 1,
        }
    ],
    "unreadable_regions": [],
}
```
