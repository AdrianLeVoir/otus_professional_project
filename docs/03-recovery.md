# 03. Управляемое восстановление

[На главную](../README.md) · [Отказы](02-failure.md)

## 3.1. Общий цикл Ansible

```mermaid
flowchart TD
    A["Cassandra: preflight и проверка области"] --> B["Сохранить исходное состояние"]
    B --> C["Управляемый отказ одного узла"]
    C --> D["Зафиксировать симптомы и события"]
    D --> E["Запустить восстановление зависимостей"]
    E --> F{"База и управляющие службы исправны?"}
    F -->|Нет| X["Остановка / диагностика / сохранение состояния"]
    F -->|Да| G["Восстановить ранее активные приложения"]
    G --> H["Снять временные ограничения / вернуть таймеры"]
    H --> I["Проверить роли, WAL, backend, наблюдаемость и TLS"]
    I --> J{"Все проверки прошли?"}
    J -->|Да| K["PASS · завершение"]
    J -->|Нет| X
    classDef ok fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef stop fill:#fee2e2,stroke:#dc2626,color:#7f1d1d
    class K ok
    class X stop
```

## 3.2. Возврат Methida после сервисного отказа

```mermaid
sequenceDiagram
    participant C as Cassandra / Ansible
    participant M as Methida
    participant N as Nyx
    participant A as Aletheia / PGAF
    participant R as Rhea
    C->>M: Запуск зависимостей и PostgreSQL
    M->>A: Rejoin / согласование состояния
    A-->>C: Роли обоих узлов
    alt Nyx стал primary
        C->>A: Проверка здоровья, LSN и timeline
        C->>A: Штатный switchover при выполнении gate
        A-->>C: Methida primary, Nyx secondary
    else Methida уже primary
        A-->>C: Подтверждение штатных ролей
    end
    C->>M: Запуск Web/API
    C->>R: Проверка backend
    C->>C: Внешний HTTPS, TLS, метрики, состояние WAL
```

Никакого принудительного promotion при неопределённых ролях. Rejoin и switchover — разные операции: сначала узел возвращается в топологию, затем при необходимости меняются роли.

## 3.3. Критерии завершения

| Компонент | Проверка |
|---|---|
| PostgreSQL | Единственный writer, актуальные роли PGAF, поток WAL |
| Web/API | Состояние контейнеров и функциональные HTTP-ответы |
| Внешний вход | HTTPS и валидный TLS с Cassandra |
| Наблюдаемость | Health endpoints мониторинга |
| Управление | Восстановлены только исходно активные компоненты и таймеры |

Отказ и восстановление Methida от 01.12.2026 завершены с итогом PASS. См. [результаты](06-validation.md).
