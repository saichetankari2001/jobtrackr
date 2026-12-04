variable "budget_alert_email" {
  description = "Where AWS Budgets emails the cost alert. Set from the BUDGET_ALERT_EMAIL GitHub variable."
  type        = string
  # Sensitive so it never appears in plan output (Actions logs are public on a public repo).
  sensitive = true
}

variable "lambda_reserved_concurrency" {
  description = "Cap on concurrent Lambda runs. -1 = unreserved (new accounts capped at 10 can't reserve any); set 2 if your quota allows."
  type        = number
  default     = -1
}

variable "lambda_zip_path" {
  description = "The Lambda package built by api/build_lambda.sh."
  type        = string
  default     = "../api/build/lambda.zip"
}

variable "app_timezone" {
  description = "Timezone used to work out how many days ago an application was sent."
  type        = string
  default     = "Australia/Melbourne"
}
