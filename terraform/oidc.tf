data "azurerm_client_config" "current" {}

resource "azurerm_user_assigned_identity" "github_oidc" {
  count               = var.github_repo != "" ? 1 : 0
  name                = "${var.prefix}-github-oidc"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
}

resource "azurerm_federated_identity_credential" "github_main" {
  count               = var.github_repo != "" ? 1 : 0
  name                = "github-main-branch"
  resource_group_name = azurerm_resource_group.rg.name
  audience            = ["api://AzureADTokenExchange"]
  issuer              = "https://token.actions.githubusercontent.com"
  parent_id           = azurerm_user_assigned_identity.github_oidc[0].id
  subject = "repo:Somk0@181601062/cloud_tech@1460549341:environment:claud_tech"
}

resource "azurerm_role_assignment" "github_acr_push" {
  count                = var.github_repo != "" ? 1 : 0
  scope                = azurerm_container_registry.acr.id
  role_definition_name = "AcrPush"
  principal_id         = azurerm_user_assigned_identity.github_oidc[0].principal_id
}

resource "azurerm_role_assignment" "github_aca_contributor" {
  count                = var.github_repo != "" ? 1 : 0
  scope                = azurerm_resource_group.rg.id
  role_definition_name = "Contributor"
  principal_id         = azurerm_user_assigned_identity.github_oidc[0].principal_id
}