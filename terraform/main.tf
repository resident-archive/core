# Resident Archive AWS resources: the DynamoDB tables (adopted, imports.tf),
# the IAM user the homeplane CronJob runs as, and its keys in SSM.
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

data "aws_caller_identity" "current" {}

locals {
  tables = ["any_tracks", "any_duplicates", "ra_cursors", "ra_playlists"]
  # set by the DynamoDB console table group; kept so imports don't change the tables
  table_tags = { "DDBTableGroupKey-resident-archive" = "resident-archive" }
}
