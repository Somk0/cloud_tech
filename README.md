Cloud Demo REST API

Це простий REST API для керування задачами (to-do список) з реєстрацією та входом користувачів. Застосунок написаний на Python (FastAPI), працює в Docker-контейнері і розгорнутий у хмарі Microsoft Azure. Дані зберігаються в PostgreSQL.

Публічна адреса: <http://IP-АДРЕСА-З-OUTPUT-public_url>
Документація API (Swagger): <та сама адреса>/docs
Перевірка стану: <та сама адреса>/api/health

Що вміє API

Реєстрація: POST /api/auth/register
Вхід (повертає JWT токен): POST /api/auth/login
Дані поточного користувача: GET /api/auth/me
Список задач: GET /api/tasks
Одна задача: GET /api/tasks/{id}
Створити задачу: POST /api/tasks
Змінити задачу: PUT /api/tasks/{id}
Видалити задачу: DELETE /api/tasks/{id}

Усі ендпоінти задач і /api/auth/me потребують токен у заголовку Authorization: Bearer <токен>. Без токена повертається 401.

Структура проєкту

main.py - код застосунку
static/ - проста веб-сторінка
requirements.txt - залежності Python
Dockerfile - збірка образу
compose.yaml - локальний запуск застосунку разом із базою
terraform/ - опис усієї інфраструктури в Azure
.github/workflows/deploy.yml - автоматичний деплой з GitHub

Локальний запуск

Потрібен Docker. У корені проєкту виконати:

docker compose up --build

Застосунок буде на http://localhost:8000. Дані бази зберігаються у volume і не зникають після docker compose down.

Розгортання в Azure

Потрібні Terraform, Azure CLI (az login) і Docker. Далі:

cd terraform
terraform init
terraform apply -var github_repo=<ваш-логін>/<назва-репозиторію>

Terraform створить усе сам: мережу, приватну базу PostgreSQL, реєстр образів, Container App, Application Gateway і доступ для GitHub Actions. Після завершення покаже публічну адресу.

Видалити все: terraform destroy

Інфраструктура

Застосунок працює в Azure Container Apps. Вхідний трафік приймає Application Gateway, він єдиний має публічну адресу і перевіряє стан застосунку через /api/health. База PostgreSQL стоїть у приватній підмережі без публічного доступу, підключитися до неї можна лише від підмережі застосунку. Пароль до бази і секрет для JWT генеруються Terraform і передаються в застосунок через змінні середовища, у репозиторії їх немає.

Автоматичний деплой

При пуші в гілку main GitHub Actions збирає Docker-образ, публікує його в реєстр з тегом, що дорівнює хешу коміту, і оновлює Container App. Вхід в Azure відбувається через OIDC, без збережених ключів доступу.

Секрети в GitHub (середовище claud_tech): AZURE_CLIENT_ID, AZURE_TENANT_ID, AZURE_SUBSCRIPTION_ID, ACR_NAME, ACR_LOGIN_SERVER, CONTAINER_APP_NAME, RESOURCE_GROUP.
