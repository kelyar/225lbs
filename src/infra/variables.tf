variable "aws_region" {
  description = "AWS region to deploy into."
  type        = string
  default     = "us-east-1"
}

variable "app_name" {
  description = "Application base name used for AWS resource naming."
  type        = string
  default     = "workout-tracker"
}

variable "environment" {
  description = "Deployment environment name (e.g. staging, prod)."
  type        = string
  default     = "prod"
}

variable "image_tag" {
  description = "Container image tag in ECR to deploy."
  type        = string
  default     = "latest"
}

variable "extraction_provider" {
  description = "Workout screenshot extraction backend: ocr (in-container Tesseract), bedrock, or mock."
  type        = string
  default     = "ocr"

  validation {
    condition     = contains(["ocr", "bedrock", "mock"], var.extraction_provider)
    error_message = "extraction_provider must be one of: ocr, bedrock, mock."
  }
}

variable "vision_model_id" {
  description = "Bedrock vision model ID or inference profile ID."
  type        = string
  default     = "amazon.nova-lite-v1:0"
}

variable "chat_model_id" {
  description = "Bedrock model ID for post-workout AI coaching chat (defaults to vision_model_id when empty)."
  type        = string
  default     = ""
}

variable "embed_model_id" {
  description = "Bedrock embedding model ID."
  type        = string
  default     = "amazon.titan-embed-text-v2:0"
}

variable "desired_count" {
  description = "Number of ECS Fargate tasks to run."
  type        = number
  default     = 2
}

variable "task_cpu" {
  description = "CPU units for the ECS task definition."
  type        = number
  default     = 512
}

variable "task_memory" {
  description = "Memory (MiB) for the ECS task definition."
  type        = number
  default     = 1024
}

variable "db_instance_class" {
  description = "RDS PostgreSQL instance class."
  type        = string
  default     = "db.t4g.micro"
}

variable "db_allocated_storage" {
  description = "Initial RDS storage size in GiB."
  type        = number
  default     = 20
}

variable "db_backup_retention_period" {
  description = "RDS automated backup retention period in days (Free Tier accounts cap this at 1)."
  type        = number
  default     = 1
}

variable "db_name" {
  description = "PostgreSQL database name."
  type        = string
  default     = "workouts"
}

variable "db_username" {
  description = "PostgreSQL master username."
  type        = string
  default     = "app"
}

variable "vpc_cidr" {
  description = "CIDR block for the dedicated VPC."
  type        = string
  default     = "10.0.0.0/16"
}

variable "cors_allowed_origins" {
  description = "Allowed CORS origins for the API and S3 presigned uploads."
  type        = list(string)
  default     = []
}

variable "certificate_arn" {
  description = "Optional ACM certificate ARN to enable HTTPS (port 443) on the ALB."
  type        = string
  default     = ""
}
