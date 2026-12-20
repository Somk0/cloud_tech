resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}


resource "azurerm_container_registry" "acr" {
  name                = "${var.prefix}acr${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  sku                 = "Basic"
  admin_enabled       = false
}


resource "azurerm_role_assignment" "current_user_acr_push" {
  scope                = azurerm_container_registry.acr.id
  role_definition_name = "AcrPush"
  principal_id         = data.azurerm_client_config.current.object_id
}


resource "null_resource" "initial_image_build" {

  triggers = {
    acr_id = azurerm_container_registry.acr.id
  }
  provisioner "local-exec" {
    command     = "sleep 20 && az acr login --name ${azurerm_container_registry.acr.name} && docker build -t ${azurerm_container_registry.acr.login_server}/cloud-demo:init .. && docker push ${azurerm_container_registry.acr.login_server}/cloud-demo:init"
    working_dir = path.module
  }

  depends_on = [
    azurerm_container_registry.acr,
    azurerm_role_assignment.current_user_acr_push,
  ]
}


resource "azurerm_user_assigned_identity" "aca_identity" {
  name                = "${var.prefix}-aca-identity"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
}

resource "azurerm_role_assignment" "acr_pull" {
  scope                = azurerm_container_registry.acr.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.aca_identity.principal_id
}

resource "azurerm_log_analytics_workspace" "logs" {
  name                = "${var.prefix}-logs"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
}


resource "azurerm_container_app_environment" "env" {
  name                           = "${var.prefix}-aca-env"
  location                       = azurerm_resource_group.rg.location
  resource_group_name            = azurerm_resource_group.rg.name
  log_analytics_workspace_id     = azurerm_log_analytics_workspace.logs.id
  infrastructure_subnet_id       = azurerm_subnet.aca.id
  internal_load_balancer_enabled = true

  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }
}

resource "random_password" "jwt_secret" {
    length  = 32
    special = false
  }

resource "azurerm_container_app" "app" {
  name                         = "${var.prefix}-api"
  container_app_environment_id = azurerm_container_app_environment.env.id
  resource_group_name          = azurerm_resource_group.rg.name
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.aca_identity.id]
  }

  registry {
    server   = azurerm_container_registry.acr.login_server
    identity = azurerm_user_assigned_identity.aca_identity.id
  }

  

  secret {
    name  = "jwt-secret"
    value = random_password.jwt_secret.result
  }

  secret {
    name  = "database-url"
    value = "postgresql://${azurerm_postgresql_flexible_server.db.administrator_login}:${random_password.db_password.result}@${azurerm_postgresql_flexible_server.db.fqdn}:5432/${azurerm_postgresql_flexible_server_database.app_db.name}?sslmode=require"
  }

  template {
    min_replicas = 1
    max_replicas = 3

    custom_scale_rule {
      name = "cpu-rule"
      custom_rule_type = "cpu"
        metadata = {
          type  = "Utilization"
          value = "60"
        }
    }

    container {
      name   = "cloud-demo"
      image  = "${azurerm_container_registry.acr.login_server}/cloud-demo:init"
      cpu    = 0.25
      memory = "0.5Gi"

      env {
        name        = "DATABASE_URL"
        secret_name = "database-url"
      }

      env {
        name        = "JWT_SECRET"
        secret_name = "jwt-secret"
      }

      env {
        name  = "REDIS_URL"
        value = "redis://${azurerm_container_app.redis.name}:6379/0"
      }

      env {
        name  = "CACHE_ENABLED"
        value = tostring(var.cache_enabled)
      }

      env {
        name  = "CACHE_TTL"
        value = "45"
      }
    }
  }

  
  ingress {
    external_enabled           = true
    target_port                = 8000
    allow_insecure_connections = true

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  lifecycle {
    ignore_changes = [template[0].container[0].image]
  }

  depends_on = [
    null_resource.initial_image_build,
    azurerm_role_assignment.acr_pull,
    azurerm_postgresql_flexible_server_database.app_db,
  ]
}

variable "cache_enabled" {
  description = "Enable Redis cache-aside in API"
  type        = bool
  default     = true
}

resource "azurerm_container_app" "redis" {
  name                         = "${var.prefix}-redis"
  container_app_environment_id = azurerm_container_app_environment.env.id
  resource_group_name          = azurerm_resource_group.rg.name
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"

  template {
    min_replicas = 1
    max_replicas = 1

    container {
      name   = "redis"
      image  = "redis:7-alpine"
      cpu    = 0.25
      memory = "0.5Gi"
    }
  }

  ingress {
    external_enabled = false
    target_port      = 6379
    exposed_port     = 6379
    transport        = "tcp"

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }
}