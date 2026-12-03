#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TF_DIR="${ROOT_DIR}/src/infra"
AWS_REGION="${AWS_REGION:-us-east-1}"
IMAGE_TAG="${IMAGE_TAG:-$(git -C "${ROOT_DIR}" rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)}"

echo "==> Initializing Terraform in ${TF_DIR}"
terraform -chdir="${TF_DIR}" init

echo "==> Ensuring ECR repository exists"
terraform -chdir="${TF_DIR}" apply -auto-approve -target=aws_ecr_repository.app -var="aws_region=${AWS_REGION}"

ECR_REPO_URL="$(terraform -chdir="${TF_DIR}" output -raw ecr_repository_url)"
ECR_REGISTRY="${ECR_REPO_URL%%/*}"

echo "==> Logging in to ECR (${ECR_REGISTRY})"
aws ecr get-login-password --region "${AWS_REGION}" | \
  docker login --username AWS --password-stdin "${ECR_REGISTRY}"

echo "==> Building linux/amd64 image ${ECR_REPO_URL}:${IMAGE_TAG}"
docker build --platform linux/amd64 -t "${ECR_REPO_URL}:${IMAGE_TAG}" "${ROOT_DIR}"

echo "==> Pushing image to ECR"
docker push "${ECR_REPO_URL}:${IMAGE_TAG}"

echo "==> Applying full AWS infrastructure and deploying ECS service"
terraform -chdir="${TF_DIR}" apply -auto-approve \
  -var="aws_region=${AWS_REGION}" \
  -var="image_tag=${IMAGE_TAG}"

API_URL="$(terraform -chdir="${TF_DIR}" output -raw api_url)"
echo "==> Deployment complete: ${API_URL}"
echo "==> Smoke check: curl ${API_URL}/ready"
