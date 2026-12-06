variable "region" {
  description = "AWS region for JobTrackr."
  type        = string
  default     = "ap-southeast-2"
}

variable "github_subject_prefix" {
  description = "GitHub's immutable OIDC subject prefix for the repo (owner@id/repo@id). See: gh api repos/OWNER/REPO/actions/oidc/customization/sub"
  type        = string
  default     = "repo:saichetankari2001@173257333/jobtrackr@1448129483"
}

variable "github_repo" {
  description = "The only GitHub repository allowed to deploy, as owner/name."
  type        = string
  default     = "saichetankari2001/jobtrackr"
}
