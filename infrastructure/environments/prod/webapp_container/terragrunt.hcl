include "root" {
  path = find_in_parent_folders("root.hcl")
}

# deep: the extra_environment_variables below are added to the shared ones.
include "stack" {
  path           = "${dirname(find_in_parent_folders("root.hcl"))}/_envcommon/webapp_container.hcl"
  merge_strategy = "deep"
}

inputs = {
  NOTION_CONTACT_FORM_DATABASE_ID = "1766523d57d7807eaff4e5bd88c49eb0"
  AWS_STORAGE_BUCKET_NAME         = "qfdmo-interface"

  extra_environment_variables = {
    ASSISTANT_POSTHOG_KEY = "phc_CyGuWk8OiY0aUEc7b2BmZnQavKKHLndHZWqLIWQpTgt" # pragma: allowlist secret (PostHog client key, shipped in the JS)
  }

  CONN_MAX_AGE = 600

  # A homepage render takes about 1 s of CPU: 2 vCPU and one gunicorn
  # worker per vCPU x 2, so that uncached pages do not queue.
  cpu_limit        = 2000
  memory_limit     = 4096
  GUNICORN_WORKERS = 4

  # max_scale is a Postgres budget: each container holds workers x threads = 16
  # connections (64 at max_scale), out of the 200 shared with Airflow and the
  # worker.
  min_scale = 2
  max_scale = 4
}
