# ------------------------------------------------------------------------------
# DynamoDB single-table: 9host-main
# Every item MUST have PK starting with TENANT#. See docs/SCHEMA.md.
# ------------------------------------------------------------------------------

resource "aws_dynamodb_table" "main" {
  name         = "9host-main"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"
  range_key    = "sk"

  attribute {
    name = "pk"
    type = "S"
  }

  attribute {
    name = "sk"
    type = "S"
  }

  # GSI1: byUser — "Which tenants does this user belong to?"
  attribute {
    name = "gsi1pk"
    type = "S"
  }

  attribute {
    name = "gsi1sk"
    type = "S"
  }

  # GSI2: byDomain — "Which tenant/site does this domain map to?"
  attribute {
    name = "gsi2pk"
    type = "S"
  }

  attribute {
    name = "gsi2sk"
    type = "S"
  }

  # GSI3: byEntity — "List all users across tenants" (superadmin)
  attribute {
    name = "gsi3pk"
    type = "S"
  }

  attribute {
    name = "gsi3sk"
    type = "S"
  }

  # GSI4: bySiteSlug — "Is this site slug taken globally?" (Task 1.76)
  attribute {
    name = "gsi4pk"
    type = "S"
  }

  attribute {
    name = "gsi4sk"
    type = "S"
  }

  global_secondary_index {
    name            = "byUser"
    projection_type = "ALL"
    key_schema {
      attribute_name = "gsi1pk"
      key_type       = "HASH"
    }
    key_schema {
      attribute_name = "gsi1sk"
      key_type       = "RANGE"
    }
  }

  global_secondary_index {
    name            = "byDomain"
    projection_type = "ALL"
    key_schema {
      attribute_name = "gsi2pk"
      key_type       = "HASH"
    }
    key_schema {
      attribute_name = "gsi2sk"
      key_type       = "RANGE"
    }
  }

  global_secondary_index {
    name            = "byEntity"
    projection_type = "ALL"
    key_schema {
      attribute_name = "gsi3pk"
      key_type       = "HASH"
    }
    key_schema {
      attribute_name = "gsi3sk"
      key_type       = "RANGE"
    }
  }

  global_secondary_index {
    name            = "bySiteSlug"
    projection_type = "ALL"
    key_schema {
      attribute_name = "gsi4pk"
      key_type       = "HASH"
    }
    key_schema {
      attribute_name = "gsi4sk"
      key_type       = "RANGE"
    }
  }

  # JIN-315: TTL on purge_at (epoch seconds). Only DELETED_USER# rows set it (write + 28 days, see
  # api/tenant_store.py). Never use expires_at here: upload reservations need it after expiry.
  ttl {
    attribute_name = "purge_at"
    enabled        = true
  }

  tags = {
    Name = "9host-main"
  }
}
