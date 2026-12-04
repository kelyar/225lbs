#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TF_DIR="${ROOT_DIR}/src/infra"
TFVARS_FILE="${TF_DIR}/terraform.tfvars"

if [[ -z "${AWS_REGION:-}" && -f "${TFVARS_FILE}" ]]; then
  AWS_REGION="$(sed -nE 's/^[[:space:]]*aws_region[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' "${TFVARS_FILE}" | head -n 1)"
fi
AWS_REGION="${AWS_REGION:-us-east-1}"

if [[ -z "${IMAGE_TAG:-}" ]]; then
  GIT_SHA="$(git -C "${ROOT_DIR}" rev-parse --short HEAD 2>/dev/null || echo "local")"
  TIMESTAMP="$(date +%Y%m%d%H%M%S)"
  IMAGE_TAG="${GIT_SHA}-${TIMESTAMP}"
fi

echo "==> Region: ${AWS_REGION} | Image tag: ${IMAGE_TAG}"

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

ECS_CLUSTER="$(terraform -chdir="${TF_DIR}" output -raw ecs_cluster_name)"
ECS_SERVICE="$(terraform -chdir="${TF_DIR}" output -raw ecs_service_name)"
API_URL="$(terraform -chdir="${TF_DIR}" output -raw api_url)"

echo "==> Waiting for ECS service ${ECS_SERVICE} to stabilize..."
aws ecs wait services-stable \
  --region "${AWS_REGION}" \
  --cluster "${ECS_CLUSTER}" \
  --services "${ECS_SERVICE}"

echo "==> Deployment complete: ${API_URL}"
echo "==> Health check:"
curl -fsS "${API_URL}/health" || true
echo ""
