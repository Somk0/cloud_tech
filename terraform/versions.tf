terraform {
  required_version = ">= 1.5.0"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.0" }
    random  = { source = "hashicorp/random",  version = "~> 3.6" }
    null    = { source = "hashicorp/null",    version = "~> 3.2" }
  }
}

provider "azurerm" {
  features {}
}