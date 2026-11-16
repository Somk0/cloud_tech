output "azure_client_id" {
  value = var.github_repo != "" ? azurerm_user_assigned_identity.github_oidc[0].client_id : ""
}