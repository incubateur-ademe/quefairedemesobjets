output "container_id" {
  value = scaleway_container.webapp.id
}

output "public_endpoint" {
  description = "Endpoint public auto-généré par Scaleway pour le container"
  value       = scaleway_container.webapp.public_endpoint
}

output "worker_container_id" {
  value = one(scaleway_container.worker[*].id)
}

output "registry_image" {
  description = "Image running now: pass its tag as IMAGE_TAG to apply by hand without redeploying"
  value       = scaleway_container.webapp.registry_image
}

output "manage_container_id" {
  value = one(scaleway_container.manage[*].id)
}

output "manage_endpoint" {
  description = "Private: POST /run with an X-Auth-Token header (Scaleway secret key) runs bin/post_deploy"
  value       = one(scaleway_container.manage[*].public_endpoint)
}

output "manage_registry_image" {
  description = "The image GET / of the manage container answers once it runs it"
  value       = one(scaleway_container.manage[*].registry_image)
}
