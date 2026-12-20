variable "aws_region" {
  description = "AWS region for resources."
  type        = string
  default     = "us-east-1"
}

variable "github_org_repo" {
  description = "GitHub org/repo for OIDC trust (e.g. EchoNin9/9host)."
  type        = string
}

variable "domains" {
  description = "List of base domains for stage/prod. Add echo9.ca after CloudNS zone + validation records exist."
  type        = list(string)
  default     = ["echo9.net"]
}

# T-08: Public landing page served by the sites distribution at (www.)<landing_domain>.
variable "landing_domain" {
  description = "Bare landing hostname served by the sites distribution (plus www.). Must be one of var.domains."
  type        = string
  default     = "echo9.net"
}

variable "serve_landing_domain" {
  description = "Attach <landing_domain> and www.<landing_domain> as aliases on the sites distribution. Enable only after those aliases are removed from any other CloudFront distribution."
  type        = bool
  default     = false
}

variable "landing_site" {
  description = "Optional landing site mapping written to 9host-site-hosts-kvs for <landing_domain> and www.<landing_domain>. null = no KVS keys."
  type = object({
    tenant  = string
    site_id = string
  })
  default = null
}

# ADR-0005 (JIN-127): per-IP API rate limits. One WAF web ACL per protected app distribution.
# "count" = soak (log matches, never block); "block" = 429. Step A protects staging only; step B adds
# production. Removing a key detaches nothing by itself: the distribution's web_acl_id references it.
variable "api_edge_waf_mode" {
  description = "WAF rule mode per protected app distribution (staging, production): count or block."
  type        = map(string)
  default     = { staging = "count" }

  validation {
    condition     = alltrue([for k, v in var.api_edge_waf_mode : contains(["staging", "production"], k) && contains(["count", "block"], v)])
    error_message = "Keys must be staging or production; values must be count or block."
  }

  validation {
    condition     = contains(keys(var.api_edge_waf_mode), "staging")
    error_message = "The staging distribution's /api/* behaviour needs a staging web ACL."
  }
}

# ADR-0005: X-9host-Origin-Verify check in the Lambda (api/origin_verify.py). "log" until step C.
variable "api_origin_verify_mode" {
  description = "Origin-verify check for API requests: off, log or enforce."
  type        = string
  default     = "log"

  validation {
    condition     = contains(["off", "log", "enforce"], var.api_origin_verify_mode)
    error_message = "Must be off, log or enforce."
  }
}

# ADR-0005: bump to replace 9host-api-edge with a new, unpublished id (if the current one leaks).
variable "api_edge_generation" {
  description = "Generation of the 9host-api-edge HTTP API. Changing it replaces the API (new id)."
  type        = number
  default     = 1
}
