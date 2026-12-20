
variable "alert_email" {
  description = "Email for alert notifications"
  type        = string
}


resource "azurerm_monitor_action_group" "email" {
  name                = "${var.prefix}-alerts-ag"
  resource_group_name = azurerm_resource_group.rg.name
  short_name          = "cloudalert" # max 12 characters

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
  description         = "More than 5 responses with 5xx in 5 minutes"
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
  description         = "Application Gateway sees an unhealthy backend"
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


resource "azurerm_monitor_metric_alert" "high_cpu" {
  name                = "${var.prefix}-alert-high-cpu"
  resource_group_name = azurerm_resource_group.rg.name
  scopes              = [azurerm_container_app.app.id]
  description         = "Average CPU utilization exceeds 70% over 5 minutes"
  severity            = 2
  frequency           = "PT1M"
  window_size         = "PT5M"
  auto_mitigate       = true

  criteria {
    metric_namespace = "Microsoft.App/containerapps"
    metric_name      = "CpuPercentage"
    aggregation      = "Average"
    operator         = "GreaterThan"
    threshold        = 70
  }

  action {
    action_group_id = azurerm_monitor_action_group.email.id
  }
}

# ---------- Alert 4: max replicas reached ----------
resource "azurerm_monitor_metric_alert" "max_replicas" {
  name                = "${var.prefix}-alert-max-replicas"
  resource_group_name = azurerm_resource_group.rg.name
  scopes              = [azurerm_container_app.app.id]
  description         = "Container App reached maximum replica count"
  severity            = 2
  frequency           = "PT1M"
  window_size         = "PT5M"
  auto_mitigate       = true

  criteria {
    metric_namespace = "Microsoft.App/containerapps"
    metric_name      = "Replicas"
    aggregation      = "Maximum"
    operator         = "GreaterThanOrEqual"
    threshold        = azurerm_container_app.app.template[0].max_replicas
  }

  action {
    action_group_id = azurerm_monitor_action_group.email.id
  }
}


resource "azurerm_monitor_diagnostic_setting" "appgw_logs" {
  name                           = "${var.prefix}-appgw-diag"
  target_resource_id             = azurerm_application_gateway.appgw.id
  log_analytics_workspace_id     = azurerm_log_analytics_workspace.logs.id
  log_analytics_destination_type = "Dedicated"

  enabled_log {
    category = "ApplicationGatewayAccessLog"
  }
}


locals {
  #
  metric_tiles = [
    {
      tile         = 0
      x            = 0
      y            = 0
      col_span     = 4
      title        = "Replica count"
      metric       = "Replicas"
      aggregation  = 4
      display      = "Replica count (avg)"
      filter_key   = ""
      filter_value = ""
    },
    {
      tile         = 1
      x            = 4
      y            = 0
      col_span     = 4
      title        = "Max replica count"
      metric       = "Replicas"
      aggregation  = 3
      display      = "Max replica count"
      filter_key   = ""
      filter_value = ""
    },
    {
      tile         = 2
      x            = 8
      y            = 0
      col_span     = 4
      title        = "CPU usage (%)"
      metric       = "CpuPercentage"
      aggregation  = 4
      display      = "CPU usage (%)"
      filter_key   = ""
      filter_value = ""
    },
    {
      tile         = 3
      x            = 0
      y            = 4
      col_span     = 4
      title        = "Requests per minute"
      metric       = "Requests"
      aggregation  = 1
      display      = "Requests"
      filter_key   = ""
      filter_value = ""
    },
    {
      tile         = 5
      x            = 8
      y            = 4
      col_span     = 4
      title        = "Errors"
      metric       = "Requests"
      aggregation  = 1
      display      = "Errors (5xx)"
      filter_key   = "statusCodeCategory"
      filter_value = "5xx"
    },
    {
      tile         = 6
      x            = 0
      y            = 8
      col_span     = 6
      title        = "Avg response time (ms)"
      metric       = "ResponseTime"
      aggregation  = 4
      display      = "Response time (ms)"
      filter_key   = ""
      filter_value = ""
    },
  ]

  metric_parts = {
    for t in local.metric_tiles : tostring(t.tile) => {
      position = {
        x       = t.x
        y       = t.y
        colSpan = t.col_span
        rowSpan = 4
      }
      metadata = {
        type = "Extension/HubsExtension/PartType/MonitorChartPart"
        inputs = [
          {
            name = "options"
            value = {
              chart = {
                metrics = [{
                  resourceMetadata    = { id = azurerm_container_app.app.id }
                  name                = t.metric
                  aggregationType     = t.aggregation
                  namespace           = "microsoft.app/containerapps"
                  metricVisualization = { displayName = t.display }
                }]
                title            = t.title
                titleKind        = 2
                visualization    = { chartType = 2 }
                openBladeOnClick = { openBlade = true }
                filterCollection = {
                  filters = t.filter_key == "" ? [] : [{
                    key      = t.filter_key
                    operator = 0
                    values   = [t.filter_value]
                  }]
                }
              }
            }
          },
          { name = "sharedTimeRange", isOptional = true },
          { name = "isShared", isOptional = true },
        ]
        settings = {
          content = {
            options = {
              chart = {
                metrics = [{
                  resourceMetadata    = { id = azurerm_container_app.app.id }
                  name                = t.metric
                  aggregationType     = t.aggregation
                  namespace           = "microsoft.app/containerapps"
                  metricVisualization = { displayName = t.display }
                }]
                title            = t.title
                titleKind        = 2
                visualization    = { chartType = 2 }
                openBladeOnClick = { openBlade = true }
                filterCollection = {
                  filters = t.filter_key == "" ? [] : [{
                    key      = t.filter_key
                    operator = 0
                    values   = [t.filter_value]
                  }]
                }
              }
            }
          }
        }
      }
    }
  }

  
  p95_query = <<-KQL
    AGWAccessLogs
    | summarize p95_ms = percentile(TimeTaken, 95) * 1000 by bin(TimeGenerated, 1m)
    | order by TimeGenerated asc
  KQL

  p95_part = {
    position = { x = 4, y = 4, colSpan = 4, rowSpan = 4 }
    metadata = {
      type = "Extension/Microsoft_OperationsManagementSuite_Workspace/PartType/LogsDashboardPart"
      inputs = [
        { name = "Scope", value = { resourceIds = [azurerm_log_analytics_workspace.logs.id] }, isOptional = true },
        { name = "Query", value = local.p95_query, isOptional = true },
        { name = "TimeRange", value = "PT1H", isOptional = true },
        { name = "Version", value = "2.0", isOptional = true },
        { name = "ControlType", value = "FrameControlChart", isOptional = true },
        { name = "SpecificChart", value = "Line", isOptional = true },
        { name = "PartTitle", value = "Latency p95 (ms)", isOptional = true },
        { name = "PartSubTitle", value = "Application Gateway access log", isOptional = true },
        {
          name = "Dimensions"
          value = {
            xAxis       = { name = "TimeGenerated", type = "datetime" }
            yAxis       = [{ name = "p95_ms", type = "real" }]
            splitBy     = []
            aggregation = "Sum"
          }
          isOptional = true
        },
        { name = "LegendOptions", value = { isEnabled = true, position = "Bottom" }, isOptional = true },
        { name = "IsQueryContainTimeRange", value = false, isOptional = true },
      ]
      settings = {}
    }
  }

  
  cache_query = <<-KQL
    ContainerAppConsoleLogs_CL
    | where Log_s has_any ("CACHE_HIT", "CACHE_MISS")
    | extend event = iff(Log_s has "CACHE_HIT", "hit", "miss")
    | summarize count() by bin(TimeGenerated, 1m), event
    | order by TimeGenerated asc
  KQL

  cache_part = {
    position = { x = 6, y = 8, colSpan = 6, rowSpan = 4 }
    metadata = {
      type = "Extension/Microsoft_OperationsManagementSuite_Workspace/PartType/LogsDashboardPart"
      inputs = [
        { name = "Scope", value = { resourceIds = [azurerm_log_analytics_workspace.logs.id] }, isOptional = true },
        { name = "Query", value = local.cache_query, isOptional = true },
        { name = "TimeRange", value = "PT1H", isOptional = true },
        { name = "Version", value = "2.0", isOptional = true },
        { name = "ControlType", value = "FrameControlChart", isOptional = true },
        { name = "SpecificChart", value = "Line", isOptional = true },
        { name = "PartTitle", value = "Cache hits / misses", isOptional = true },
        { name = "PartSubTitle", value = "Container App logs (CACHE_HIT / CACHE_MISS)", isOptional = true },
        {
          name = "Dimensions"
          value = {
            xAxis       = { name = "TimeGenerated", type = "datetime" }
            yAxis       = [{ name = "count_", type = "long" }]
            splitBy     = [{ name = "event", type = "string" }]
            aggregation = "Sum"
          }
          isOptional = true
        },
        { name = "LegendOptions", value = { isEnabled = true, position = "Bottom" }, isOptional = true },
        { name = "IsQueryContainTimeRange", value = false, isOptional = true },
      ]
      settings = {}
    }
  }

  dashboard_parts = merge(local.metric_parts, {
    "4" = local.p95_part
    "7" = local.cache_part
  })
}

resource "azurerm_portal_dashboard" "main" {
  name                = "${var.prefix}-dashboard"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location

  tags = {
    hidden-title = "${var.prefix} monitoring"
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

  depends_on = [azurerm_monitor_diagnostic_setting.appgw_logs]
}

output "dashboard_url" {
  value = "https://portal.azure.com/#@/dashboard/arm${azurerm_portal_dashboard.main.id}"
}