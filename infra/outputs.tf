output "site_url" {
  description = "The live site."
  value       = "https://${aws_cloudfront_distribution.site.domain_name}"
}

output "site_bucket" {
  description = "Where CI uploads the built site."
  value       = aws_s3_bucket.site.bucket
}

output "distribution_id" {
  description = "Used by CI to invalidate index.html after a deploy."
  value       = aws_cloudfront_distribution.site.id
}
