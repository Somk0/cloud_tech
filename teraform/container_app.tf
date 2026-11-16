resource "azurerm_role_assignment" "current_user_acr_push" {
  scope                = azurerm_container_registry.acr.id
  role_definition_name = "AcrPush"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "null_resource" "initial_image_build" {
  provisioner "local-exec" {
    command     = "sleep 20 && az acr login --name ${azurerm_container_registry.acr.name} && docker build -t ${azurerm_container_registry.acr.login_server}/cloud-demo:init .. && docker push ${azurerm_container_registry.acr.login_server}/cloud-demo:init"
    working_dir = path.module
  }
  depends_on = [
    azurerm_container_registry.acr,
    azurerm_role_assignment.current_user_acr_push,
  ]
}