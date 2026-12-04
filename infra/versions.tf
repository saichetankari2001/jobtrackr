terraform {
  required_version = ">= 1.15"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # The bucket comes from infra/bootstrap and is passed at init:
  #   terraform init -backend-config="bucket=<state_bucket output>"
  backend "s3" {
    key          = "jobtrackr/terraform.tfstate"
    region       = "ap-southeast-2"
    use_lockfile = true
    encrypt      = true
  }
}

provider "aws" {
  region = "ap-southeast-2"
  default_tags {
    tags = { Project = "jobtrackr" }
  }
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
  region     = data.aws_region.current.region
  # Terraform only builds this ARN for the IAM policy. It never reads the parameter,
  # so the Matilda key is never copied into Terraform state.
  matilda_key_param = "/jobtrackr/matilda-api-key"
}
