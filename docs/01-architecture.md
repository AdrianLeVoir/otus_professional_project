# 01. Детальная архитектура

[На главную](../README.md)

## 1.1. Логическая топология

Сплошные линии — штатные потоки; пунктир — управление, резервные маршруты или координация. Это логическая схема проекта, а не экспорт всех правил firewall.

```mermaid
flowchart TB
    U["Интернет · браузер"] --> D["DNS · REG.RU"]
    D -->|Основной вход| TLS
    subgraph R["Rhea · пограничный и наблюдающий узел"]
        TLS["Nginx Proxy Manager · TLS"]
        PR["Prometheus"]
        GR["Grafana · anna_web"]
        AM["Alertmanager"]
        LO["Loki"]
        MIR[("Зашифрованное зеркало PGAF")]
        PR --> GR
        PR --> AM
        LO --> GR
    end
    AM --> TG["Уведомления Telegram"]
    subgraph M["Methida · production / логическая DMZ"]
        FW["Firewall / DOCKER-USER / ANNA-WEB-INGRESS"]
        subgraph FE["Docker · dmz-frontend"]
            WEB["Next.js"]
            API["Strapi API"]
        end
        subgraph BE["Docker · dmz-backend"]
            PG[("PostgreSQL · primary RW")]
            UP[("Uploads / данные приложения")]
        end
        EXM["Метрики и агент логов"]
        FW --> WEB
        FW --> API
        WEB --> API
        API --> PG
        API --> UP
    end
    subgraph N["Nyx · резервная площадка / управление"]
        NG["Резервный reverse proxy"]
        CW["Резервный Next.js"]
        CA["Резервный Strapi"]
        PS[("PostgreSQL · secondary RO")]
        CU[("Копия uploads")]
        NR[("Restic · копии DR / WAL")]
        MG["AWG · управляющий транспорт"]
        CW --> CA
        CA --> PS
        CA --> CU
    end
    subgraph A["Aletheia · внешнее хранилище"]
        MON["PGAutoFailover monitor"]
        REST[("Restic · внешние копии")]
        ARCH[("Архив PGAF / WAL")]
        LAB["Изолированное восстановление"]
        REST --> LAB
    end
    subgraph C["Cassandra · независимое управление"]
        AN["Ansible / управляющие скрипты"]
        HC["Внешняя проверка HTTPS / TLS"]
    end
    TLS -->|Web / API| FW
    TLS -. после cutover .-> CW
    D -. резервный DNS / отдельный контур .-> NG
    NG -. подготовленный маршрут .-> FW
    PG -->|Streaming WAL| PS
    UP -->|Синхронизация файлов| CU
    MON -. контроль ролей .-> PG
    MON -. контроль ролей .-> PS
    PG -->|Резервирование| REST
    PS -->|Копии данных| REST
    MON -->|Base backup и WAL| NR
    NR -->|Зашифрованная копия| ARCH
    NR -->|Зашифрованное зеркало| MIR
    EXM -->|Логи| LO
    PR -->|Сбор метрик| EXM
    PR -->|Проверки| PS
    PR -->|Проверки| MON
    AN -. SSH / Ansible .-> MG
    MG -. управление .-> FW
    MG -. управление .-> TLS
    MG -. управление .-> MON
    HC -. внешний HTTPS .-> TLS
    classDef prod fill:#dbeafe,stroke:#2563eb,color:#172554
    classDef dr fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef data fill:#fef3c7,stroke:#d97706,color:#78350f
    class WEB,API,TLS,FW prod
    class CW,CA,NG,MON dr
    class PG,PS,UP,CU,NR,REST,ARCH,MIR data
```

**Особенности сегментации:** публичный вход через Rhea, фильтрация Docker-трафика на Methida, SELinux Enforcing. PostgreSQL доступен внутри Docker-сетей; проверка 01.12 показала отсутствие TCP-доступа к БД из Rhea и Dione. PostgreSQL подключён к обеим логическим сетям; полная изоляция от frontend не доказана. Подробные адреса и политики не публикуются.

## 1.2. Путь штатного запроса

```mermaid
sequenceDiagram
    participant U as Пользователь
    participant D as DNS
    participant R as Rhea / NPM
    participant W as Next.js
    participant A as Strapi
    participant P as PostgreSQL
    U->>D: Разрешение имени
    D-->>U: Адрес основного входа
    U->>R: HTTPS
    R->>W: Запрос страницы
    W->>A: Получение данных
    A->>P: SQL
    P-->>A: Результат
    A-->>W: Данные API
    W-->>R: HTTP-ответ
    R-->>U: Ответ через TLS
```

## 1.3. Наблюдаемость

```mermaid
flowchart LR
    S["Узлы / приложение / БД"] --> L["Агент логов"]
    L --> LO["Loki"]
    S --> E["Экспортёры метрик"]
    P["Prometheus"] -->|Scrape| E
    P -->|Правила| A["Alertmanager"]
    A --> T["Telegram"]
    P --> G["Grafana"]
    LO --> G
    G --> O["Анализ инцидента"]
```

Наблюдаемость централизована на Rhea и намеренно не резервируется в рамках проекта. При потере всей Rhea доступность мониторинга и логов не гарантируется.
