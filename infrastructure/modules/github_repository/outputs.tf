output "environments" {
  description = "Managed deployment environments"
  value       = keys(github_repository_environment.this)
}
