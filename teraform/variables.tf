variable "prefix" {
  description = "Унікальний префікс для ресурсів (лише малі літери та цифри)"
  type        = string
  default     = "clouddemo"
}

variable "location" {
  description = "Регіон Azure"
  type        = string
  default     = "polandcentral" # або westeurope / germanywestcentral
}

variable "github_repo" {
  description = "Репозиторій GitHub у форматі owner/repo для OIDC (залиште порожнім, щоб пропустити)"
  type        = string
  default     = ""
}