# OTUS Linux Professional — отказоустойчивая инфраструктура anna_web

Проектирование и внедрение отказоустойчивой инфраструктуры веб-приложения на базе Docker с мониторингом, логированием и резервным копированием.

**anna_web** — веб-приложение на Next.js и Strapi с PostgreSQL. Инфраструктура распределена между несколькими Linux-узлами: публичный HTTPS-шлюз, production, резервная площадка, внешнее хранилище и независимый управляющий узел. Восстановление оркестрируется Ansible; данные защищены репликацией PostgreSQL и резервными копиями Restic.

## Архитектура в одном взгляде

```mermaid
flowchart LR
    U["Пользователь"] -->|HTTPS| R["Rhea · Nginx Proxy Manager"]
    R --> M["Methida · Web / API / PostgreSQL"]
    R -. резервный маршрут .-> N["Nyx · резерв Web / API / PostgreSQL"]
    M -->|WAL| N
    M -->|Резервные копии| B["Aletheia · Restic / PGAF monitor"]
    N --> B
    R --- O["Prometheus / Grafana / Loki / Alertmanager"]
    C["Cassandra · Ansible"] -. управление .-> M
    C -. управление .-> N
    B -. координация PGAF .-> M
    B -. координация PGAF .-> N
    classDef primary fill:#dbeafe,stroke:#2563eb,color:#172554
    classDef reserve fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef ops fill:#f3e8ff,stroke:#9333ea,color:#3b0764
    class M,R primary
    class N,B reserve
    class C,O ops
```

## Компоненты

| Узел | Роль |
|---|---|
| Methida | Основной стек Docker, DMZ, Next.js, Strapi, PostgreSQL primary |
| Rhea | HTTPS, обратный прокси, мониторинг, алертинг и централизованные логи |
| Nyx | Реплика PostgreSQL, подготовленный резерв Web/API, резервный вход, копии DR |
| Aletheia | Внешнее резервное хранилище и монитор PGAutoFailover |
| Cassandra | Независимый управляющий узел, Ansible и внешние проверки |

## Документация

| Раздел | Содержание |
|---|---|
| [01. Детальная архитектура](docs/01-architecture.md) | Сетевые зоны, потоки запросов, данные, наблюдаемость |
| [02. Сценарии отказа](docs/02-failure.md) | Methida, Nyx, Rhea, Aletheia; границы воздействия |
| [03. Восстановление](docs/03-recovery.md) | Ansible, порядок зависимостей, возврат ролей |
| [04. Restic и PITR](docs/04-restic.md) | Резервирование, изолированный restore, WAL |
| [05. Failover и failback](docs/05-failover.md) | Перенос Web/API/БД на Nyx и безопасный возврат |
| [06. Результаты и ограничения](docs/06-validation.md) | Что фактически проверено и что ещё не доказано |

## Состояние на 01.12.2026

Рабочий HTTPS, наблюдаемость и репликация проверены. Контролируемый отказ сервисов Methida и их восстановление завершены успешно. Изолированное восстановление SQL из Restic выполнено. Резервная площадка подготовлена; сквозной production failover с переключением маршрутов и полный отказ VPS не подтверждены. RPO и точный RTO production не измерены.

Репозиторий описывает архитектуру и технические сценарии; не содержит учётных данных, приватных ключей, реальных IP-адресов, инструкций для выступления и эксплуатационных конфигураций с секретами.
