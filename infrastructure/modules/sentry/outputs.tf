output "dsn" {
  description = "DSN of the environment's client key, for SENTRY_DSN"
  value       = sentry_key.webapp.dsn_public
  sensitive   = true
}

output "key_id" {
  value = sentry_key.webapp.id
}
