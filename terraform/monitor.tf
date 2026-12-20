
variable "alert_email" {
  description = "Email, на який надсилати алерти"
  type        = string
}


resource "azurerm_monitor_action_group" "email" {
  name                = "${var.prefix}-alerts-ag"
  resource_group_name = azurerm_resource_group.rg.name
  short_name          = "cloudalert" 
  email_receiver {
    name                    = "owner"
    email_address           = var.alert_email
    use_common_alert_schema = true
  }
}


resource "azurerm_monitor_metric_alert" "http_5xx" {
  name                = "${var.prefix}-alert-5xx"
  resource_group_name = azurerm_resource_group.rg.name
  scopes              = [azurerm_container_app.app.id]
  description         = "Більше 5 відповідей 5xx за 5 хвилин"
  severity            = 2
  frequency           = "PT1M"
  window_size         = "PT5M"
  auto_mitigate       = true

  criteria {
    metric_namespace = "Microsoft.App/containerapps"
    metric_name      = "Requests"
    aggregation      = "Total"
    operator         = "GreaterThan"
    threshold        = 5

    dimension {
      name     = "statusCodeCategory"
      operator = "Include"
      values   = ["5xx"]
    }
  }

  action {
    action_group_id = azurerm_monitor_action_group.email.id
  }
}


resource "azurerm_monitor_metric_alert" "unhealthy_backend" {
  name                = "${var.prefix}-alert-unhealthy-backend"
  resource_group_name = azurerm_resource_group.rg.name
  scopes              = [azurerm_application_gateway.appgw.id]
  description         = "Application Gateway бачить нездоровий backend"
  severity            = 1
  frequency           = "PT1M"
  window_size         = "PT5M"
  auto_mitigate       = true

  criteria {
    metric_namespace = "Microsoft.Network/applicationGateways"
    metric_name      = "UnhealthyHostCount"
    aggregation      = "Average"
    operator         = "GreaterThan"
    threshold        = 0
  }

  action {
    action_group_id = azurerm_monitor_action_group.email.id
  }
}


locals {
  app_id = azurerm_container_app.app.id
  gw_id  = azurerm_application_gateway.appgw.id

 
  dashboard_charts = [
    {
      title       = "Requests"
      resource_id = local.app_id
      namespace   = "microsoft.app/containerapps"
      metric      = "Requests"
      aggregation = 1
      display     = "Requests"
    },
    {
      title       = "Application Gateway"
      resource_id = local.gw_id
      namespace   = "microsoft.network/applicationgateways"
      metric      = "FailedRequests"
      aggregation = 1
      display     = "Failed Requests"
    },
    {
      title       = "Application Gateway latent"
      resource_id = local.gw_id
      namespace   = "microsoft.network/applicationgateways"
      metric      = "ApplicationGatewayTotalTime"
      aggregation = 4
      display     = "Application Gateway Total Time"
    },
    {
      title       = "Нhealth check"
      resource_id = local.gw_id
      namespace   = "microsoft.network/applicationgateways"
      metric      = "UnhealthyHostCount"
      aggregation = 4
      display     = "Unhealthy Host Count"
    },
    {
      title       = "nanocores"
      resource_id = local.app_id
      namespace   = "microsoft.app/containerapps"
      metric      = "UsageNanoCores"
      aggregation = 4
      display     = "CPU Usage"
    },
    {
      title       = "байти"
      resource_id = local.app_id
      namespace   = "microsoft.app/containerapps"
      metric      = "WorkingSetBytes"
      aggregation = 4
      display     = "Memory Working Set"
    },
  ]

  dashboard_chart_defs = {
    for i, c in local.dashboard_charts : tostring(i) => {
      metrics = [{
        resourceMetadata    = { id = c.resource_id }
        name                = c.metric
        aggregationType     = c.aggregation
        namespace           = c.namespace
        metricVisualization = { displayName = c.display }
      }]
      title           = c.title
      titleKind       = 2
      visualization   = { chartType = 2 }
      openBladeOnClick = { openBlade = true }
    }
  }

  dashboard_parts = {
    for i, c in local.dashboard_charts : tostring(i) => {
      position = {
        x       = (i % 2) * 6
        y       = floor(i / 2) * 4
        colSpan = 6
        rowSpan = 4
      }
      metadata = {
        type = "Extension/HubsExtension/PartType/MonitorChartPart"
        inputs = [
          { name = "options", value = { chart = local.dashboard_chart_defs[tostring(i)] } },
          { name = "sharedTimeRange", isOptional = true },
          { name = "isShared", isOptional = true },
        ]
        settings = {
          content = {
            options = { chart = local.dashboard_chart_defs[tostring(i)] }
          }
        }
      }
    }
  }
}

resource "azurerm_portal_dashboard" "main" {
  name                = "${var.prefix}-dashboard"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location

  tags = {
    hidden-title = "${var.prefix} моніторинг"
  }

  dashboard_properties = jsonencode({
    lenses = {
      "0" = {
        order = 0
        parts = local.dashboard_parts
      }
    }
    metadata = {
      model = {
        timeRange = {
          type  = "MsPortalFx.Composition.Configuration.ValueTypes.TimeRange"
          value = { relative = { duration = 1, timeUnit = 1 } }
        }
      }
    }
  })
}

output "dashboard_url" {
  value = "https://portal.azure.com/#@/dashboard/arm${azurerm_portal_dashboard.main.id}"
}