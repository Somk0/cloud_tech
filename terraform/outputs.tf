output "public_url" {
  description = "publik addres"
  value       = "http://${azurerm_public_ip.appgw_pip.ip_address}"
}

output "acr_name" {
  value = azurerm_container_registry.acr.name
}

output "acr_login_server" {
  value = azurerm_container_registry.acr.login_server
}

output "resource_group_name" {
  value = azurerm_resource_group.rg.name
}

output "container_app_name" {
  value = azurerm_container_app.app.name
}

output "azure_client_id" {
  value = var.github_repo != "" ? azurerm_user_assigned_identity.github_oidc[0].client_id : ""
}

output "azure_tenant_id" {
  value = data.azurerm_client_config.current.tenant_id
}

output "azure_subscription_id" {
  value = data.azurerm_client_config.current.subscription_id
}