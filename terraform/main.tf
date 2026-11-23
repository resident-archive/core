# PROPOSAL - not applied. Adopts the existing Resident Archive AWS resources
# into state (imports.tf) and adds what the revive needs. Plan first:
#   terraform init && terraform plan
terraform {
  required_version = ">= 1.5"

  backend "s3" {
    bucket         = "homeplane-terraform-state-eu-west-1"
    key            = "resident-archive-core/terraform.tfstate"
    region         = "eu-west-1"
    dynamodb_table = "homeplane-terraform-lock"
  }

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = "eu-west-1"
}

# Option (a): keep running on Lambda with an EventBridge schedule.
# Option (b, recommended): homeplane CronJob (k8s/), Lambda stays idle.
variable "run_on_lambda" {
  type    = bool
  default = false
}

data "aws_caller_identity" "current" {}

locals {
  tables = ["any_tracks", "any_duplicates", "ra_cursors", "ra_playlists"]
}
