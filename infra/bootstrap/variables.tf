variable "region" {
  description = "AWS region for JobTrackr."
  type        = string
  default     = "ap-southeast-2"
}

variable "github_repo" {
  description = "The only GitHub repository allowed to deploy, as owner/name."
  type        = string
  default     = "saichetankari2001/jobtrackr"
}
